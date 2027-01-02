"""The batch merge queue: many pull requests, one full CI."""

import json

import httpx
import pytest

from minion import cli
from minion.durable import merge_queue
from minion.factory import config as factory
from minion.store import Store

from .test_main import Repo, watch

CONFIG = """version: 2
loops:
  inner: {image: i, steps: {unit: t}}
  pr: {steps: [unit]}
  merge:
    full: {workflow: minion-full.yml, steps: [sim]}
    queue: {batch_size: 2, max_wait_minutes: 30}
"""
QUICK, FULL = "minion-verify.yml", "minion-full.yml"


def refused(code: int, message: str = "no") -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.test")
    response = httpx.Response(code, json={"message": message}, request=request)
    return httpx.HTTPStatusError("no", request=request, response=response)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(merge_queue, "sleep", lambda seconds: None)


class QueueRepo(Repo):
    """A commit's files are the set of PRs in it, so that merging is a union."""

    def __init__(self):
        super().__init__(CONFIG)
        self.pulls: dict[int, dict] = {}
        self.content: dict[str, frozenset[int]] = {}
        self.runs: dict[tuple[str, str], dict] = {}
        self.fails: dict[str, int] = {}  # workflow to the PR that makes it fail
        self.conflicts: list[set[int]] = []
        self.holds: set[str] = set()  # workflows that do not finish
        self.ci: list[tuple[str, str]] = []  # every run started: workflow, branch
        self.merged: list[int] = []
        self.refuses: set[int] = set()
        self.squash_only = False
        self.made = 0
        self.commit(0)

    def commit(self, pr: int) -> None:
        sha = f"{len(self.history):040d}"
        before = self.content[self.history[-1]["sha"]] if self.history else frozenset()
        parents = [{"sha": self.history[-1]["sha"]}] if self.history else []
        message = {"message": f"change {pr}"}
        self.history.append({"sha": sha, "parents": parents, "commit": message, "pr": pr})
        self.content[sha] = before | {pr}
        self.start(QUICK, sha, "main")

    def open(self, number: int, approved=True, queued=True, **extra) -> None:
        sha = f"head{number}"
        self.content[sha] = frozenset({number})
        self.pulls[number] = {
            "sha": sha,
            "base": "main",
            "source": "o/r",
            "draft": False,
            "labels": {"minion:queue"} if queued else set(),
            "reviews": [],
            "at": f"2027-01-01T00:00:{number % 60:02d}+00:00",
        } | extra
        if approved:
            self.review(number)

    def review(self, number: int, state="APPROVED", user="lead") -> None:
        pull = self.pulls[number]
        verdict = {"user": {"login": user}, "state": state, "commit_id": pull["sha"]}
        pull["reviews"].append(verdict)

    def push(self, number: int) -> None:
        pull = self.pulls[number]
        pull["sha"] += "x"
        self.content[pull["sha"]] = frozenset({number})

    # --- CI

    def start(self, workflow: str, sha: str, branch: str) -> None:
        bad = self.fails.get(workflow) in self.content[sha]
        self.made += 1
        self.ci.append((workflow, branch))
        self.runs[workflow, sha] = {
            "id": self.made,
            "event": "push",
            "head_branch": branch,
            "status": "in_progress" if workflow in self.holds else "completed",
            "conclusion": "failure" if bad else "success",
            "run_attempt": 1,
            "html_url": f"https://example.test/runs/{self.made}",
        }

    def sha_runs(self, repo, workflow, sha):
        return [run] if (run := self.runs.get((workflow, sha))) else []

    def jobs(self, repo, run_id):
        [((workflow, _), run)] = [x for x in self.runs.items() if x[1]["id"] == run_id]
        step = "unit" if workflow == QUICK else "sim"
        return [{"steps": [{"name": step, "conclusion": run["conclusion"]}]}]

    def rerun_failed(self, repo, run_id):
        [run] = [r for r in self.runs.values() if r["id"] == run_id]
        run["run_attempt"] = 2

    # --- branches and merging

    def branch_sha(self, repo, branch):
        return self.history[-1]["sha"] if branch == "main" else self.branches[branch]

    def create_branch(self, repo, branch, sha):
        self.branches[branch] = sha
        if branch.startswith("minion/batch/"):
            self.start(FULL, sha, branch)
        elif branch.startswith("minion/"):
            self.start(QUICK, sha, branch)

    def merge_into(self, repo, branch, sha, message):
        files = self.content[self.branches[branch]] | self.content[sha]
        if any(pair <= files for pair in self.conflicts):
            raise refused(409)
        self.made += 1
        merged = f"merge{self.made}"
        self.content[merged] = files
        self.branches[branch] = merged
        return merged

    def merge_pull(self, repo, number, sha):
        if number in self.refuses or sha != self.pulls[number]["sha"]:
            raise refused(405)
        self.merged.append(number)
        self.commit(number)
        return self.history[-1]["sha"]

    def merge_commits_allowed(self, repo):
        return self.squash_only is False

    def tree(self, repo, sha):
        return json.dumps(sorted(self.content[sha]))

    # --- pull requests

    def pull(self, repo, number):
        p = self.pulls[number]
        head = {"sha": p["sha"], "repo": {"full_name": p["source"]}}
        return {"head": head, "base": {"ref": p["base"]}, "title": f"change {number}"} | {
            "draft": p["draft"]
        }

    def pages(self, repo, path):
        return self.pulls[int(path.split("/")[2])]["reviews"]

    def can_write(self, repo, user):
        return user != "outsider"

    def labelled(self, repo, label):
        found = self.pulls.items()
        return sorted(n for n, p in found if label in p["labels"] and n not in self.merged)

    def labelled_at(self, repo, number, label):
        return self.pulls[number]["at"]

    def ensure_label(self, repo, label, color):
        pass

    def add_label(self, repo, number, label):
        self.pulls[number]["labels"].add(label)

    def remove_label(self, repo, number, label):
        self.pulls[number]["labels"].discard(label)


