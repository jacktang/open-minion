"""The merge loop: main's health, the change that broke it, and the revert."""

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

from minion import settings
from minion.cli import _main_stats, app
from minion.durable import main_health
from minion.schema import MainState, Suspect
from minion.scm.revert import CannotRevert, open_revert
from minion.store import Store

CONFIG = "version: 2\nloops:\n  inner: {image: i, steps: {unit: t}}\n  pr: {steps: [unit]}\n"


class Repo:
    """A main branch of PR merges, and the CI runs of its commits."""

    def __init__(self, config=CONFIG):
        self.config = config
        self.history: list[dict] = []  # oldest first
        self.runs: dict[str, dict] = {}
        self.breaks_at: str | None = None  # CI fails from this commit on
        self.branches: dict[str, str] = {}
        self.comments: list[tuple[int, str]] = []
        self.reruns: list[int] = []

    def merge(self, pr: int, ci: str | None = "auto", message: str = "") -> str:
        sha = f"{pr:040d}"
        parents = [{"sha": self.history[-1]["sha"]}] if self.history else []
        commit = {"message": message or f"change {pr}"}
        self.history.append({"sha": sha, "parents": parents, "commit": commit, "pr": pr})
        if ci:
            self.run(sha, self.truth(sha) if ci == "auto" else ci)
        return sha

    def truth(self, sha: str) -> str:
        shas = [c["sha"] for c in self.history]
        broken = self.breaks_at in shas and shas.index(sha) >= shas.index(self.breaks_at)
        return "failure" if broken else "success"

    def run(self, sha, conclusion, branch="main"):
        number = len(self.runs) + 1
        status = "in_progress" if conclusion == "running" else "completed"
        self.runs[sha] = {
            "id": number,
            "event": "push",
            "head_branch": branch,
            "status": status,
            "conclusion": conclusion,
            "run_attempt": 1,
            "html_url": f"https://example.test/runs/{number}",
        }

    def default_branch(self, repo):
        return "main"

    def branch_sha(self, repo, branch):
        return self.history[-1]["sha"]

    def file(self, repo, path, ref):
        return self.config

    def commits(self, repo, sha):
        return list(reversed(self.history))

    def commit_pulls(self, repo, sha):
        [c] = [c for c in self.history if c["sha"] == sha]
        if c["pr"] is None:
            return []
        who = {"login": "dev"}
        pull = {"number": c["pr"], "title": f"change {c['pr']}", "user": who}
        return [pull | {"merged_at": "2027-01-01T00:00:00Z", "base": {"ref": "main"}}]

    def sha_runs(self, repo, workflow, sha):
        return [self.runs[sha]] if sha in self.runs else []

    def jobs(self, repo, run_id):
        [run] = [r for r in self.runs.values() if r["id"] == run_id]
        return [{"steps": [{"name": "unit", "conclusion": run["conclusion"]}]}]

    def rerun_failed(self, repo, run_id):
        self.reruns.append(run_id)
        [run] = [r for r in self.runs.values() if r["id"] == run_id]
        run["run_attempt"] = 2  # it finishes at once, with the same result unless changed

    def create_branch(self, repo, branch, sha):
        self.branches[branch] = sha
        if sha not in self.runs:
            self.run(sha, self.truth(sha), branch)

    def delete_branch(self, repo, branch):
        self.branches.pop(branch, None)

    def move_branch(self, repo, branch, sha):
        self.branches[branch] = sha

    def comment(self, repo, number, marker, body):
        if not any(marker in b for _, b in self.comments):
            self.comments.append((number, f"{body}\n{marker}"))


NOW = datetime(2027, 1, 1, tzinfo=UTC)


def watch(repo, state=None, looks=1, minutes=0, reverted=None):
    state = state or MainState(repo="o/r")

    def revert(seen, culprit):
        if reverted is not None:
            reverted.append(culprit)
        return f"https://example.test/revert/{culprit.pr}"

    for _ in range(looks):
        state = main_health.look(repo, state, NOW + timedelta(minutes=minutes), revert)
    return state


def test_healthy_main_moves_verified_and_its_branch():
    repo = Repo(CONFIG + "  merge: {verified_branch: verified}\n")
    first = repo.merge(1)
    state = watch(repo)
    assert (state.status, state.verified) == ("healthy", first)
    assert repo.branches == {"verified": first}
    assert [x.pr for x in state.landed] == [1]
    second = repo.merge(2, ci="running")
    state = watch(repo, state)
    assert (state.status, state.verified) == ("healthy", first)
    assert [x.pr for x in state.landed] == [2]
    repo.run(second, "success")
    state = watch(repo, state)
    assert state.verified == second == repo.branches["verified"] and not state.landed


