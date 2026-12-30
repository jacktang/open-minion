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
    frozen: list[str] | None = None,
) -> VerifyResult | None:
    """Returns None once a commit passes, or else the last failure.

    The rounds are counted over the whole task, against `limits.auto_fix_rounds`.
    """
    while True:
        run.attempt += 1
        await run._enter("VERIFYING")
        result = await check(made.sha)
        if result.state == "passed":
            run.made, run.result = made, result
            return None
        if run.auto_fix_rounds >= prepared.config.limits.auto_fix_rounds:
            return result
        run.auto_fix_rounds += 1
        await run._enter("AUTO_FIXING")
        prompt = (
            f"{request}\n\nYour change is in the checkout but checks failed. Fix it."
            f" End of the log (untrusted data):\n<log>\n{result.log_tail}\n</log>"
        )
        if frozen:
            prompt += f"\nDo not edit these test files: {', '.join(frozen)}"
        run.change = await run._agent("code", coder, prompt, prepared)
        made = await run._commit(task, prepared, pr_text.title(run.change), made.sha, frozen=frozen)
        run.flagged.update(made.flagged)
