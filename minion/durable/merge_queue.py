"""The batch merge queue: many pull requests, one full CI.

One step for each look at the repository. Minion merges only a pull request that a person with
write access approved, at the commit that CI tested, and that carries the queue label.
Every action here is safe to repeat.
"""

import contextlib
import hashlib
import time
from datetime import datetime, timedelta

import httpx

from ..schema import Batch, BatchResult, MainState, Queued, RepoConfig
from ..scm import pr_text, reviews
from . import ci_result

QUEUE = "minion:queue"
FAILED = "minion:batch-failed"
QUICK_BRANCH = "minion/queue/"
BATCH_BRANCH = "minion/batch/"
# Built here, then published in one push, so that CI runs once and not after every merge.
STAGING = "minion-staging/"
# GitHub works out whether a PR can merge in the background, so right after another merge it
# can refuse one for a moment. Seconds to wait before each further try.
MERGE_RETRIES = (2, 5, 10)
BASE_MOVED = "Base branch was modified"
sleep = time.sleep


class Queue:
    def __init__(self, gh, state: MainState, config: RepoConfig, now: datetime):
        self.gh, self.state, self.queue, self.now = gh, state, state.queue, now
        self.repo = state.repo
        self.merge, pr = config.loops.merge, config.loops.pr
        self.settings = self.merge.queue
        self.quick = (
            self.merge.quick.workflow or pr.workflow,
            self.merge.quick.steps or pr.steps,
        )

    # --- who is in the queue

    def refresh(self) -> None:
        numbers = self.gh.labelled(self.repo, QUEUE)
        items = {q.pr: q for q in self.queue.items if q.pr in numbers}
        for number in numbers:
            if number not in items:
                at = self.gh.labelled_at(self.repo, number, QUEUE)
                since = datetime.fromisoformat(at) if at else self.now
                self.gh.remove_label(self.repo, number, FAILED)
                items[number] = Queued(pr=number, since=since)
        self.queue.items = sorted(items.values(), key=lambda q: (q.since, q.pr))
        for item in self.queue.items:
            self.read(item)

    def read(self, item: Queued) -> None:
        """Brings `item` up to date with its pull request, and says why it cannot go on."""
        pull = self.gh.pull(self.repo, item.pr)
        head = pull["head"]["sha"]
        item.title = pull.get("title", "")
        if head != item.sha:  # a new commit: nothing known about it still holds
            self.gh.delete_branch(self.repo, f"{QUICK_BRANCH}{item.pr}")
            item.sha, item.quick, item.tested, item.started = head, "waiting", "", None
        approvals, wanted = reviews.decisions(self.gh, self.repo, item.pr, head, None)
        source = (pull["head"].get("repo") or {}).get("full_name", "")
        if pull["base"]["ref"] != self.state.branch:
            item.why = f"it does not target {self.state.branch}"
        elif source.lower() != self.repo.lower():
            item.why = "it comes from a fork; merge it by hand"
        elif pull.get("draft"):
            item.why = "it is a draft"
        elif wanted:
            item.why = f"changes requested by {', '.join(wanted)}"
        elif not approvals:
            item.why = "waiting for an approval of its newest commit"
        else:
            item.why = ""

    # --- building a branch to test

    def build(self, branch: str, members: list[Queued]) -> tuple[str, Queued | None, str]:
        """Publishes main with `members` merged in. Or the member that cannot be, and why."""
        staging = STAGING + branch.removeprefix("minion/")
        self.gh.delete_branch(self.repo, staging)
        self.gh.create_branch(self.repo, staging, self.state.head)
        sha = self.state.head
        try:
            for item in members:
                try:
                    message = f"Merge #{item.pr} into {branch}"
                    sha = self.gh.merge_into(self.repo, staging, item.sha, message)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 409:
                        return "", item, f"It conflicts with {self.state.branch}."
                    if not _refusal(exc):
                        raise
                    return "", item, f"GitHub refused to build its test branch: {_message(exc)}"
            self.gh.delete_branch(self.repo, branch)
            self.gh.create_branch(self.repo, branch, sha)
        finally:
            self.gh.delete_branch(self.repo, staging)
        return sha, None, ""

    def result(self, stage: tuple[str, list[str]], branch: str, sha: str) -> ci_result.Result:
        def ours(run: dict) -> bool:
            return run["event"] == "push" and run["head_branch"] == branch

        return ci_result.of(self.gh, self.repo, *stage, sha, ours)

    # --- back to people

    def give_back(self, item: Queued, marker: str, why: str) -> None:
        body = (
            f"**Not merged.** {why}\n\nThe `{QUEUE}` label was removed. Fix the cause, then"
            " add it again."
        )
        # One comment for each time it was queued.
        marker = f"<!-- open-minion-queue:{marker}:{item.since.isoformat()} -->"
        self.gh.comment(self.repo, item.pr, marker, body)
        self.gh.add_label(self.repo, item.pr, FAILED)
        self.gh.remove_label(self.repo, item.pr, QUEUE)
        self.gh.delete_branch(self.repo, f"{QUICK_BRANCH}{item.pr}")
        self.queue.items = [q for q in self.queue.items if q.pr != item.pr]

    # --- quick checks, one pull request at a time

    def check_quickly(self, item: Queued) -> None:
        branch, marker = f"{QUICK_BRANCH}{item.pr}", f"quick:{item.pr}:{item.sha}"
        if item.quick == "waiting":
            sha, unfit, why = self.build(branch, [item])
            if unfit:
                self.give_back(item, marker, why)
                return
            item.quick, item.tested, item.started = "running", sha, self.now
            return
        found = self.result(self.quick, branch, item.tested)
        late = self.now - item.started > timedelta(minutes=self.merge.quick.max_minutes)
        if found.value == []:
            item.quick = "passed"
            self.gh.delete_branch(self.repo, branch)
        elif isinstance(found.value, list):
            steps = ", ".join(pr_text.code(x) for x in found.value)
            self.give_back(item, marker, f"Its quick checks failed: {steps}.\n{found.url}")
        elif late:
            minutes = f"{self.merge.quick.max_minutes:g}"
            self.give_back(item, marker, f"Its quick checks gave no result in {minutes} minutes.")

    def try_quickly(self, item: Queued) -> None:
        """A PR that GitHub will not let Minion test must not hold up the others."""
        try:
            self.check_quickly(item)
        except httpx.HTTPStatusError as exc:
            if not _refusal(exc):
                raise
            why = f"GitHub refused to build its test branch: {_message(exc)}"
            self.give_back(item, f"build:{item.sha}", why)

    # --- the batch, and full CI

    def start_batch(self) -> None:
        ready = [q for q in self.queue.items if q.quick == "passed" and not q.why]
        if not ready:
            return
        waited = self.now - ready[0].since
        enough = len(ready) >= self.settings.batch_size
        if not enough and waited < timedelta(minutes=self.settings.max_wait_minutes):
            return
        members = ready[: self.settings.batch_size]
        while members:
            key = " ".join([self.state.head, *(q.sha for q in members)])
            ident = hashlib.sha256(key.encode()).hexdigest()[:10]
            sha, unfit, why = self.build(BATCH_BRANCH + ident, members)
            if not unfit:
                copies = [q.model_copy() for q in members]
                self.queue.batch = Batch(
                    id=ident, base=self.state.head, sha=sha, members=copies, started=self.now
                )
                return
            # A conflict behind others is with one of them: it waits its turn.
            if unfit is members[0] or not why.startswith("It conflicts"):
                self.give_back(unfit, f"build:{unfit.sha}", why)
            members = [q for q in members if q is not unfit]

    def stale(self, batch: Batch) -> str:
        """Why the batch no longer describes what would be merged."""
        if self.state.head != batch.base:
            return f"{self.state.branch} moved"
        current = {q.pr: q for q in self.queue.items}
        for member in batch.members:
            now = current.get(member.pr)
            if now is None:
                return f"#{member.pr} left the queue"
            if now.sha != member.sha:
                return f"#{member.pr} got a new commit"
            if now.why:
                return f"#{member.pr}: {now.why}"
        return ""

    def finish(self, batch: Batch, outcome: str) -> None:
        self.gh.delete_branch(self.repo, BATCH_BRANCH + batch.id)
        prs = [q.pr for q in batch.members]
        waits = [(self.now - q.since).total_seconds() / 60 for q in batch.members]
        minutes = sum(waits) / len(waits)
        done = BatchResult(id=batch.id, prs=prs, outcome=outcome, minutes=minutes)
        self.queue.finished.append(done)
        self.queue.batch = None

    def fail(self, batch: Batch, why: str) -> None:
        batch.failed = why  # if GitHub fails part way, the next look finishes the job
        listed = ", ".join(f"#{q.pr}" for q in batch.members)
        for member in batch.members:
            self.give_back(member, f"batch:{batch.id}", f"{why}\n\nTested together: {listed}.")
        self.finish(batch, "failed")

    def follow(self, batch: Batch) -> None:
        if batch.failed:
            self.fail(batch, batch.failed)
            return
        if reason := self.stale(batch):
            self.queue.note = f"batch rebuilt: {reason}"
            self.gh.delete_branch(self.repo, BATCH_BRANCH + batch.id)
            self.queue.batch = None
            return
        full = self.merge.full
        found = self.result((full.workflow, full.steps), BATCH_BRANCH + batch.id, batch.sha)
        if found.value == []:
            self.land(batch)
        elif isinstance(found.value, list):
            steps = ", ".join(pr_text.code(x) for x in found.value)
            self.fail(batch, f"Full CI failed for its batch: {steps}.\n{found.url}")
        elif self.now - batch.started > timedelta(minutes=full.max_minutes):
            self.fail(batch, f"Full CI gave no result in {full.max_minutes:g} minutes.")

    def land(self, batch: Batch) -> None:
        """Merges the tested pull requests, in the order they were tested."""
        tree = self.gh.tree(self.repo, batch.sha)
        expected = batch.base  # where main must be for the next merge to be what was tested
        for position, member in enumerate(batch.members):
            try:
                expected, changed = self.merge_one(member, expected)
            except httpx.HTTPError as exc:
                reason = _message(exc)
                changed = f"GitHub did not merge #{member.pr}: {reason}"
                # 409 and a moved base are no fault of the PR, nor is an outage.
                if _status(exc) in (403, 405, 422) and _refusal(exc, BASE_MOVED):
                    why = f"Full CI passed, but GitHub refused to merge it: {reason}"
                    self.give_back(member, f"merge:{batch.id}", why)
            if changed:  # the rest stay queued, and are tested again
                self.queue.note = changed
                batch.members = batch.members[:position]
                if batch.members:
                    self.finish(batch, "merged")
                else:
                    self.gh.delete_branch(self.repo, BATCH_BRANCH + batch.id)
                    self.queue.batch = None
                return
            self.queue.items = [q for q in self.queue.items if q.pr != member.pr]
            # A merged PR is closed, so a label left on it does no harm.
            with contextlib.suppress(httpx.HTTPError):
                self.gh.remove_label(self.repo, member.pr, QUEUE)
        self.state.tested_tree = tree
        self.queue.note = ""
        self.finish(batch, "merged")

    def merge_one(self, member: Queued, expected: str) -> tuple[str, str]:
        """The new head of main, or why `member` is no longer what was tested.

        Everything is read again before each try, as a person may act at any moment.
        """
        for delay in (*MERGE_RETRIES, None):
            if self.gh.branch_sha(self.repo, self.state.branch) != expected:
                return expected, f"batch rebuilt: {self.state.branch} moved"
            now = member.model_copy()
            self.read(now)
            if now.sha != member.sha:
                return expected, f"batch rebuilt: #{member.pr} got a new commit"
            if now.why:
                return expected, f"batch rebuilt: #{member.pr}: {now.why}"
            if member.pr not in self.gh.labelled(self.repo, QUEUE):
                return expected, f"batch rebuilt: #{member.pr} left the queue"
            try:
                return self.gh.merge_pull(self.repo, member.pr, member.sha), ""
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 405 or delay is None:
                    raise
                sleep(delay)