def test_the_change_that_broke_main_is_accused_once_and_reverted():
    repo = Repo()
    repo.merge(1)
    state = watch(repo)
    bad = repo.merge(2, ci=None)
    repo.breaks_at = bad
    repo.run(bad, "failure")
    state = watch(repo, state)
    assert state.status == "checking" and repo.reruns and not repo.comments
    reverted = []
    state = watch(repo, state, reverted=reverted)
    assert state.status == "broken" and state.culprit.pr == 2 and state.steps == ["unit"]
    assert state.revert_url == "https://example.test/revert/2" and state.run_url
    [(number, body)] = repo.comments
    assert number == 2 and "broke main" in body and state.revert_url in body
    repo.merge(3)  # still failing: not accused again
    state = watch(repo, state, looks=3, reverted=reverted)
    assert state.culprit.pr == 2 and len(repo.comments) == 1 and len(reverted) == 1
    repo.breaks_at = None
    fixed = repo.merge(4, message=f"Revert\n\nThis reverts commit {bad}.")
    state = watch(repo, state)
    assert (state.status, state.verified, state.culprit) == ("healthy", fixed, None)
    assert state.reverted == [bad]


def test_a_flaky_failure_accuses_no_one():
    repo = Repo()
    repo.merge(1)
    state = watch(repo)
    flaky = repo.merge(2, ci="failure")
    state = watch(repo, state)
    repo.runs[flaky]["conclusion"] = "success"  # the rerun passes
    state = watch(repo, state)
    assert (state.status, state.verified) == ("healthy", flaky) and not repo.comments


@pytest.mark.parametrize("culprit", [2, 5, 9])
def test_bisects_when_commits_were_not_checked(culprit):
    repo = Repo()
    repo.merge(1)
    state = watch(repo)
    for pr in range(2, 10):
        repo.merge(pr, ci=None)  # cancelled by the next push, or batched
    repo.breaks_at = f"{culprit:040d}"
    repo.run(f"{9:040d}", "failure")
    looks = 0
    while not state.searched and looks < 30:
        state = watch(repo, state)
        looks += 1
    assert state.culprit.pr == culprit, state.note
    assert not repo.branches  # the bisect branches are gone
    assert len([n for n, _ in repo.comments]) == 1


def test_no_accusation_without_an_earlier_pass():
    repo = Repo()
    repo.breaks_at = repo.merge(1, ci=None)
    repo.run(repo.breaks_at, "failure")
    state = watch(repo, looks=4)
    assert state.status == "broken" and state.searched and not state.culprit
    assert "no earlier commit passed" in state.note and not repo.comments


def test_a_push_without_a_pull_request_is_named_and_not_reverted():
    repo = Repo()
    repo.merge(1)
    state = watch(repo)
    bad = repo.merge(2, ci=None)
    repo.history[-1] |= {"pr": None, "author": {"login": "admin"}}
    repo.breaks_at = bad
    repo.run(bad, "failure")
    reverted = []
    state = watch(repo, state, looks=2, reverted=reverted)
    assert state.note == "pushed without a pull request by admin" and not reverted


def test_a_commit_that_gets_no_result_is_reported():
    repo = Repo()
    repo.merge(1)
    state = watch(repo)
    repo.merge(2, ci="cancelled")
    state = watch(repo, state)
    assert (state.status, state.note) == ("healthy", "")
    state = watch(repo, state, minutes=61)
    assert state.note == "the newest commit was not checked"


def test_records_breaks_and_merges(tmp_path):
    repo = Repo()
    store = Store(tmp_path / "db")
    repo.merge(1)
    state = watch(repo)
    store.main(state)
    bad = repo.merge(2, ci=None)
    repo.breaks_at = bad
    repo.run(bad, "failure")
    for _ in range(3):
        state = watch(repo, state)
        store.main(state)
    [found] = store.query("SELECT * FROM breaks")
    assert found["pr"] == 2 and found["healed_at"] is None
    repo.breaks_at = None
    repo.merge(3, message=f"This reverts commit {bad}.")
    store.main(watch(repo, state))
    assert store.query("SELECT healed_at FROM breaks")[0]["healed_at"]
    assert [x["reverted"] for x in store.query("SELECT * FROM landed ORDER BY pr")] == [
        False,
        True,
        False,
    ]


