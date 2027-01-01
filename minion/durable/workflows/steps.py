"""What every workflow of a task shares: state, budgets, agent runs, commits and checks."""

import asyncio
from datetime import datetime, timedelta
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

    from ...agents import SETTINGS, team_skills
    from ...factory import model_rules
    from ...schema import (
        LOADED_SKILLS,
        ApprovalInput,
        Commit,
        Plan,
        Prepared,
        ReviewFinding,
        Role,
        Spend,
        TaskInput,
        VerifyResult,
        skill_name,
    )
    from .. import activities as act

# About four minutes of backoff, to ride out rate limits and short outages.
RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    maximum_interval=timedelta(minutes=1),
    maximum_attempts=9,
)


class Blocked(Exception):
    """A person must change something."""


class LoopTimeout(Blocked):
    """A loop used up its time budget."""


class Steps(PydanticAIWorkflow):
    """What every workflow of a task shares."""

    def __init__(self) -> None:
        self.state = "PREPARING"
        self.task_id = ""
        self.seq = 0
        self.resumed = False  # a loop carried on from an earlier run of its workflow
        self.watch: ApprovalInput | None = None
        self.cost = Decimal(0)
        self.runs = 0
        self.repo = ""
        self.issue = 0
        self.spent_before = Decimal(0)  # by earlier tasks on the issue
        self.ledger: list[Spend] = []
        self.loop = ""  # the loop running now
        self.loop_deadline: datetime | None = None
        self.latest: Commit | None = None  # the last commit `auto_fix` checked
        self.plan: Plan | None = None
        # What the loops start from.
        self.issue_text = ""
        self.request = ""  # the issue with its approved plan
        self.coded: Commit | None = None  # the coding agent's commit, pushed by the inner loop
        self.auto_fix_rounds = 0
        self.attempt = 0
        self.notes: list[str] = []
        self.findings: list[ReviewFinding] = []
        self.review_truncated = False
        self.reviewed_sha = ""  # covered by review, with nothing serious left open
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

    def start_loop(self, name: str, prepared: Prepared) -> None:
        # The approval loop has `max_days` instead: it waits for a person.
        minutes = getattr(getattr(prepared.config.loops, name), "max_minutes", None)
        self.loop = name
        self.loop_deadline = workflow.now() + timedelta(minutes=minutes) if minutes else None

    def end_loop(self) -> None:
        self.loop, self.loop_deadline = "", None

    def _time_left(self) -> tuple[float, Blocked]:
        """Seconds to the nearer deadline, and what to raise when they are gone."""
        if self.loop_deadline is not None and self.loop_deadline < self.deadline:
            left = self.loop_deadline - workflow.now()
            return left.total_seconds(), LoopTimeout(f"the {self.loop} loop's time budget ran out")
        return (self.deadline - workflow.now()).total_seconds(), Blocked("time limit reached")

    async def _load_spent(self, prepared: Prepared) -> None:
        """Reads what the issue has cost, and stops here if nothing is left of its budget."""
        spent = await self._do(act.issue_spent, self.repo, self.issue, self.task_id)
        self.spent_before = Decimal(str(spent))
        limit = prepared.config.budget.issue_usd
        if self.spent_before >= Decimal(str(limit)):
            raise Blocked(f"issue budget reached: ${spent:.2f} of ${limit:g} already spent")

    async def _commit(
        self,
        task: TaskInput,
        prepared: Prepared,
        title: str,
        previous: str,
        only=None,
        frozen=None,
        push: bool = True,
    ) -> Commit:
        message = f"{title}\n\nRefs #{task.issue}"
        made = await self._git(
            act.commit_and_push, task, prepared, message, only, frozen, False, previous, push
        )
        if push:
            await self._audit("PUSHED", sha=made.sha, branch=prepared.branch)
        return made

    async def _optional(self, name: str, task: TaskInput, prepared: Prepared, work) -> str:
        """A later role never costs the passing commit: on any failure, restore it.

        Returns why the work did not do its job, or "".
        """
        good, result, change = self.made, self.result, self.change
        try:
            return await work or ""
        except Exception as exc:
            if is_cancelled_exception(exc):
                raise
            _, reason = classify(exc)
            self.notes.append(f"{name} did not finish: {reason}")
            await self._restore(task, prepared, good, result, change)
            return reason

    async def _restore(self, task, prepared, good: Commit, result: VerifyResult, change) -> None:
        """Puts the branch back to the files of a passing commit, with a new commit."""
        # Putting it back must not be cut short by the budget that ran out.
        self.loop_deadline = None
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
        await self._enter("VERIFYING", attempt=str(self.attempt))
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
        budget = prepared.config.budget
        name = prepared.config.model_name(role)
        model = model_rules.encode(prepared.config.models[name]) if name else None
        skills = [skill_name(ref) for ref in prepared.config.skills_for(role)]
        task_left = Decimal(str(budget.task_usd)) - self.cost
        issue_left = Decimal(str(budget.issue_usd)) - self.spent_before - self.cost
        left = min(task_left, issue_left)
        if left <= 0:
            raise Blocked(
                "issue budget reached" if issue_left < task_left else "task budget reached"
            )
        seconds, out_of_time = self._time_left()
        if seconds <= 0:
            raise out_of_time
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
            raise out_of_time from exc
        finally:
            self.runs += 1
            cost = None if usage.cost is None else Decimal(str(usage.cost))
            self.cost += cost or 0
            spend = Spend(
                task_id=self.task_id,
                run=f"{self.runs}-{agent.name}",
                repo=self.repo,
                issue=self.issue,
                loop=self.loop,
                role=role,
                model=prepared.config.models[name].model if name else SETTINGS.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_usd=None if cost is None else float(cost),
            )
            self.ledger.append(spend)
            await self._do(act.record_usage, spend)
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

    async def _inner_checks(self, prepared: Prepared, sha: str) -> VerifyResult:
        seconds, out_of_time = self._time_left()
        if seconds <= 0:
            raise out_of_time
        # Containers run inside the activity. Heartbeats let a cancel or a dead worker show.
        running = workflow.execute_activity(
            act.run_inner_checks,
            args=[prepared, sha],
            start_to_close_timeout=timedelta(hours=2),
            heartbeat_timeout=timedelta(seconds=60),
            retry_policy=RETRY,
            cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
        )
        try:
            return await asyncio.wait_for(running, timeout=seconds)
        except TimeoutError as exc:
            raise out_of_time from exc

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
            seconds, out_of_time = self._time_left()
            if seconds <= 0:
                raise out_of_time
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
