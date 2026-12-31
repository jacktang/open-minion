"""An issue to a draft pull request."""

from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    ChildWorkflowError,
    WorkflowAlreadyStartedError,
    is_cancelled_exception,
)

from .approval import ApprovalWorkflow
from .loops import LoopEngine
from .steps import Blocked, Steps, classify, context

with workflow.unsafe.imports_passed_through():
    from ...agents import coder, investigator, planner, reviewer, tester
    from ...schema import ApprovalInput, Outcome, Prepared, TaskInput
    from ...scm import pr_text
    from .. import activities as act

APPROVAL_TIMEOUT = timedelta(days=7)


@workflow.defn
class TaskWorkflow(Steps):
    """An issue to a draft pull request."""

    __pydantic_ai_agents__ = [planner, investigator, coder, reviewer, tester]

    @workflow.update
    def decide(self, task_id: str, approved: bool, actor: str, reason: str = "") -> None:
        self.decision = (approved, actor, reason)

    @decide.validator
    def _can_decide(self, task_id: str, approved: bool, actor: str, reason: str = "") -> None:
        if task_id != self.task_id:
            raise ApplicationError(f"this workflow is running task {self.task_id}")
        if self.state != "AWAITING_APPROVAL" or self.decision is not None:
            raise ApplicationError(f"task is not waiting for approval (state: {self.state})")

    @workflow.run
    async def run(self, task: TaskInput, poll_seconds: float, start_timeout: float) -> Outcome:
        self.task_id, self.repo, self.issue = task.task_id, task.repo, task.issue
        self.poll_seconds, self.start_timeout = poll_seconds, start_timeout
        pr_url = None
        try:
            await self._do(act.record_task, task, workflow.info().workflow_id)
            state, reason, pr_url = await self._lifecycle(task)
        except BaseException as exc:
            if is_cancelled_exception(exc):
                await self._finish(task, "CANCELLED", "cancelled by user", None)
                raise
            if not isinstance(exc, Exception):
                raise
            state, reason = classify(exc)
        await self._finish(task, state, reason, pr_url)
        return Outcome(state=state, reason=reason, pr_url=pr_url, cost_usd=float(self.cost))

    async def _finish(self, task: TaskInput, state: str, reason: str, pr_url: str | None):
        try:
            await self._do(act.cleanup, task, pr_url is not None)
            if pr_url is None:
                await self._audit("BRANCH_REMOVED", branch=f"minion/{task.task_id}")
        except ActivityError as exc:
            workflow.logger.warning("cleanup failed: %s", exc.cause)
            reason = f"{reason}; cleanup failed, check branch minion/{task.task_id}".strip("; ")
        detail = {"reason": reason}
        if pr_url:
            detail["pr_url"] = pr_url
        await self._enter(state, **detail)

    async def _lifecycle(self, task: TaskInput) -> tuple[str, str, str | None]:
        await self._enter("PREPARING", actor=task.created_by)
        prepared: Prepared = await self._git(act.prepare, task, seconds=900)
        self.deadline = workflow.now() + timedelta(minutes=prepared.config.limits.max_minutes)
        await self._load_spent(prepared)
        await self._enter("BASELINE", base_sha=prepared.base_sha)
        await self._audit(
            "CONFIG",
            base_sha=prepared.base_sha,
            config=prepared.config.model_dump(),
            skills=prepared.skills,
        )
        await self._git(act.push_base, task, prepared)
        await self._audit("PUSHED", sha=prepared.base_sha, branch=prepared.branch)
        baseline = await self._checks(task, prepared, prepared.base_sha, 0)
        if baseline.state != "passed":
            raise Blocked(f"checks already fail on the base commit: {baseline.run_url}")

        issue_text = context(task, prepared)
        if task.mode == "investigate":
            await self._enter("PLANNING")
            report = await self._agent("investigate", investigator, issue_text, prepared)
            text = report.model_dump_json(indent=2)
            await self._do(act.save_artifact, task.task_id, "report.json", text)
            return "COMPLETED", "investigation report saved", None

        await self._enter("PLANNING")
        self.plan = await self._agent("plan", planner, issue_text, prepared)
        plan_text = self.plan.model_dump_json(indent=2)
        await self._do(act.save_artifact, task.task_id, "plan.json", plan_text)

        if task.require_approval:
            waited_from = workflow.now()
            await self._enter("AWAITING_APPROVAL")
            try:
                await workflow.wait_condition(
                    lambda: self.decision is not None, timeout=APPROVAL_TIMEOUT
                )
            except TimeoutError:
                return "EXPIRED", "not approved within 7 days", None
            approved, actor, reason = self.decision
            if not approved:
                await self._enter("REJECTED", actor=actor, reason=reason)
                return "REJECTED", reason, None
            await self._enter("APPROVED", actor=actor)
            self.deadline += workflow.now() - waited_from

        await self._implement(task, prepared, issue_text, plan_text)
        return await self._publish(task, prepared)

    async def _implement(
        self, task: TaskInput, prepared: Prepared, issue_text: str, plan_text: str
    ) -> None:
        """The coding agent's change, then the loops. Leaves a verified commit in `self.made`."""
        self.issue_text = issue_text
        self.request = f"{issue_text}\n\nApproved plan:\n{plan_text}"
        await self._enter("EXECUTING")
        self.change = await self._agent("code", coder, self.request, prepared)
        self.coded = await self._commit(
            task, prepared, pr_text.title(self.change), prepared.base_sha, push=False
        )
        result = await LoopEngine().run(self, task, prepared)
        if result.outcome == "blocked":
            raise Blocked(result.detail)

    async def _watch(self, task: TaskInput, prepared: Prepared, url: str) -> None:
        """Starts the approval loop, which outlives this task."""
        watch = ApprovalInput(
            task=task,
            prepared=prepared,
            pr_url=url,
            made_sha=self.made.sha,
            reviewed_sha=self.reviewed_sha,
        )
        number = url.rstrip("/").split("/")[-1]
        try:
            await workflow.start_child_workflow(
                ApprovalWorkflow.run,
                watch,
                id=f"minion-approval/{task.repo}/{number}".lower(),
                parent_close_policy=workflow.ParentClosePolicy.ABANDON,
            )
        except (WorkflowAlreadyStartedError, ChildWorkflowError) as exc:
            # The pull request is open either way.
            await self._audit("APPROVAL_NOT_WATCHED", error=str(exc)[:500])

    async def _publish(self, task: TaskInput, prepared: Prepared) -> tuple[str, str, str]:
        await self._enter("PUBLISHING")
        # Flags and the change list cover the whole branch, also after a restore.
        body = pr_text.body(task, self.change, self.plan, self.made, self.result, self.notes)
        limit = prepared.config.budget.issue_usd
        body += "\n\n" + pr_text.cost(self.ledger, float(self.spent_before), limit)
        url = await self._git(act.publish, task, prepared, pr_text.title(self.change), body)
        await self._audit("PR_OPENED", url=url)
        await self._watch(task, prepared, url)
        if self.findings:
            try:
                await self._git(act.post_findings, task, url, self.findings)
            except ActivityError as exc:
                workflow.logger.warning("posting findings failed: %s", exc.cause)
                await self._audit("REVIEW_NOT_POSTED", error=str(exc.cause)[:500])
        return "COMPLETED", "draft pull request opened", url