def start(*numbers) -> QueueRepo:
    repo = QueueRepo()
    for n in numbers:
        repo.open(n)
    return repo


def full_runs(repo):
    return [branch for workflow, branch in repo.ci if workflow == FULL]


def said(repo, number) -> str:
    return "\n".join(body for n, body in repo.comments if n == number)


def returned(repo, number) -> bool:
    return repo.pulls[number]["labels"] == {"minion:batch-failed"}


def test_a_batch_gets_one_full_ci_and_merges_in_order(tmp_path):
    repo = start(2, 3, 4)
    state = watch(repo, looks=2)  # quick checks start, then pass
    assert [q.pr for q in state.queue.batch.members] == [2, 3] and not repo.merged
    state = watch(repo, state)
    assert repo.merged == [2, 3] and len(full_runs(repo)) == 1
    assert [q.pr for q in state.queue.items] == [4]
    [done] = state.queue.finished
    assert (done.prs, done.outcome) == ([2, 3], "merged")
    assert not repo.pulls[2]["labels"] and not repo.comments
    store = Store(tmp_path / "db")
    store.main(state)
    [row] = store.query("SELECT * FROM batches")
    assert (row["prs"], row["size"], row["outcome"]) == ("#2, #3", 2, "merged")
    # The files full CI passed on are on main: no need for another run to say so.
    repo.holds.add(QUICK)
    head = repo.history[-1]["sha"]
    repo.runs[QUICK, head]["status"] = "in_progress"
    state = watch(repo, state)
    assert state.verified == head and state.status == "healthy"


