"""What a loop is."""

from typing import Literal, Protocol

from temporalio import workflow

from ..steps import Steps

with workflow.unsafe.imports_passed_through():
    from pydantic import BaseModel

    from ....schema import Prepared, TaskInput


class LoopResult(BaseModel):
    # "skipped": it could not check anything. "failed": the change goes on without it passing.
    outcome: Literal["passed", "failed", "blocked", "skipped"]
    auto_fix_rounds: int = 0  # rounds used on failing checks
    detail: str = ""


class Loop(Protocol):
    name: str  # as in the audit log

    async def run(self, run: Steps, task: TaskInput, prepared: Prepared) -> LoopResult: ...
