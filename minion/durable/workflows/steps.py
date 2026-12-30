"""What every workflow of a task shares: state, budgets, agent runs, commits and checks."""

import asyncio
from datetime import timedelta
from decimal import Decimal

from pydantic_ai_harness.temporal import PydanticAIWorkflow
from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError, is_cancelled_exception

with workflow.unsafe.imports_passed_through():
    from pydantic_ai import UsageLimits
    from pydantic_ai.exceptions import UsageLimitExceeded
    from pydantic_ai.usage import RunUsage
    from pydantic_ai.workspaces import WorkspaceRef

    from ...agents import SETTINGS, coder, team_skills
    from ...factory import model_rules
    from ...schema import (
        LOADED_SKILLS,
        Commit,
        Plan,
        Prepared,
        ReviewFinding,
        Role,
        TaskInput,
        VerifyResult,
        skill_name,
    )
    from ...scm import pr_text
    from .. import activities as act

# About four minutes of backoff, to ride out rate limits and short outages.
RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    maximum_interval=timedelta(minutes=1),
    maximum_attempts=9,
)


class Blocked(Exception):
    """A person must change something."""


class Steps(PydanticAIWorkflow):
    """What every workflow of a task shares."""

    def __init__(self) -> None:
        self.state = "PREPARING"
        self.task_id = ""
        self.seq = 0
        self.cost = Decimal(0)
        self.runs = 0
        self.plan: Plan | None = None
        self.auto_fix_rounds = 0
        self.attempt = 0
        self.notes: list[str] = []
        self.findings: list[ReviewFinding] = []
        self.tests: list[str] = []  # files the test role added
        self.flagged: set[str] = set()
        self.decision: tuple[bool, str, str] | None = None
        self.poll_seconds = 20.0
        self.start_timeout = 600.0

    @workflow.query
    def status(self) -> dict:
        return {"task_id": self.task_id, "state": self.state, "cost_usd": float(self.cost)}

    async def _do(self, fn, *args, seconds: int = 300):
        return await workflow.execute_activity(
            fn,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=seconds),
            retry_policy=RETRY,
        )

    async def _git(self, fn, *args, seconds: int = 300):
        """For activities that write: on cancel, wait for them to end so cleanup sees it."""
        return await workflow.execute_activity(
            fn,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=seconds),
            retry_policy=RETRY,
            cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
        )

    async def _audit(self, type: str, actor: str = "minion", **detail) -> None:
        self.seq += 1
        await self._do(act.record_event, self.task_id, self.seq, type, actor, detail)

    async def _enter(self, state: str, actor: str = "minion", **detail: str) -> None:
        self.state = state
        self.seq += 1
        await self._do(act.record_state, self.task_id, self.seq, state, actor, detail)

    async def _commit(
        self,
        task: TaskInput,
        prepared: Prepared,
        title: str,
        previous: str,
        only=None,
        frozen=None,
    ) -> Commit:
        message = f"{title}\n\nRefs #{task.issue}"
        made = await self._git(
            act.commit_and_push, task, prepared, message, only, frozen, False, previous
        )
        await self._audit("PUSHED", sha=made.sha, branch=prepared.branch)
        return made

    async def _until_green(
        self,
        task: TaskInput,
        prepared: Prepared,
        made: Commit,
        request: str,
        frozen: list[str] | None = None,
    ) -> VerifyResult | None:
        """Verifies and auto-fixes within `auto_fix_rounds`. Returns the last failure, if any."""
        while True:
            self.attempt += 1
            await self._enter("VERIFYING")
            result = await self._checks(task, prepared, made.sha, self.attempt)
            if result.state == "passed":
                self.made, self.result = made, result
                return None
            if self.auto_fix_rounds >= prepared.config.limits.auto_fix_rounds:
                return result
            self.auto_fix_rounds += 1
            await self._enter("AUTO_FIXING")
            prompt = (
                f"{request}\n\nYour change is in the checkout but checks failed. Fix it."
                f" End of the log (untrusted data):\n<log>\n{result.log_tail}\n</log>"
            )
            if frozen:
                prompt += f"\nDo not edit these test files: {', '.join(frozen)}"
            self.change = await self._agent("code", coder, prompt, prepared)
            made = await self._commit(
                task, prepared, pr_text.title(self.change), made.sha, frozen=frozen
            )
            self.flagged.update(made.flagged)

    async def _optional(self, name: str, task: TaskInput, prepared: Prepared, work) -> None:
        """A later role never costs the passing commit: on any failure, restore it."""
        good, result, change = self.made, self.result, self.change
        try:
            await work
        except Exception as exc:
            if is_cancelled_exception(exc):
                raise
            _, reason = classify(exc)
            self.notes.append(f"{name} did not finish: {reason}")
            await self._restore(task, prepared, good, result, change)

    async def _restore(self, task, prepared, good: Commit, result: VerifyResult, change) -> None:
        """Puts the branch back to the files of a passing commit, with a new commit."""
        message = f"Restore the last passing files\n\nRefs #{task.issue}"
        sha = await self._git(act.restore_and_push, task, prepared, good.sha, message)
        self.made, self.result, self.change = good, result, change
        if sha == good.sha:
            return
        await self._audit("RESTORED", sha=sha, files_of=good.sha)
        self.made = good.model_copy(update={"sha": sha})
        # The files passed before, so verifying them may run past the deadline.
        self.deadline = max(self.deadline, workflow.now() + timedelta(seconds=self.start_timeout))
        self.attempt += 1
        try:
            check = await self._checks(task, prepared, sha, self.attempt)
            problem = "" if check.state == "passed" else f"checks failed: {check.run_url}"
        except Exception as exc:
            if is_cancelled_exception(exc):
                raise
            check, problem = None, classify(exc)[1]
        if problem:
            self.notes.append(
                f"The checks shown are for {good.sha}. Commit {sha} has the same files but did"
                f" not verify again: {problem}"
            )
        else:
            self.result = check

    async def _agent(
        self,
        role: Role,
        agent,
        prompt: str,
        prepared: Prepared,
        timeout: timedelta | None = None,
        requests: int = 50,
    ):
        limits = prepared.config.limits
        name = prepared.config.model_name(role)
        model = model_rules.encode(prepared.config.models[name]) if name else None
        skills = [skill_name(ref) for ref in prepared.config.skills_for(role)]
        left = Decimal(str(limits.max_cost_usd)) - self.cost
        seconds = (self.deadline - workflow.now()).total_seconds()
        if left <= 0:
            raise Blocked("cost limit reached")
        if seconds <= 0:
            raise Blocked("time limit reached")
        if timeout:
            seconds = min(seconds, timeout.total_seconds())
        # Passed in, so that what a failed run spent is still known.
        usage = RunUsage()
        completed = False
        try:
            result = await asyncio.wait_for(
                agent.run(
                    prompt,
                    model=model,
                    capabilities=team_skills(LOADED_SKILLS, skills),
                    workspace=WorkspaceRef(provider="local", id=prepared.checkout),
                    usage=usage,
                    usage_limits=UsageLimits(cost_limit=left, request_limit=requests),
                ),
                timeout=seconds,
            )
            completed = True
        except TimeoutError as exc:
            raise Blocked("time limit reached") from exc
        finally:
            self.runs += 1
            cost = None if usage.cost is None else Decimal(str(usage.cost))
            self.cost += cost or 0
            await self._do(
                act.record_usage,
                self.task_id,
                f"{self.runs}-{agent.name}",
                prepared.config.models[name].model if name else "",
                usage.input_tokens,
                usage.output_tokens,
                None if cost is None else float(cost),
            )
        if completed and cost is None and not SETTINGS.allow_unpriced:
            raise Blocked("no price data for this model, so the cost limit cannot be enforced")
        return result.output

    async def _poll(self, task: TaskInput, prepared: Prepared, sha: str) -> VerifyResult:
        if not task.local:
            return await self._do(act.poll_checks, task, prepared, sha)
        # The containers run inside the activity. Heartbeats let a cancel or a dead worker show.
        return await workflow.execute_activity(
            act.poll_checks,
            args=[task, prepared, sha],
            start_to_close_timeout=timedelta(hours=2),
            heartbeat_timeout=timedelta(seconds=60),
            retry_policy=RETRY,
            cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
        )

    async def _checks(
        self, task: TaskInput, prepared: Prepared, sha: str, attempt: int
    ) -> VerifyResult:
        started = workflow.now()
        while True:
            # Local checks run inside the activity, so it needs much longer.
            result: VerifyResult = await self._poll(task, prepared, sha)
            if result.state != "pending":
                break
            waited = (workflow.now() - started).total_seconds()
            if result.run_id is None and waited > self.start_timeout:
                raise Blocked(
                    "the checks did not start; check the trigger and setup of the CI provider"
                )
            if workflow.now() > self.deadline:
                raise Blocked("time limit reached while waiting for checks")
            await workflow.sleep(self.poll_seconds)
        await self._do(act.record_checks, task.task_id, attempt, sha, result)
        if result.state == "infrastructure":
            raise RuntimeError(f"the checks ended '{result.log_tail}': {result.run_url}")
        return result


def context(task: TaskInput, prepared: Prepared) -> str:
    text = (
        f"Repository {task.repo}, issue #{task.issue}.\n\n<issue>\n{prepared.title}\n\n"
        f"{prepared.body}\n</issue>"
    )
    if prepared.guidance:
        text += (
            f"\n\nRepository guidance (AGENTS.md):\n<guidance>\n{prepared.guidance}\n</guidance>"
        )
    return text


def classify(exc: BaseException) -> tuple[str, str]:
    cause: BaseException | None = exc
    while cause is not None:
        if isinstance(cause, Blocked):
            return "BLOCKED", str(cause)
        if isinstance(cause, UsageLimitExceeded):
            return "BLOCKED", f"usage limit reached: {cause}"
        if isinstance(cause, ApplicationError) and cause.type == "Blocked":
            return "BLOCKED", cause.message
        if isinstance(cause, ApplicationError) and cause.type == "UsageLimitExceeded":
            return "BLOCKED", f"usage limit reached: {cause.message}"
        last = cause
        cause = cause.__cause__
    return "FAILED", f"{type(last).__name__}: {last}"[:500]
