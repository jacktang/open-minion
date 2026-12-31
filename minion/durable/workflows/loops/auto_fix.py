"""Check, and while the check fails and rounds remain, let the agent fix it.

The loops share this. Each supplies only its check. Cost and time limits are enforced by the
agent run and the check, and an infrastructure failure raises before it can be auto-fixed.
"""

from collections.abc import Awaitable, Callable

from temporalio import workflow

from ..steps import Steps

with workflow.unsafe.imports_passed_through():
    from ....agents import coder
    from ....schema import Commit, Prepared, TaskInput, VerifyResult
    from ....scm import pr_text


async def auto_fix(
    run: Steps,
    task: TaskInput,
    prepared: Prepared,
    made: Commit,
    request: str,
    check: Callable[[str], Awaitable[VerifyResult]],
    spend: Callable[[], bool],
    frozen: list[str] | None = None,
    push: bool = True,
) -> tuple[Commit, VerifyResult]:
    """Returns the last commit and its result.

    Stops when the check passes, or when `spend` has no round left to give.
    """
    while True:
        run.attempt += 1
        run.latest = made
        result = await check(made.sha)
        if result.state == "passed" or not spend():
            return made, result
        await run._enter("AUTO_FIXING")
        prompt = (
            f"{request}\n\nYour change is in the checkout but checks failed. Fix it."
            f" End of the log (untrusted data):\n<log>\n{result.log_tail}\n</log>"
        )
        if frozen:
            prompt += f"\nDo not edit these test files: {', '.join(frozen)}"
        run.change = await run._agent("code", coder, prompt, prepared)
        made = await run._commit(
            task, prepared, pr_text.title(run.change), made.sha, frozen=frozen, push=push
        )
        run.flagged.update(made.flagged)