def test_a_smaller_batch_goes_after_the_wait():
    repo = start(2)
    state = watch(repo, looks=3)
    assert not state.queue.batch and not full_runs(repo)
    state = watch(repo, state, looks=2, minutes=31)
    assert repo.merged == [2]


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda r: r.pulls[2]["reviews"].clear(), "waiting for an approval"),
        (lambda r: r.review(2, "CHANGES_REQUESTED", "other"), "changes requested by other"),
        (lambda r: r.pulls[2].update(draft=True), "draft"),
        (lambda r: r.pulls[2].update(source="someone/r"), "fork"),
        (lambda r: r.pulls[2].update(base="release"), "does not target main"),
    ],
)
def test_nothing_merges_without_what_the_queue_asks_for(change, why):
    repo = start(2)
    change(repo)
    state = watch(repo, looks=4, minutes=31)
    assert why in state.queue.items[0].why
    assert not repo.merged and not full_runs(repo)


def test_an_approval_of_someone_without_write_access_does_not_count():
    repo = start()
    repo.open(2, approved=False)
    repo.review(2, user="outsider")
    assert not watch(repo, looks=4, minutes=31).queue.batch and not repo.merged


def test_a_pr_without_the_label_is_left_alone():
    repo = start()
    repo.open(2, queued=False)
    assert not watch(repo, looks=3, minutes=31).queue.items and not repo.merged


def test_failed_quick_checks_return_the_pr_and_the_others_go_on():
    repo = start(2, 3)
    repo.fails[QUICK] = 2
    state = watch(repo, looks=2)  # a failure counts after one rerun
    state = watch(repo, state, looks=3, minutes=31)
    assert returned(repo, 2) and "quick checks failed" in said(repo, 2)
    assert repo.merged == [3]
    repo.fails.clear()
    repo.add_label("o/r", 2, "minion:queue")  # queued again
    state = watch(repo, state, looks=3, minutes=70)
    assert repo.merged == [3, 2] and "minion:batch-failed" not in repo.pulls[2]["labels"]


def test_a_pr_that_conflicts_with_main_is_returned():
    repo = start(2)
    repo.conflicts.append({0, 2})
    watch(repo)
    assert returned(repo, 2) and "conflicts with main" in said(repo, 2)


def test_a_pr_that_conflicts_within_a_batch_waits_its_turn():
    repo = start(2, 3)
    repo.conflicts.append({2, 3})
    state = watch(repo, looks=2)
    assert [q.pr for q in state.queue.batch.members] == [2]
    state = watch(repo, state, looks=3, minutes=31)  # then 3 does not fit on main
    assert repo.merged == [2] and returned(repo, 3)


def test_a_failed_full_ci_returns_the_whole_batch():
    repo = start(2, 3)
    repo.fails[FULL] = 3
    state = watch(repo, looks=3)  # the third look reruns, the next one decides
    assert state.queue.batch and not repo.merged
    state = watch(repo, state)
    assert not repo.merged and returned(repo, 2) and returned(repo, 3)
    assert "Tested together: #2, #3" in said(repo, 2) and "`sim`" in said(repo, 3)
    assert state.queue.finished[0].outcome == "failed" and not state.queue.items
    assert not repo.branches
    state = watch(repo, state)
    assert len(repo.comments) == 2


def test_full_ci_without_a_result_returns_the_batch():
    repo = start(2, 3)
    repo.holds.add(FULL)
    state = watch(repo, looks=3)
    assert state.queue.batch
    watch(repo, state, minutes=61)
    assert returned(repo, 2) and "no result in 60 minutes" in said(repo, 2)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda r: r.push(2), "got a new commit"),
        (lambda r: r.review(2, "DISMISSED"), "waiting for an approval"),
        (lambda r: r.remove_label("o/r", 2, "minion:queue"), "left the queue"),
        (lambda r: r.commit(9), "main moved"),
    ],
)
def test_a_batch_that_is_out_of_date_does_not_merge(change, reason):
    repo = start(2, 3)
    state = watch(repo, looks=2)
    old = state.queue.batch.sha
    change(repo)
    state = watch(repo, state)
    assert not repo.merged and reason in state.queue.note
    assert not state.queue.batch or state.queue.batch.sha != old


