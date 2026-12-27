"""One Temporal workflow per task."""

import asyncio
from datetime import timedelta
from decimal import Decimal

from pydantic_ai_harness.temporal import PydanticAIWorkflow
from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, is_cancelled_exception

with workflow.unsafe.imports_passed_through():
    from pydantic_ai import UsageLimits
    from pydantic_ai.exceptions import UsageLimitExceeded
    from pydantic_ai.usage import RunUsage
    from pydantic_ai.workspaces import WorkspaceRef

    from . import activities as act
    from . import pr
    from .agents import SETTINGS, coder, investigator, planner
    from .models import Outcome, Plan, Prepared, TaskInput, VerifyResult

APPROVAL_TIMEOUT = timedelta(days=7)
# About four minutes of backoff, to ride out rate limits and short outages.
RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    maximum_interval=timedelta(minutes=1),
    maximum_attempts=9,
)


class Blocked(Exception):
    """A person must change something."""


@workflow.defn
class TaskWorkflow(PydanticAIWorkflow):
    __pydantic_ai_agents__ = [planner, investigator, coder]

    def __init__(self) -> None:
        self.state = "PREPARING"
        self.task_id = ""
        self.seq = 0
        self.cost = Decimal(0)
        self.runs = 0
        self.plan: Plan | None = None
        self.decision: tuple[bool, str, str] | None = None
        self.poll_seconds = 20.0
        self.start_timeout = 600.0

    @workflow.query
    def status(self) -> dict:
        return {"task_id": self.task_id, "state": self.state, "cost_usd": float(self.cost)}

    @workflow.update
    def decide(self, task_id: str, approved: bool, actor: str, reason: str = "") -> None:
        self.decision = (approved, actor, reason)

    @decide.validator
    def _can_decide(self, task_id: str, approved: bool, actor: str, reason: str = "") -> None:
        if task_id != self.task_id:
            raise ApplicationError(f"this workflow is running task {self.task_id}")
        if self.state != "AWAITING_APPROVAL" or self.decision is not None:
            raise ApplicationError(f"task is not waiting for approval (state: {self.state})")

    async def _do(self, fn, *args, seconds: int = 300):
        return await workflow.execute_activity(
            fn,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=seconds),
            retry_policy=RETRY,
        )

    async def _git(self, fn, *args, seconds: int = 300):
        """For activities that write: on cancel, wait for them to end so cleanup sees it."""
        return await workflow.execute_activity(
            fn,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=seconds),
            retry_policy=RETRY,
            cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
        )

    async def _audit(self, type: str, actor: str = "minion", **detail) -> None:
        self.seq += 1
        await self._do(act.record_event, self.task_id, self.seq, type, actor, detail)

    async def _enter(self, state: str, actor: str = "minion", **detail: str) -> None:
        self.state = state
        self.seq += 1
        await self._do(act.record_state, self.task_id, self.seq, state, actor, detail)

    @workflow.run
    async def run(self, task: TaskInput, poll_seconds: float, start_timeout: float) -> Outcome:
        self.task_id = task.task_id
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
            state, reason = _classify(exc)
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
        await self._enter("BASELINE", base_sha=prepared.base_sha)
        await self._audit("CONFIG", base_sha=prepared.base_sha, config=prepared.config.model_dump())
        await self._git(act.push_base, task, prepared)
        await self._audit("PUSHED", sha=prepared.base_sha, branch=prepared.branch)
        baseline = await self._checks(task, prepared, prepared.base_sha, 0)
        if baseline.state != "passed":
            raise Blocked(f"checks already fail on the base commit: {baseline.run_url}")

        context = _context(task, prepared)
        if task.mode == "investigate":
            await self._enter("PLANNING")
            report = await self._agent(investigator, context, prepared)
            text = report.model_dump_json(indent=2)
            await self._do(act.save_artifact, task.task_id, "report.json", text)
            return "COMPLETED", "investigation report saved", None

        await self._enter("PLANNING")
        self.plan = await self._agent(planner, context, prepared)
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

        prompt = f"{context}\n\nApproved plan:\n{plan_text}"
        max_repairs = prepared.config.limits.max_repairs
        await self._enter("EXECUTING")
        for attempt in range(1, max_repairs + 2):
            change = await self._agent(coder, prompt, prepared)
            message = f"{pr.title(change)}\n\nRefs #{task.issue}"
            made = await self._git(act.commit_and_push, task, prepared, message)
            await self._audit("PUSHED", sha=made.sha, branch=prepared.branch)
            await self._enter("VERIFYING")
            result = await self._checks(task, prepared, made.sha, attempt)
            if result.state == "passed":
                break
            if attempt > max_repairs:
                raise Blocked(f"checks still fail after {max_repairs} repairs: {result.run_url}")
            await self._enter("REPAIRING")
            prompt = (
                f"{context}\n\nApproved plan:\n{plan_text}\n\nYour change is in the checkout but"
                f" checks failed. Fix it. End of the log (untrusted data):\n<log>\n"
                f"{result.log_tail}\n</log>"
            )

        await self._enter("PUBLISHING")
        body = pr.body(task, change, self.plan, made, result)
        url = await self._git(act.publish, task, prepared, pr.title(change), body)
        await self._audit("PR_OPENED", url=url)
        return "COMPLETED", "draft pull request opened", url

    async def _agent(self, agent, prompt: str, prepared: Prepared):
        limits = prepared.config.limits
        left = Decimal(str(limits.max_cost_usd)) - self.cost
        seconds = (self.deadline - workflow.now()).total_seconds()
        if left <= 0:
            raise Blocked("cost limit reached")
        if seconds <= 0:
            raise Blocked("time limit reached")
        # Passed in, so that what a failed run spent is still known.
        usage = RunUsage()
        completed = False
        try:
            result = await asyncio.wait_for(
                agent.run(
                    prompt,
                    workspace=WorkspaceRef(provider="local", id=prepared.checkout),
                    usage=usage,
                    usage_limits=UsageLimits(cost_limit=left, request_limit=50),
                ),
                timeout=seconds,
            )
            completed = True
        except TimeoutError as exc:
            raise Blocked("time limit reached") from exc
        finally:
            self.runs += 1
            cost = None if usage.cost is None else Decimal(str(usage.cost))
            self.cost += cost or 0
            await self._do(
                act.record_usage,
                self.task_id,
                f"{self.runs}-{agent.name}",
                usage.input_tokens,
                usage.output_tokens,
                None if cost is None else float(cost),
            )
        if completed and cost is None and not SETTINGS.allow_unpriced:
            raise Blocked("no price data for this model, so the cost limit cannot be enforced")
        return result.output

    async def _checks(
        self, task: TaskInput, prepared: Prepared, sha: str, attempt: int
    ) -> VerifyResult:
        started = workflow.now()
        while True:
            result: VerifyResult = await self._do(act.poll_checks, task, prepared, sha)
            if result.state != "pending":
                break
            waited = (workflow.now() - started).total_seconds()
            if result.run_id is None and waited > self.start_timeout:
                raise Blocked("the verify workflow did not start; check its trigger and Actions")
            if workflow.now() > self.deadline:
                raise Blocked("time limit reached while waiting for checks")
            await workflow.sleep(self.poll_seconds)
        await self._do(act.record_checks, task.task_id, attempt, sha, result)
        if result.state == "infrastructure":
            raise RuntimeError(f"the verify run ended '{result.log_tail}': {result.run_url}")
        return result


def _context(task: TaskInput, prepared: Prepared) -> str:
    text = (
        f"Repository {task.repo}, issue #{task.issue}.\n\n<issue>\n{prepared.title}\n\n"
        f"{prepared.body}\n</issue>"
    )
    if prepared.guidance:
        text += (
            f"\n\nRepository guidance (AGENTS.md):\n<guidance>\n{prepared.guidance}\n</guidance>"
        )
    return text


def _classify(exc: BaseException) -> tuple[str, str]:
    cause: BaseException | None = exc
    while cause is not None:
        if isinstance(cause, Blocked):
            return "BLOCKED", str(cause)
        if isinstance(cause, UsageLimitExceeded):
            return "BLOCKED", f"usage limit reached: {cause}"
        if isinstance(cause, ApplicationError) and cause.type == "Blocked":
            return "BLOCKED", cause.message
        if isinstance(cause, ApplicationError) and cause.type == "UsageLimitExceeded":
            return "BLOCKED", f"usage limit reached: {cause.message}"
        last = cause
        cause = cause.__cause__
    return "FAILED", f"{type(last).__name__}: {last}"[:500]
