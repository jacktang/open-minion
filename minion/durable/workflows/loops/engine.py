"""Runs the loops in order. Workflow code: no I/O, clock or randomness of its own."""

from temporalio import workflow

from ..steps import LoopTimeout, Steps
from .approval import ApprovalLoop
from .base import Loop, LoopResult
from .inner import InnerLoop
from .pr import PullRequestLoop
from .review import ReviewLoop

with workflow.unsafe.imports_passed_through():
    from ....schema import Prepared, TaskInput


class LoopEngine:
    # A fixed list in code: the order matters for safety, and a repository must not be able to
    # change which checks can be skipped. A loop added while tasks are running needs a
    # `workflow.patched` guard, so that they keep their old order.
    DELIVERY: tuple[Loop, ...] = (InnerLoop(), PullRequestLoop(), ReviewLoop())

    # After the pull request is open, in its own workflow, because it waits for days.
    AFTER_PUBLISH: tuple[Loop, ...] = (ApprovalLoop(),)

    async def run(
        self,
        run: Steps,
        task: TaskInput,
        prepared: Prepared,
        loops: tuple[Loop, ...] = DELIVERY,
    ) -> LoopResult:
        """Stops at the first loop that blocks, and returns the last result."""
        for loop in loops:
            if not run.resumed:
                await run._audit("LOOP_STARTED", loop=loop.name)
            run.start_loop(loop.name, prepared)
            try:
                result = await loop.run(run, task, prepared)
            except LoopTimeout as exc:
                result = LoopResult(outcome="blocked", detail=str(exc))
            finally:
                run.end_loop()
            await run._audit("LOOP_ENDED", loop=loop.name, **result.model_dump())
            if result.outcome == "blocked":
                break
        return result
