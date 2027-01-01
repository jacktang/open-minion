"""Is the default branch healthy, and if not, which pull request broke it?

One look, from the state of the last one. Every action is safe to repeat.
"""

import re
from collections.abc import Callable
from datetime import datetime, timedelta

import httpx

from ..ci.github_actions import evaluate
from ..factory import config
from ..schema import Landed, MainState, RepoConfig, Suspect
from ..scm import checkout, pr_text
from ..scm.revert import CannotRevert

CHAIN = 50  # commits looked back over, from the head
FIRST_LOOK = 20  # the same, before any commit is known to pass
BISECT = "minion/bisect/"
_REVERTS = re.compile(r"This reverts commit ([0-9a-f]{40})")


class Look:
    def __init__(self, gh, state: MainState, loop: RepoConfig, now: datetime):
        merge, pr = loop.loops.merge, loop.loops.pr
        self.gh, self.state, self.now = gh, state, now
        self.config = merge
        self.workflow = merge.workflow or pr.workflow
        self.required = merge.steps or pr.steps
        self.patience = timedelta(minutes=merge.max_minutes)
        self.urls: dict[str, str] = {}  # the failing run of each commit
        self.rerunning = False

    def result(self, sha: str) -> list[str] | str:
        """The failed steps of `sha` ([] passed), or "pending" or "none".

        A failure counts after one rerun, so that a flaky test accuses no one.
        """
        repo, branch = self.state.repo, self.state.branch
        runs = [
            r
            for r in self.gh.sha_runs(repo, self.workflow, sha)
            if r["event"] == "merge_group"
            or (r["event"] == "push" and (r["head_branch"] == branch))
            or (r["event"] == "push" and r["head_branch"].startswith(BISECT))
        ]
        if not runs:
            return "none"
        run = max(runs, key=lambda r: r["id"])
        if run["status"] != "completed":
            return "pending"
        conclusion = run["conclusion"]
        # Cancelled, usually by the next push: its running steps say nothing about the change.
        if conclusion in ("cancelled", "startup_failure", "stale", "action_required"):
            return "none"
        checks = evaluate(self.required, self.gh.jobs(repo, run["id"]))
        failed = [c.step for c in checks if c.status == "FAIL"]
        if conclusion == "success":
            # A step that did not run is a wrong name in factory.yaml, not a broken branch.
            return [] if all(c.status == "PASS" for c in checks) else "none"
        if run.get("run_attempt", 1) < 2:
            try:
                self.gh.rerun_failed(repo, run["id"])
                self.rerunning = True
                return "pending"
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in (403, 409, 422):
                    raise
        self.urls[sha] = run["html_url"]
        return failed or ["(the run)"]

    def suspects(self, chain: list[dict]) -> list[Suspect]:
        """The pull requests in `chain`, oldest first."""
        found: list[Suspect] = []
        for c in reversed(chain):
            pulls = [
                p
                for p in self.gh.commit_pulls(self.state.repo, c["sha"])
                if p.get("merged_at") and p["base"]["ref"] == self.state.branch
            ]
            number = pulls[0]["number"] if pulls else None
            if number and found and found[-1].pr == number:
                found[-1].sha, found[-1].shas = c["sha"], [c["sha"], *found[-1].shas]
                continue
            who = (pulls[0].get("user") if pulls else c.get("author")) or {}
            title = pulls[0]["title"] if pulls else c["commit"]["message"].split("\n")[0]
            author = who.get("login", "")
            shas = [c["sha"]]
            found.append(Suspect(pr=number, sha=c["sha"], shas=shas, title=title, author=author))
        return found

    def passed(self, sha: str) -> None:
        s = self.state
        self.stop_bisecting()
        moved = s.verified != sha
        s.verified, s.status = sha, "healthy"
        s.failing, s.floor, s.run_url, s.revert_url = "", "", "", ""
        s.steps, s.results, s.culprit, s.searched, s.broke_at = [], {}, None, False, None
        target = self.config.verified_branch
        if not (moved and target):
            return
        if target == s.branch or target.startswith("minion/"):
            s.note = f"verified_branch cannot be {target}"
            return
        try:
            self.gh.move_branch(s.repo, target, sha)
        except httpx.HTTPStatusError as exc:
            s.note = f"could not move {target}: GitHub returned {exc.response.status_code}"

    def failed(self, sha: str, steps: list[str]) -> None:
        s = self.state
        if s.status == "broken" and set(steps) <= set(s.steps):
            return  # known: later changes are not accused again
        if s.status == "broken" and s.searched:
            # Another step broke later: search from the first breakage onwards.
            s.floor = s.failing
            steps = [x for x in steps if x not in s.steps]
        self.stop_bisecting()
        s.status, s.failing, s.steps = "broken", sha, steps
        s.run_url = self.urls.get(sha, "")
        s.culprit, s.searched, s.results, s.revert_url = None, False, {}, ""
        s.broke_at = self.now

    def stop_bisecting(self) -> None:
        if self.state.bisecting:
            self.gh.delete_branch(self.state.repo, BISECT + self.state.bisecting)
        self.state.bisecting, self.state.bisect_since = "", None

    def search(self, history: dict[str, dict]) -> bool:
        """Narrows down the culprit. True when there is nothing more to find out."""
        s = self.state
        floor = s.floor or s.verified
        chain = first_parents(history, s.failing, floor, CHAIN if floor else FIRST_LOOK)
        bounded = bool(floor) and bool(chain) and floor in parents_of(chain[-1])
        suspects = self.suspects(chain)
        if not suspects:
            s.note = "no commits to suspect"
            return True

        def bad(x: Suspect) -> bool | None:
            known = s.results.get(x.sha)
            if known is None:
                found = self.result(x.sha)
                if isinstance(found, str):
                    return None
                known = s.results[x.sha] = found
                if s.bisecting == x.sha:
                    self.stop_bisecting()
            return bool(set(known) & set(s.steps))

        s.results[suspects[-1].sha] = s.results.get(suspects[-1].sha) or s.steps
        while True:
            # Only results already there: the search below asks for the ones it needs.
            verdicts = [bad(x) for x in suspects]
            high = verdicts.index(True)
            low = max((i for i in range(high) if verdicts[i] is False), default=-1)
            if high == 0 and not bounded:
                s.note = "no earlier commit passed, so no change is accused"
                return True
            if high - low == 1:
                s.culprit = suspects[high]
                return True
            middle = suspects[(low + high) // 2 if low >= 0 or bounded else high // 2].sha
            if s.bisecting != middle:
                self.stop_bisecting()
                try:
                    self.gh.create_branch(s.repo, BISECT + middle, middle)
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    s.note = f"cannot bisect: GitHub returned {code} for a new branch"
                    return True
                s.bisecting, s.bisect_since = middle, self.now
            elif self.now - s.bisect_since > self.patience:
                self.stop_bisecting()
                numbers = ", ".join(f"#{x.pr}" for x in suspects[low + 1 : high + 1] if x.pr)
                s.note = f"bisecting got no result; one of {numbers or 'these commits'}"
                return True
            s.note = f"finding the change: {high - low} suspects"
            return False

    def accuse(self, revert: Callable[[MainState, Suspect], str]) -> None:
        s, culprit = self.state, self.state.culprit
        if not culprit:
            return
        if not culprit.pr:
            s.note = f"pushed without a pull request by {culprit.author or 'someone'}"
            return
        s.note = ""
        if self.config.on_break == "revert":
            try:
                s.revert_url = revert(s, culprit)
            except CannotRevert as exc:
                s.note = f"no revert PR: {exc}"
            except checkout.PushRefused as exc:
                s.note = f"no revert PR: {exc}"
            except httpx.HTTPStatusError as exc:
                s.note = f"no revert PR: GitHub returned {exc.response.status_code}"
        steps = ", ".join(pr_text.code(x) for x in s.steps)
        undo = (
            f"A draft PR reverts it: {s.revert_url}"
            if s.revert_url
            else "To undo it, use the Revert button above."
        )
        marker = f"<!-- open-minion-main:{culprit.sha} -->"
        first = f"**This change broke {s.branch}** ({culprit.sha[:7]}): {steps} failed."
        body = f"{first} It passed before this change.\n{s.run_url}\n{undo}"
        try:
            self.gh.comment(s.repo, culprit.pr, marker, body)
        except httpx.HTTPStatusError as exc:
            s.note = f"could not comment: GitHub returned {exc.response.status_code}"


def parents_of(commit: dict) -> list[str]:
    return [p["sha"] for p in commit["parents"]]


def first_parents(history: dict[str, dict], head: str, stop: str, limit: int) -> list[dict]:
    """The branch's own commits from `head` back to `stop`, which is left out. Newest first."""
    chain = []
    sha = head
    while sha and sha != stop and sha in history and len(chain) < limit:
        chain.append(history[sha])
        parents = parents_of(history[sha])
        sha = parents[0] if parents else ""
    return chain


def look(
    gh, state: MainState, now: datetime, revert: Callable[[MainState, Suspect], str]
) -> MainState:
    s = state.model_copy(deep=True)
    s.landed, s.reverted = [], []
    s.branch = gh.default_branch(s.repo)
    head = gh.branch_sha(s.repo, s.branch)
    text = gh.file(s.repo, config.CONFIG_PATH, head)
    try:
        if text is None:
            raise config.ConfigError(f"{config.CONFIG_PATH} is missing")
        repo_config = config.parse(text)
    except config.ConfigError as exc:
        s.status, s.note = "unknown", str(exc)[:300]
        return s
    if repo_config.loops.pr.provider != "github-actions":
        s.status, s.note = "unknown", "only GitHub Actions is watched"
        return s
    this = Look(gh, s, repo_config, now)
    history = {c["sha"]: c for c in gh.commits(s.repo, head)}

    if head != s.head:
        new = first_parents(history, head, s.head, CHAIN if s.head else 1)
        for x in this.suspects(new):
            s.landed.append(Landed(pr=x.pr, sha=x.sha))
        # All of history, as a revert often sits on the side branch of a merge commit.
        for c in history.values():
            s.reverted += _REVERTS.findall(c["commit"]["message"])
        s.head, s.head_since = head, now

    chain = first_parents(history, head, s.verified, CHAIN if s.verified else FIRST_LOOK)
    newest: list[str] | str = "none"
    for i, commit in enumerate(chain):
        found = this.result(commit["sha"])
        if i == 0:
            newest = found
        if isinstance(found, str):
            continue
        if found:
            this.failed(commit["sha"], found)
        else:
            this.passed(commit["sha"])
        break

    if this.rerunning and s.status != "broken":
        s.status = "checking"
    if s.status == "broken" and not s.searched and this.search(history):
        s.searched = True
        this.accuse(revert)
    if chain and isinstance(newest, str) and now - s.head_since > this.patience:
        s.note = s.note or "the newest commit was not checked"
    elif s.status == "healthy" and s.note == "the newest commit was not checked":
        s.note = ""
    return s
