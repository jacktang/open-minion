"""Waits for the decision on a pull request, apart from the task that opened it."""

from temporalio import workflow

from .loops import LoopEngine
from .steps import Steps

with workflow.unsafe.imports_passed_through():
    from ...schema import ApprovalInput


@workflow.defn
class ApprovalWorkflow(Steps):
    """It holds no checkout and no task state: the task has already ended."""

    @workflow.run
    async def run(self, watch: ApprovalInput) -> str:
        task = watch.task
        self.task_id, self.repo, self.issue = task.task_id, task.repo, task.issue
        self.seq, self.resumed = watch.seq, watch.resumed
        if watch.opened_at is None:
            watch.opened_at = workflow.now()
        self.watch = watch
        engine = LoopEngine()
        result = await engine.run(self, task, watch.prepared, engine.AFTER_PUBLISH)
        return result.detail