def git(cwd, *args):
    base = ["git", "-c", "user.name=p", "-c", "user.email=p@p", *args]
    return subprocess.run(base, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Pulls:
    def __init__(self):
        self.made = []

    def find_pr(self, repo, branch):
        return None

    def open_draft_pr(self, repo, branch, base, title, body):
        self.made.append((branch, base, title, body))
        return "https://example.test/pull/9"


def broken_repo(tmp_path, path="app.py", later=None):
    """A bare remote whose main has a merge commit for PR 2."""
    work, bare = tmp_path / "work", tmp_path / "bare.git"
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    (work / "a.txt").write_text("a\n")
    git(work, "add", ".")
    git(work, "commit", "-qm", "base")
    git(work, "checkout", "-qb", "feature")
    (work / path).parent.mkdir(exist_ok=True)
    (work / path).write_text("bad\n")
    git(work, "add", ".")
    git(work, "commit", "-qm", "feature")
    git(work, "checkout", "-q", "main")
    git(work, "merge", "-q", "--no-ff", "-m", "Merge pull request #2", "feature")
    sha = git(work, "rev-parse", "HEAD")
    if later:
        (work / path).write_text(later)
        git(work, "commit", "-qam", "later")
    git(tmp_path, "clone", "-q", "--bare", str(work), str(bare))
    state = MainState(repo="o/r", branch="main", steps=["unit"])
    state.head = git(work, "rev-parse", "HEAD")
    culprit = Suspect(pr=2, sha=sha, shas=[sha], title="change 2")
    return bare, state, culprit


def test_opens_a_draft_revert(tmp_path):
    bare, state, culprit = broken_repo(tmp_path)
    gh = Pulls()
    url = open_revert(gh, str(bare), None, state, culprit)
    [(branch, base, title, body)] = gh.made
    assert url.endswith("/9") and base == "main" and title == "Revert #2: change 2"
    assert "app.py" not in git(bare, "ls-tree", "--name-only", branch)
    assert f"This reverts commit {culprit.sha}" in git(bare, "log", "-1", "--format=%B", branch)
    assert git(bare, "rev-parse", "main") == state.head  # main is untouched


@pytest.mark.parametrize(
    "path, later, why",
    [("app.py", "changed again\n", "cleanly"), (".github/x.yml", None, ".github/")],
)
def test_no_revert_when_it_cannot_be_done_safely(tmp_path, path, later, why):
    bare, state, culprit = broken_repo(tmp_path, path, later)
    with pytest.raises(CannotRevert, match=why):
        open_revert(Pulls(), str(bare), None, state, culprit)
    assert git(bare, "branch", "--format=%(refname:short)").split() == ["feature", "main"]


def test_a_merge_seen_by_approval_starts_the_watch(tmp_path, monkeypatch):
    from .test_approval import merge, until
    from .test_lifecycle import make_repo, scenario

    fake = make_repo(tmp_path, monkeypatch)

    async def body(handle, task):
        assert (await handle.result()).state == "COMPLETED"
        await until(task, state="waiting")
        merge(fake)
        await until(task, state="merged without approval")
        records = Store(settings.load().db_path)
        # The fake serves the branch but no files, so the watch records that it cannot tell.
        while not (rows := records.query("SELECT * FROM main_health WHERE repo = 'o/r'")):
            await asyncio.sleep(0.2)
        assert rows[0]["status"] == "unknown" and "factory.yaml is missing" in rows[0]["note"]

    scenario(body)


def test_status_and_stats_show_main(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MINION_HOME", str(tmp_path))
    records = Store(settings.load().db_path)
    repo = Repo()
    repo.merge(1)
    state = watch(repo)
    records.main(state)
    bad = repo.merge(2, ci=None)
    repo.breaks_at = bad
    repo.run(bad, "failure")
    for _ in range(2):
        state = watch(repo, state)
        records.main(state)
    done = CliRunner().invoke(app, ["status", "o/r"])
    assert done.exit_code == 0, done.output
    assert "o/r main: broken" in done.output and "culprit: #2" in done.output
    assert "revert: https://example.test/revert/2" in done.output
    _main_stats(records)
    assert "1 breaks in 2 merges (50.0 per 100)" in capsys.readouterr().out
    assert CliRunner().invoke(app, ["status", "o/none"]).exit_code != 0