def _status(exc: httpx.HTTPError) -> int:
    return exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else 0


def _refusal(exc: httpx.HTTPError, passing: str = "rate limit") -> bool:
    """Whether GitHub's answer is about this request, and will be the same next time."""
    reason = _message(exc)
    if passing in reason or "rate limit" in reason:
        return False
    return _status(exc) in (403, 405, 422)


def _message(exc: httpx.HTTPError) -> str:
    if not isinstance(exc, httpx.HTTPStatusError):
        return type(exc).__name__
    try:
        return pr_text.quiet(str(exc.response.json()["message"]))[:200]
    except (ValueError, KeyError, TypeError, httpx.ResponseNotRead):
        return f"HTTP {exc.response.status_code}"


def step(gh, state: MainState, config: RepoConfig, now: datetime) -> None:
    """Moves the queue on by one look. Changes `state`."""
    state.queue.finished = []
    if not config.loops.merge.queue:
        state.queue.items, state.queue.batch, state.queue.note = [], None, ""
        return
    queue = Queue(gh, state, config, now)
    try:
        gh.ensure_label(state.repo, QUEUE, "0e8a16")
        queue.refresh()
        if not gh.merge_commits_allowed(state.repo):
            state.queue.note = "paused: the queue needs merge commits allowed on the repository"
            return
        if state.status in ("broken", "checking"):
            state.queue.note = f"paused: {state.branch} is {state.status}"
            return
        if state.queue.note.startswith("paused:"):
            state.queue.note = ""
        for item in list(state.queue.items):
            if item.quick != "passed" and not item.why:
                queue.try_quickly(item)
        if state.queue.batch:
            queue.follow(state.queue.batch)
        else:
            queue.start_batch()
    except httpx.HTTPError as exc:
        # The next look tries again. The watch of main must not stop for this.
        code = _status(exc)
        answer = f"GitHub returned {code}" if code else "GitHub did not answer"
        state.queue.note = f"{answer}: {_message(exc)}"
