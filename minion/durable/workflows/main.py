"""The merge loop: one long-lived workflow per repository, watching its default branch."""

from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from ...agents import SETTINGS
    from ...schema import MainInput
    from .. import activities as act


@workflow.defn
class MainWorkflow:
    """People merge. This records main's health and prepares reverts."""

    @workflow.run
    async def run(self, watch: MainInput) -> None:
        polls = 0
        while True:
            try:
                watch.state = await workflow.execute_activity(
                    act.look_at_main,
                    watch.state,
                    start_to_close_timeout=timedelta(minutes=10),
                )
            except ActivityError as exc:
                # The watch outlives an outage. An error no retry can fix ends it.
                if isinstance(exc.cause, ApplicationError) and exc.cause.non_retryable:
                    raise
                workflow.logger.warning("could not look at main: %s", exc.cause)
            polls += 1
            if polls >= watch.polls_per_run or workflow.info().is_continue_as_new_suggested():
                workflow.continue_as_new(watch)
            await workflow.sleep(timedelta(seconds=SETTINGS.main_poll_seconds))