def test_main_moving_during_the_look_stops_the_merge():
    repo = start(2, 3)
    state = watch(repo, looks=2)
    jobs = repo.jobs

    def then_someone_merges(name, run_id):
        found = jobs(name, run_id)
        if repo.runs[FULL, state.queue.batch.sha]["id"] == run_id:
            repo.commit(9)
        return found

    repo.jobs = then_someone_merges
    state = watch(repo, state)
    assert not repo.merged and "main moved" in state.queue.note


def test_a_merge_github_refuses_gives_that_pr_back():
    repo = start(2, 3)
    repo.refuses.add(3)
    state = watch(repo, looks=3)
    assert repo.merged == [2] and returned(repo, 3) and "refused" in said(repo, 3)
    assert state.queue.finished[0].prs == [2] and not state.tested_tree


def test_the_queue_pauses_while_main_is_broken():
    repo = start()
    state = watch(repo)
    repo.fails[QUICK] = 9
    repo.commit(9)
    repo.open(2)
    state = watch(repo, state, looks=3, minutes=31)
    assert state.status == "broken" and "paused" in state.queue.note and not repo.merged
    assert [q.quick for q in state.queue.items] == ["waiting"]


def test_a_github_error_does_not_stop_the_watch():
    repo = start(2)

    def down(name, label):
        raise refused(502)

    repo.labelled = down
    state = watch(repo)
    assert state.status == "healthy" and "502" in state.queue.note


@pytest.mark.parametrize(
    ("merge", "error"),
    [
        ("{queue: {}}", "needs `full`"),
        ("{full: {workflow: a.yml, steps: [x]}}", "for the `queue`"),
        ("{full: {workflow: minion-verify.yml, steps: [x]}, queue: {}}", "must differ"),
    ],
)
def test_config_of_the_queue(merge, error):
    text = "version: 2\nloops:\n  inner: {image: i, steps: {unit: t}}\n  pr: {steps: [unit]}\n"
    with pytest.raises(factory.ConfigError, match=error):
        factory.parse(f"{text}  merge: {merge}\n")


@pytest.mark.parametrize("times", [1, 3])
def test_a_merge_github_is_not_ready_for_is_tried_again(times):
    repo = start(2, 3)
    state = watch(repo, looks=2)
    merge, left = repo.merge_pull, [times]

    def not_yet(name, number, sha):
        if number == 3 and left[0]:
            left[0] -= 1
            raise refused(405, "Base branch was modified. Review and try the merge again.")
        return merge(name, number, sha)

    repo.merge_pull = not_yet
    watch(repo, state)
    assert repo.merged == [2, 3] and not repo.comments


@pytest.mark.parametrize(("code", "message"), [(405, "Base branch was modified."), (409, "x")])
def test_a_merge_refused_through_no_fault_of_the_pr_keeps_it_queued(code, message):
    repo = start(2, 3)
    state = watch(repo, looks=2)
    merge = repo.merge_pull

    def never(name, number, sha):
        if number == 3:
            raise refused(code, message)
        return merge(name, number, sha)

    repo.merge_pull = never
    state = watch(repo, state)
    assert repo.merged == [2] and repo.pulls[3]["labels"] == {"minion:queue"}
    assert [q.pr for q in state.queue.items] == [3] and not repo.comments
    assert state.queue.finished[0].prs == [2] and not state.queue.batch


def test_a_pr_github_will_not_let_minion_test_does_not_hold_up_the_others():
    repo = start(2, 3)
    merge_into = repo.merge_into

    def no_workflows(name, branch, sha, message):
        if sha == "head2":
            raise refused(403, "refusing to update a workflow without `workflows` permission")
        return merge_into(name, branch, sha, message)

    repo.merge_into = no_workflows
    watch(repo, looks=3, minutes=31)
    assert returned(repo, 2) and "workflows" in said(repo, 2) and repo.merged == [3]


