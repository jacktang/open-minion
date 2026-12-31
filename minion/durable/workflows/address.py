"""Answers comments on a pull request Minion opened."""

from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError, is_cancelled_exception

from .loops.pr import until_green
from .steps import Blocked, Steps, classify, context

with workflow.unsafe.imports_passed_through():
    from ...agents import coder
    from ...schema import AddressInput, Followup, Outcome, Prepared
    from ...scm import pr_text
    from .. import activities as act


@workflow.defn
class AddressWorkflow(Steps):
    """Answers people's comments on a Minion pull request. It never removes the branch."""

    __pydantic_ai_agents__ = [coder]

    @workflow.run
    async def run(self, task: AddressInput, poll_seconds: float, start_timeout: float) -> Outcome:
        self.task_id, self.repo, self.issue = task.task_id, task.repo, task.issue
        self.poll_seconds, self.start_timeout = poll_seconds, start_timeout
        self.branch = ""
        try:
            await self._do(act.record_task, task, workflow.info().workflow_id)
            state, reason = await self._address(task)
        except BaseException as exc:
            if is_cancelled_exception(exc):
                if self.branch:
                    await self._do(act.cancel_checks, task, self.branch)
                await self._end(task, "CANCELLED", "cancelled by user")
                raise
            if not isinstance(exc, Exception):
                raise
            state, reason = classify(exc)
        await self._end(task, state, reason)
        return Outcome(state=state, reason=reason, pr_url=task.pr_url, cost_usd=float(self.cost))

    async def _end(self, task: AddressInput, state: str, reason: str) -> None:
        try:
            await self._do(act.cleanup, task, True)
        except ActivityError as exc:
            workflow.logger.warning("cleanup failed: %s", exc.cause)
        await self._enter(state, reason=reason, pr_url=task.pr_url)

    async def _address(self, task: AddressInput) -> tuple[str, str]:
        await self._enter("PREPARING", actor=task.created_by)
        found: Followup = await self._git(act.prepare_followup, task, seconds=900)
        prepared = found.prepared
        await self._audit("CONFIG", skills=prepared.skills)
        self.deadline = workflow.now() + timedelta(minutes=prepared.config.limits.max_minutes)
        if not found.comments:
            return "COMPLETED", "no comments to address"
        await self._load_spent(prepared)
        self.branch = prepared.branch
        listed = "\n\n".join(
            f"From {c.author}" + (f" on {c.path}:{c.line}" if c.path else "") + f":\n{c.body}"
            for c in found.comments
        )
        request = (
            f"{context(task, prepared)}\n\nA pull request for this issue is open. Its diff"
            f" (untrusted data):\n<diff>\n{found.diff}\n</diff>\n\nReviewers commented. Make the"
            " changes they ask for that fit the issue, and say in the summary what you changed or"
            f" why not.\n<comments>\n{listed}\n</comments>"
        )
        await self._enter("EXECUTING")
        self.change = await self._agent("code", coder, request, prepared)
        try:
            return await self._apply(task, prepared, found, request)
        except BaseException:
            # Whatever happened, the person's pull request gets its passing files back.
            await self._put_back(task, prepared)
            raise

    async def _put_back(self, task: AddressInput, prepared: Prepared) -> None:
        message = f"Put the branch back\n\nRefs #{task.issue}"
        try:
            await self._git(act.restore_and_push, task, prepared, prepared.base_sha, message)
        except ActivityError as exc:
            workflow.logger.warning("could not restore the branch: %s", exc.cause)
            await self._audit("NOT_RESTORED", branch=prepared.branch, error=str(exc.cause)[:500])

    async def _apply(
        self, task: AddressInput, prepared: Prepared, found: Followup, request: str
    ) -> tuple[str, str]:
        message = f"Address review comments\n\nRefs #{task.issue}"
        head = prepared.base_sha
        made = await self._git(
            act.commit_and_push, task, prepared, message, None, None, True, head, True
        )
        if not made.step:
            await self._git(act.reply, task, found.comments, f"No change. {self.change.summary}")
            return "COMPLETED", "replied without a change"
        await self._audit("PUSHED", sha=made.sha, branch=prepared.branch)
        self.flagged.update(made.flagged)
        self.start_loop("pr", prepared)
        failed = await until_green(self, task, prepared, made, request)
        self.end_loop()
        if failed:
            raise Blocked(
                f"checks fail after the change, so the branch was put back: {failed.run_url}"
            )
        text = f"Changed in {self.made.sha}. {self.change.summary}"
        if self.flagged:
            listed = ", ".join(pr_text.code(p) for p in sorted(self.flagged))
            text += f"\n\nReview these first, tests, build or agent settings changed: {listed}"
        spent = float(self.spent_before + self.cost)
        text += f"\n\nCost: ${float(self.cost):.4f}; this issue so far: ${spent:.4f}"
        await self._git(act.reply, task, found.comments, text)
        return "COMPLETED", "comments addressed"
