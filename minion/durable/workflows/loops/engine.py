"""Runs the loops in order. Workflow code: no I/O, clock or randomness of its own."""

from temporalio import workflow

from ..steps import Steps
from .base import Loop, LoopResult
from .pr import PullRequestLoop
from .review import ReviewLoop

with workflow.unsafe.imports_passed_through():
    from ....schema import Prepared, TaskInput


class LoopEngine:
    # A fixed list in code: the order matters for safety, and a repository must not be able to
    # change which checks can be skipped. A new loop needs its own `workflow.patched` guard, so
    # that tasks already running keep their old order.
    DELIVERY: tuple[Loop, ...] = (PullRequestLoop(), ReviewLoop())

    async def run(self, run: Steps, task: TaskInput, prepared: Prepared) -> LoopResult:
        """Stops at the first loop that blocks, and returns the last result."""
        # Tasks started before the engine have no loop events in their history.
        audit = workflow.patched("loop-engine")
        for loop in self.DELIVERY:
            if audit:
                await run._audit("LOOP_STARTED", loop=loop.name)
            result = await loop.run(run, task, prepared)
            if audit:
                await run._audit("LOOP_ENDED", loop=loop.name, **result.model_dump())
            if result.outcome == "blocked":
                break
        return result
