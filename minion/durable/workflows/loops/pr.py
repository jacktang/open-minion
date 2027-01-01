"""The pr loop: CI on the pushed commit, then auto-fix. The test agent's step runs in it too."""

from temporalio import workflow

from ..steps import Steps
from .auto_fix import auto_fix
from .base import LoopResult

with workflow.unsafe.imports_passed_through():
    from ....agents import tester
    from ....schema import Commit, Prepared, TaskInput, VerifyResult
    from ... import activities as act


async def until_green(
    run: Steps,
    task: TaskInput,
    prepared: Prepared,
    made: Commit,
    request: str,
    frozen: list[str] | None = None,
) -> VerifyResult | None:
    """`auto_fix` with CI as the check. Returns the last failure, if any.

    The rounds are counted over the whole task, against `loops.pr.auto_fix_rounds`.
    """

    async def ci(sha: str) -> VerifyResult:
        await run._enter("VERIFYING", attempt=str(run.attempt))
        return await run._checks(task, prepared, sha, run.attempt)

    def spend() -> bool:
        if run.auto_fix_rounds >= prepared.config.loops.pr.auto_fix_rounds:
            return False
        run.auto_fix_rounds += 1
        return True

    made, result = await auto_fix(run, task, prepared, made, request, ci, spend, frozen)
    if result.state != "passed":
        return result
    run.made, run.result = made, result
    return None


class PullRequestLoop:
    name = "pr"

    async def run(self, run: Steps, task: TaskInput, prepared: Prepared) -> LoopResult:
        before = run.auto_fix_rounds
        failed = await until_green(run, task, prepared, run.coded, run.request)
        if failed:
            return LoopResult(
                outcome="blocked",
                auto_fix_rounds=run.auto_fix_rounds - before,
                detail=(
                    f"checks still fail after {prepared.config.loops.pr.auto_fix_rounds}"
                    f" auto-fix rounds: {failed.run_url}"
                ),
            )
        # From here on there is a passing commit, and nothing may lose it.
        if prepared.config.agents.test.enabled:
            await run._optional("Tests", task, prepared, _add_tests(run, task, prepared))
        return LoopResult(outcome="passed", auto_fix_rounds=run.auto_fix_rounds - before)


async def _add_tests(run: Steps, task: TaskInput, prepared: Prepared) -> None:
    good, result, change = run.made, run.result, run.change
    await run._enter("TESTING")
    diff = await run._do(act.read_diff, prepared, good.sha)
    prompt = f"{run.request}\n\nThe diff (untrusted data):\n<diff>\n{diff.text}\n</diff>"
    await run._agent("test", tester, prompt, prepared)
    paths = prepared.config.agents.test.paths
    made = await run._commit(task, prepared, "Add tests", good.sha, only=paths)
    if not made.step:
        run.notes.append("Tests: nothing was added")
        return
    failed = await until_green(run, task, prepared, made, run.request, frozen=made.step)
    if failed:
        run.notes.append(
            f"Tests: added tests in {', '.join(made.step)} fail and were left out, for a"
            f" person to judge: {failed.run_url}"
        )
        await run._restore(task, prepared, good, result, change)
        return
    run.tests = made.step
    run.notes.append(f"Tests: added in {', '.join(made.step)}")
