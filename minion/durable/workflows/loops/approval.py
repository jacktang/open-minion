"""The approval loop: watches the pull request until a person merges or closes it.

It records who approved which commit. It approves and merges nothing, and calls no model.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

from ..steps import Steps
from .base import LoopResult

with workflow.unsafe.imports_passed_through():
    from ....agents import SETTINGS
    from ....schema import ApprovalInput, Observation, Prepared, TaskInput
    from ... import activities as act

SLOW_AFTER = timedelta(days=1)
SLOW_FACTOR = 6  # five minutes becomes thirty


def state_of(seen: Observation) -> str:
    if seen.state == "merged":
        return "merged" if seen.approved else "merged without approval"
    if seen.state == "closed":
        return "rejected"
    if seen.changes_requested_by:
        return "changes requested"
    return "approved" if seen.approvals else "waiting"


class ApprovalLoop:
    name = "approval"

    async def run(self, run: Steps, task: TaskInput, prepared: Prepared) -> LoopResult:
        watch: ApprovalInput = run.watch
        opened = watch.opened_at
        expires = opened + timedelta(days=prepared.config.loops.approval.max_days)
        polls = 0
        while True:
            seen = await self._observe(run, watch)
            if seen and seen != watch.seen:
                watch.seen = seen
                watch.changes_requested |= bool(seen.changes_requested_by)
                await self._record(run, watch, state_of(seen))
                if seen.state != "open":
                    return _result(seen)
            now = workflow.now()
            if now >= expires:
                await self._record(run, watch, "expired")
                return LoopResult(outcome="skipped", detail="expired without a decision")
            polls += 1
            if polls >= watch.polls_per_run or workflow.info().is_continue_as_new_suggested():
                workflow.continue_as_new(watch.model_copy(update={"seq": run.seq, "resumed": True}))
            every = SETTINGS.approval_poll_seconds * (
                SLOW_FACTOR if now - opened > SLOW_AFTER else 1
            )
            await workflow.sleep(min(timedelta(seconds=every), expires - now))

    async def _observe(self, run: Steps, watch: ApprovalInput) -> Observation | None:
        try:
            return await run._do(act.observe_pr, watch)
        except ActivityError as exc:
            # A wait of days outlives an outage. An error no retry can fix ends the loop.
            if isinstance(exc.cause, ApplicationError) and exc.cause.non_retryable:
                raise
            workflow.logger.warning("could not read the pull request: %s", exc.cause)
            return None

    async def _record(self, run: Steps, watch: ApprovalInput, state: str) -> None:
        await run._do(act.record_approval, watch, state)
        seen = watch.seen
        detail = seen.model_dump(exclude={"state", "approvals"}) if seen else {}
        approved_by = [a.user for a in seen.approvals] if seen else []
        await run._audit("APPROVAL", status=state, approved_by=approved_by, **detail)


def _result(seen: Observation) -> LoopResult:
    state = state_of(seen)
    if state == "merged":
        by = ", ".join(a.user for a in seen.approvals)
        return LoopResult(outcome="passed", detail=f"approved by {by}")
    if state == "rejected":
        return LoopResult(outcome="failed", detail=f"closed without merging by {seen.closed_by}")
    return LoopResult(outcome="skipped", detail=f"merged without approval by {seen.merged_by}")
