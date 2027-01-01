"""Waits for the decision on a pull request, apart from the task that opened it."""

from temporalio import workflow
from temporalio.exceptions import WorkflowAlreadyStartedError

from .loops import LoopEngine
from .main import MainWorkflow
from .steps import Steps

with workflow.unsafe.imports_passed_through():
    from ...schema import ApprovalInput, MainInput, MainState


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
        if watch.seen and watch.seen.state == "merged" and not task.local:
            await self._watch_main(watch)
        return result.detail

    async def _watch_main(self, watch: ApprovalInput) -> None:
        """Starts the merge loop for the repository, unless it is already running."""
        if watch.prepared.config.loops.pr.provider != "github-actions":
            return
        try:
            await workflow.start_child_workflow(
                MainWorkflow.run,
                MainInput(state=MainState(repo=watch.task.repo)),
                id=f"minion-main/{watch.task.repo}".lower(),
                parent_close_policy=workflow.ParentClosePolicy.ABANDON,
            )
        except WorkflowAlreadyStartedError:
            pass