def test_status_shows_the_queue(tmp_path, monkeypatch, capsys):
    repo = start(2, 3, 4)
    repo.pulls[4]["reviews"].clear()
    store = Store(tmp_path / "db")
    store.main(watch(repo, looks=2))
    monkeypatch.setattr(cli, "_store", lambda: store)
    cli._queue_status("o/r")
    out = capsys.readouterr().out
    assert "#2, #3  full CI on" in out
    assert "#4 change 4  (waiting for an approval of its newest commit)" in out


def after_merging(repo, first, act):
    """Runs `act` just after PR `first` has merged."""
    merge = repo.merge_pull

    def then(name, number, sha):
        made = merge(name, number, sha)
        if number == first:
            act()
        return made

    repo.merge_pull = then


@pytest.mark.parametrize(
    ("act", "why"),
    [
        (lambda r: r.commit(9), "main moved"),
        (lambda r: r.review(3, "CHANGES_REQUESTED", "other"), "changes requested"),
        (lambda r: r.remove_label("o/r", 3, "minion:queue"), "left the queue"),
        (lambda r: r.pulls[3].update(base="release"), "does not target main"),
        (lambda r: r.push(3), "got a new commit"),
    ],
)
def test_what_changes_between_two_merges_stops_the_second(act, why):
    repo = start(2, 3)
    state = watch(repo, looks=2)
    after_merging(repo, 2, lambda: act(repo))
    state = watch(repo, state)
    assert repo.merged == [2] and why in state.queue.note and not repo.comments
    assert state.queue.finished[0].prs == [2] and not state.tested_tree


def test_an_outage_between_two_merges_keeps_the_record_of_the_first():
    repo = start(2, 3)
    state = watch(repo, looks=2)
    merge = repo.merge_pull

    def times_out(name, number, sha):
        if number == 3:
            raise httpx.ReadTimeout("slow")
        return merge(name, number, sha)

    repo.merge_pull = times_out
    state = watch(repo, state)
    assert state.queue.finished[0].prs == [2] and "ReadTimeout" in state.queue.note
    assert repo.pulls[3]["labels"] == {"minion:queue"}


def test_a_failed_batch_is_returned_whole_even_if_github_fails_part_way():
    repo = start(2, 3)
    repo.fails[FULL] = 3
    state = watch(repo, looks=3)
    add, down = repo.add_label, [True]

    def once(name, number, label):
        if number == 3 and down:
            down.pop()
            raise refused(502)
        add(name, number, label)

    repo.add_label = once
    state = watch(repo, state)
    assert returned(repo, 2) and not returned(repo, 3)
    state = watch(repo, state)
    assert returned(repo, 3) and not repo.merged and not state.queue.batch
    assert len(repo.comments) == 2 and state.queue.finished[0].outcome == "failed"


def test_a_pr_github_refuses_at_batch_build_does_not_stall_the_queue():
    repo = start(2, 3)
    merge_into = repo.merge_into

    def no(name, branch, sha, message):
        if sha == "head3" and "batch" in branch:
            raise refused(422, "nope")
        return merge_into(name, branch, sha, message)

    repo.merge_into = no
    watch(repo, looks=3, minutes=31)
    assert returned(repo, 3) and "nope" in said(repo, 3) and repo.merged == [2]


def test_a_repository_without_merge_commits_pauses_the_queue():
    repo = start(2)
    repo.squash_only = True
    state = watch(repo, looks=3, minutes=31)
    assert "merge commits" in state.queue.note and not repo.merged and not returned(repo, 2)


def test_a_rerun_without_a_verdict_does_not_pause_the_queue_for_good():
    repo = start()
    state = watch(repo)
    repo.fails[QUICK] = 9
    repo.commit(9)
    state = watch(repo, state)
    assert state.status == "checking"
    repo.runs[QUICK, repo.history[-1]["sha"]]["conclusion"] = "cancelled"
    state = watch(repo, state)
    assert state.status == "healthy"
