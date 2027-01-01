"""The inner loop: checks in a sandbox and auto-fix, before the first push.

It never blocks. Whatever happens to the checks, the change is pushed, and the pr loop decides.
"""

from temporalio import workflow

from ..steps import LoopTimeout, Steps
from .auto_fix import auto_fix
from .base import LoopResult

with workflow.unsafe.imports_passed_through():
    from ....schema import Check, Prepared, TaskInput, VerifyResult
    from ... import activities as act


class InnerLoop:
    name = "inner"

    async def run(self, run: Steps, task: TaskInput, prepared: Prepared) -> LoopResult:
        limit = prepared.config.loops.inner.auto_fix_rounds
        used = 0
        base: VerifyResult | None = None  # asked for only once a check fails
        sandbox_failed = False

        async def check(sha: str) -> VerifyResult:
            nonlocal base, sandbox_failed
            await run._enter("CHECKING", attempt=str(run.attempt))
            result = await run._inner_checks(prepared, sha)
            # Named apart from the CI's steps, which share the records.
            steps = [Check(step=f"inner:{c.step}", status=c.status) for c in result.checks]
            recorded = result.model_copy(update={"checks": steps})
            await run._do(act.record_checks, task.task_id, run.attempt, sha, recorded)
            sandbox_failed = result.state == "infrastructure"
            if result.state == "failed" and base is None:
                base = await run._inner_checks(prepared, prepared.base_sha)
            return result

        def spend() -> bool:
            nonlocal used
            # A failure the change did not cause is not the agent's to fix.
            broken = base is not None and base.state != "passed"
            if sandbox_failed or broken or used >= limit:
                return False
            used += 1
            return True

        timed_out = False
        try:
            made, result = await auto_fix(
                run, task, prepared, run.coded, run.request, check, spend, push=False
            )
        except LoopTimeout:
            timed_out, made, result = True, run.latest, None
            await run._git(act.reset_checkout, prepared, made.sha)
        await run._git(act.push_commit, task, prepared, made.sha)
        await run._audit("PUSHED", sha=made.sha, branch=prepared.branch)
        run.coded = made

        rounds = f"{used} auto-fix round{'' if used == 1 else 's'}"
        if result and result.state == "passed":
            if used:
                run.notes.append(f"Inner loop: passed after {rounds}")
            return LoopResult(outcome="passed", auto_fix_rounds=used)
        if timed_out:
            outcome, detail = "failed", "its time budget ran out; pushed for CI to decide"
        elif sandbox_failed:
            outcome, detail = "skipped", "the sandbox failed, so the change was not checked"
        elif base is not None and base.state != "passed":
            outcome, detail = "skipped", "the checks already fail on the base commit"
        else:
            outcome, detail = "failed", f"still failing after {rounds}; pushed for CI to decide"
        run.notes.append(f"Inner loop: {detail}")
        return LoopResult(outcome=outcome, auto_fix_rounds=used, detail=detail)
