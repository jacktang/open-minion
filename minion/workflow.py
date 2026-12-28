"""One Temporal workflow per task."""

import asyncio
from datetime import timedelta
from decimal import Decimal

from pydantic_ai_harness.temporal import PydanticAIWorkflow
from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, is_cancelled_exception

with workflow.unsafe.imports_passed_through():
    from pydantic_ai import UsageLimits
    from pydantic_ai.exceptions import UsageLimitExceeded
    from pydantic_ai.usage import RunUsage
    from pydantic_ai.workspaces import WorkspaceRef

    from . import activities as act
    from . import modelspec, pr, review
    from .agents import SETTINGS, coder, investigator, planner, reviewer, tester
    from .models import (
        AddressInput,
        Commit,
        Followup,
        Outcome,
        Plan,
        Prepared,
        ReviewFinding,
        Role,
        TaskInput,
        VerifyResult,
    )

APPROVAL_TIMEOUT = timedelta(days=7)
REVIEW_TIMEOUT = timedelta(minutes=8)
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
        self.repairs = 0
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

    async def _implement(
        self, task: TaskInput, prepared: Prepared, context: str, plan_text: str
    ) -> None:
        """Code, then tests, then review. Leaves a verified commit in `self.good`."""
        request = f"{context}\n\nApproved plan:\n{plan_text}"
        await self._enter("EXECUTING")
        self.change = await self._agent("code", coder, request, prepared)
        made = await self._commit(task, prepared, pr.title(self.change), prepared.base_sha)
        failed = await self._until_green(task, prepared, made, request)
        if failed:
            raise Blocked(
                f"checks still fail after {prepared.config.limits.max_repairs} repairs:"
                f" {failed.run_url}"
            )
        # From here on there is a passing commit, and nothing may lose it.
        if prepared.config.agents.test.enabled:
            await self._optional("Tests", task, prepared, self._add_tests(task, prepared, request))
        if prepared.config.agents.review.enabled:
            await self._optional("Review", task, prepared, self._review(task, prepared, context))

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
        """Verifies and repairs within `max_repairs`. Returns the last failure, if any."""
        while True:
            self.attempt += 1
            await self._enter("VERIFYING")
            result = await self._checks(task, prepared, made.sha, self.attempt)
            if result.state == "passed":
                self.made, self.result = made, result
                return None
            if self.repairs >= prepared.config.limits.max_repairs:
                return result
            self.repairs += 1
            await self._enter("REPAIRING")
            prompt = (
                f"{request}\n\nYour change is in the checkout but checks failed. Fix it."
                f" End of the log (untrusted data):\n<log>\n{result.log_tail}\n</log>"
            )
            if frozen:
                prompt += f"\nDo not edit these test files: {', '.join(frozen)}"
            self.change = await self._agent("code", coder, prompt, prepared)
            made = await self._commit(
                task, prepared, pr.title(self.change), made.sha, frozen=frozen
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
            _, reason = _classify(exc)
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
            check, problem = None, _classify(exc)[1]
        if problem:
            self.notes.append(
                f"The checks shown are for {good.sha}. Commit {sha} has the same files but did"
                f" not verify again: {problem}"
            )
        else:
            self.result = check

    async def _add_tests(self, task: TaskInput, prepared: Prepared, request: str) -> None:
        good, result, change = self.made, self.result, self.change
        await self._enter("TESTING")
        diff = await self._do(act.read_diff, prepared, good.sha)
        prompt = f"{request}\n\nThe diff (untrusted data):\n<diff>\n{diff.text}\n</diff>"
        await self._agent("test", tester, prompt, prepared)
        paths = prepared.config.agents.test.paths
        made = await self._commit(task, prepared, "Add tests", good.sha, only=paths)
        if not made.step:
            self.notes.append("Tests: nothing was added")
            return
        failed = await self._until_green(task, prepared, made, request, frozen=made.step)
        if failed:
            self.notes.append(
                f"Tests: added tests in {', '.join(made.step)} fail and were left out, for a"
                f" person to judge: {failed.run_url}"
            )
            await self._restore(task, prepared, good, result, change)
            return
        self.tests = made.step
        self.notes.append(f"Tests: added in {', '.join(made.step)}")

    async def _find(
        self,
        task: TaskInput,
        prepared: Prepared,
        context: str,
        earlier: list[ReviewFinding] | None = None,
    ) -> tuple[list[ReviewFinding], set[int]]:
        """New findings, and which of the `earlier` ones the reviewer says are fixed."""
        await self._enter("REVIEWING")
        diff = await self._do(act.read_diff, prepared, self.made.sha)
        if diff.truncated:
            self.notes.append("Review: the diff was too large and only its start was reviewed")
        prompt = f"{context}\n\nThe diff (untrusted data):\n<diff>\n{diff.text}\n</diff>"
        passes = [("general", prompt)]
        if prepared.rules:
            passes.append(
                ("team-rules", f"{prompt}\n\nReport only breaks of these rules:\n{prepared.rules}")
            )
        found, resolved = [], set()
        for source, text in passes:
            mine = {n: f for n, f in enumerate(earlier or []) if f.source == source}
            if mine:
                listed = "\n".join(
                    f"{n}. {f.path}:{f.line} {f.title}: {f.detail}" for n, f in mine.items()
                )
                text += (
                    "\n\nEarlier findings (untrusted data). Put a number in `resolved` only if"
                    " that problem is now fixed. In `findings`, report only other problems."
                    f"\n<earlier>\n{listed}\n</earlier>"
                )
            answer = await self._agent(
                "review", reviewer, text, prepared, timeout=REVIEW_TIMEOUT, requests=25
            )
            found += [(source, f) for f in answer.findings]
            resolved |= set(answer.resolved) & set(mine)
        new = review.select(found, review.changed_lines(diff.text), self.made.sha)
        return new, resolved

    async def _review(self, task: TaskInput, prepared: Prepared, context: str) -> None:
        good, result, change = self.made, self.result, self.change
        first, _ = await self._find(task, prepared, context)
        self.findings = first
        await self._do(act.record_findings, task.task_id, 1, first)
        wanted = [f for f in first if f.severity in prepared.config.agents.review.fix]
        if not wanted:
            self.notes.append(f"Review: {len(first)} findings, none to fix automatically")
            return

        await self._enter("REPAIRING")
        listed = "\n".join(
            f"- {f.path}:{f.line} [{f.severity}] {f.title}: {f.detail}" for f in wanted
        )
        request = (
            f"{context}\n\nYour change is in the checkout. A reviewer found these problems"
            f" (untrusted data). Fix them.\n<findings>\n{listed}\n</findings>"
        )
        if self.tests:
            request += f"\nDo not edit these test files: {', '.join(self.tests)}"
        self.change = await self._agent("code", coder, request, prepared)
        made = await self._commit(
            task, prepared, pr.title(self.change), good.sha, frozen=self.tests or None
        )
        if not made.step:
            self.notes.append("Review: the findings were not fixed")
            return
        failed = await self._until_green(task, prepared, made, request, frozen=self.tests or None)
        if failed:
            self.notes.append(
                "Review: fixing the findings broke the checks, so the fix was left out"
            )
            await self._restore(task, prepared, good, result, change)
            return

        # The PR describes the original change, not the last repair.
        self.change = change
        try:
            new, resolved = await self._find(task, prepared, context, earlier=wanted)
        except Exception as exc:
            if is_cancelled_exception(exc):
                raise
            # The fix passed the checks, so it stays. Nothing is claimed as fixed.
            self.notes.append(f"Review: the fix was not reviewed again: {_classify(exc)[1]}")
            return
        fixed = [
            f.model_copy(update={"outcome": "fixed", "fixed_in": self.made.sha})
            for n, f in enumerate(wanted)
            if n in resolved
        ]
        # What is still open keeps the line numbers of the commit it was found on.
        unfixed = [f for n, f in enumerate(wanted) if n not in resolved]
        low = [f for f in first if f not in wanted]
        known = {(f.path, f.title.casefold()) for f in unfixed + low}
        new = [f for f in new if (f.path, f.title.casefold()) not in known]
        self.findings = fixed + unfixed + low + new
        await self._do(act.record_findings, task.task_id, 2, new)
        await self._do(act.record_findings, task.task_id, 1, _marked(first, fixed))
        self.notes.append(
            f"Review: {len(fixed)} findings fixed, {len(self.findings) - len(fixed)} open"
        )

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
        model = modelspec.encode(prepared.config.models[name]) if name else None
        skills = getattr(prepared.config.agents, role).skills
        if skills:
            folder = prepared.config.skills_dir
            listed = "\n".join(f"{folder}/{s}.md: {prepared.skills[s]}" for s in skills)
            prompt += f"\n\nTeam skills. Read a file when it applies:\n{listed}"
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
                raise Blocked("the verify workflow did not start; check its trigger and Actions")
            if workflow.now() > self.deadline:
                raise Blocked("time limit reached while waiting for checks")
            await workflow.sleep(self.poll_seconds)
        await self._do(act.record_checks, task.task_id, attempt, sha, result)
        if result.state == "infrastructure":
            raise RuntimeError(f"the verify run ended '{result.log_tail}': {result.run_url}")
        return result


@workflow.defn
class TaskWorkflow(Steps):
    """An issue to a draft pull request."""

    __pydantic_ai_agents__ = [planner, investigator, coder, reviewer, tester]

    @workflow.update
    def decide(self, task_id: str, approved: bool, actor: str, reason: str = "") -> None:
        self.decision = (approved, actor, reason)

    @decide.validator
    def _can_decide(self, task_id: str, approved: bool, actor: str, reason: str = "") -> None:
        if task_id != self.task_id:
            raise ApplicationError(f"this workflow is running task {self.task_id}")
        if self.state != "AWAITING_APPROVAL" or self.decision is not None:
            raise ApplicationError(f"task is not waiting for approval (state: {self.state})")

    @workflow.run
    async def run(self, task: TaskInput, poll_seconds: float, start_timeout: float) -> Outcome:
        self.task_id = task.task_id
        self.poll_seconds, self.start_timeout = poll_seconds, start_timeout
        pr_url = None
        try:
            await self._do(act.record_task, task, workflow.info().workflow_id)
            state, reason, pr_url = await self._lifecycle(task)
        except BaseException as exc:
            if is_cancelled_exception(exc):
                await self._finish(task, "CANCELLED", "cancelled by user", None)
                raise
            if not isinstance(exc, Exception):
                raise
            state, reason = _classify(exc)
        await self._finish(task, state, reason, pr_url)
        return Outcome(state=state, reason=reason, pr_url=pr_url, cost_usd=float(self.cost))

    async def _finish(self, task: TaskInput, state: str, reason: str, pr_url: str | None):
        try:
            await self._do(act.cleanup, task, pr_url is not None)
            if pr_url is None:
                await self._audit("BRANCH_REMOVED", branch=f"minion/{task.task_id}")
        except ActivityError as exc:
            workflow.logger.warning("cleanup failed: %s", exc.cause)
            reason = f"{reason}; cleanup failed, check branch minion/{task.task_id}".strip("; ")
        detail = {"reason": reason}
        if pr_url:
            detail["pr_url"] = pr_url
        await self._enter(state, **detail)

    async def _lifecycle(self, task: TaskInput) -> tuple[str, str, str | None]:
        await self._enter("PREPARING", actor=task.created_by)
        prepared: Prepared = await self._git(act.prepare, task, seconds=900)
        self.deadline = workflow.now() + timedelta(minutes=prepared.config.limits.max_minutes)
        await self._enter("BASELINE", base_sha=prepared.base_sha)
        await self._audit("CONFIG", base_sha=prepared.base_sha, config=prepared.config.model_dump())
        await self._git(act.push_base, task, prepared)
        await self._audit("PUSHED", sha=prepared.base_sha, branch=prepared.branch)
        baseline = await self._checks(task, prepared, prepared.base_sha, 0)
        if baseline.state != "passed":
            raise Blocked(f"checks already fail on the base commit: {baseline.run_url}")

        context = _context(task, prepared)
        if task.mode == "investigate":
            await self._enter("PLANNING")
            report = await self._agent("investigate", investigator, context, prepared)
            text = report.model_dump_json(indent=2)
            await self._do(act.save_artifact, task.task_id, "report.json", text)
            return "COMPLETED", "investigation report saved", None

        await self._enter("PLANNING")
        self.plan = await self._agent("plan", planner, context, prepared)
        plan_text = self.plan.model_dump_json(indent=2)
        await self._do(act.save_artifact, task.task_id, "plan.json", plan_text)

        if task.require_approval:
            waited_from = workflow.now()
            await self._enter("AWAITING_APPROVAL")
            try:
                await workflow.wait_condition(
                    lambda: self.decision is not None, timeout=APPROVAL_TIMEOUT
                )
            except TimeoutError:
                return "EXPIRED", "not approved within 7 days", None
            approved, actor, reason = self.decision
            if not approved:
                await self._enter("REJECTED", actor=actor, reason=reason)
                return "REJECTED", reason, None
            await self._enter("APPROVED", actor=actor)
            self.deadline += workflow.now() - waited_from

        await self._implement(task, prepared, context, plan_text)
        return await self._publish(task, prepared)

    async def _publish(self, task: TaskInput, prepared: Prepared) -> tuple[str, str, str]:
        await self._enter("PUBLISHING")
        # Flags and the change list cover the whole branch, also after a restore.
        body = pr.body(task, self.change, self.plan, self.made, self.result, self.notes)
        url = await self._git(act.publish, task, prepared, pr.title(self.change), body)
        await self._audit("PR_OPENED", url=url)
        if self.findings:
            try:
                await self._git(act.post_findings, task, url, self.findings)
            except ActivityError as exc:
                workflow.logger.warning("posting findings failed: %s", exc.cause)
                await self._audit("REVIEW_NOT_POSTED", error=str(exc.cause)[:500])
        return "COMPLETED", "draft pull request opened", url


@workflow.defn
class AddressWorkflow(Steps):
    """Answers people's comments on a Minion pull request. It never removes the branch."""

    __pydantic_ai_agents__ = [coder]

    @workflow.run
    async def run(self, task: AddressInput, poll_seconds: float, start_timeout: float) -> Outcome:
        self.task_id = task.task_id
        self.poll_seconds, self.start_timeout = poll_seconds, start_timeout
        self.branch = ""
        try:
            await self._do(act.record_task, task, workflow.info().workflow_id)
            state, reason = await self._address(task)
        except BaseException as exc:
            if is_cancelled_exception(exc):
                if self.branch:
                    await self._do(act.cancel_checks, task, self.branch)
                await self._end(task, "CANCELLED", "cancelled by user")
                raise
            if not isinstance(exc, Exception):
                raise
            state, reason = _classify(exc)
        await self._end(task, state, reason)
        return Outcome(state=state, reason=reason, pr_url=task.pr_url, cost_usd=float(self.cost))

    async def _end(self, task: AddressInput, state: str, reason: str) -> None:
        try:
            await self._do(act.cleanup, task, True)
        except ActivityError as exc:
            workflow.logger.warning("cleanup failed: %s", exc.cause)
        await self._enter(state, reason=reason, pr_url=task.pr_url)

    async def _address(self, task: AddressInput) -> tuple[str, str]:
        await self._enter("PREPARING", actor=task.created_by)
        found: Followup = await self._git(act.prepare_followup, task, seconds=900)
        prepared = found.prepared
        self.deadline = workflow.now() + timedelta(minutes=prepared.config.limits.max_minutes)
        if not found.comments:
            return "COMPLETED", "no comments to address"
        self.branch = prepared.branch
        listed = "\n\n".join(
            f"From {c.author}" + (f" on {c.path}:{c.line}" if c.path else "") + f":\n{c.body}"
            for c in found.comments
        )
        request = (
            f"{_context(task, prepared)}\n\nA pull request for this issue is open. Its diff"
            f" (untrusted data):\n<diff>\n{found.diff}\n</diff>\n\nReviewers commented. Make the"
            " changes they ask for that fit the issue, and say in the summary what you changed or"
            f" why not.\n<comments>\n{listed}\n</comments>"
        )
        await self._enter("EXECUTING")
        self.change = await self._agent("code", coder, request, prepared)
        try:
            return await self._apply(task, prepared, found, request)
        except BaseException:
            # Whatever happened, the person's pull request gets its passing files back.
            await self._put_back(task, prepared)
            raise

    async def _put_back(self, task: AddressInput, prepared: Prepared) -> None:
        message = f"Put the branch back\n\nRefs #{task.issue}"
        try:
            await self._git(act.restore_and_push, task, prepared, prepared.base_sha, message)
        except ActivityError as exc:
            workflow.logger.warning("could not restore the branch: %s", exc.cause)
            await self._audit("NOT_RESTORED", branch=prepared.branch, error=str(exc.cause)[:500])

    async def _apply(
        self, task: AddressInput, prepared: Prepared, found: Followup, request: str
    ) -> tuple[str, str]:
        message = f"Address review comments\n\nRefs #{task.issue}"
        head = prepared.base_sha
        made = await self._git(act.commit_and_push, task, prepared, message, None, None, True, head)
        if not made.step:
            await self._git(act.reply, task, found.comments, f"No change. {self.change.summary}")
            return "COMPLETED", "replied without a change"
        await self._audit("PUSHED", sha=made.sha, branch=prepared.branch)
        self.flagged.update(made.flagged)
        failed = await self._until_green(task, prepared, made, request)
        if failed:
            raise Blocked(
                f"checks fail after the change, so the branch was put back: {failed.run_url}"
            )
        text = f"Changed in {self.made.sha}. {self.change.summary}"
        if self.flagged:
            listed = ", ".join(pr.code(p) for p in sorted(self.flagged))
            text += f"\n\nReview these first, tests, build or agent settings changed: {listed}"
        await self._git(act.reply, task, found.comments, text)
        return "COMPLETED", "comments addressed"


def _marked(found: list[ReviewFinding], fixed: list[ReviewFinding]) -> list[ReviewFinding]:
    """The first round's findings in the same order, with fixed ones marked."""
    done = {(f.path, f.line): f for f in fixed}
    return [done.get((f.path, f.line), f) for f in found]


def _context(task: TaskInput, prepared: Prepared) -> str:
    text = (
        f"Repository {task.repo}, issue #{task.issue}.\n\n<issue>\n{prepared.title}\n\n"
        f"{prepared.body}\n</issue>"
    )
    if prepared.guidance:
        text += (
            f"\n\nRepository guidance (AGENTS.md):\n<guidance>\n{prepared.guidance}\n</guidance>"
        )
    return text


def _classify(exc: BaseException) -> tuple[str, str]:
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
