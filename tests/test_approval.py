"""The approval loop: what counts as approval, and the green lane label."""

import asyncio
from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from minion.cli import _approval_stats, app
from minion.schema import Approval, ApprovalInput, GreenLane, Observation, TaskInput
from minion.scm import green_lane
from minion.store import Store

from .test_lifecycle import (  # noqa: F401
    CONFIG,
    loop_events,
    make_repo,
    pytestmark,
    scenario,
    store,
)


def approval(task) -> dict:
    rows = store().query("SELECT * FROM approvals WHERE task_id = ?", [task.task_id])
    return rows[0] if rows else {}


async def until(task, **wanted) -> dict:
    while not all(approval(task).get(k) == v for k, v in wanted.items()):
        await asyncio.sleep(0.2)
    return approval(task)


def verdict(fake, state, user="owner", sha=None, type="User") -> None:
    head = sha or fake.git("rev-parse", fake.pulls[0]["head"])
    who = {"login": user, "type": type}
    at = "2027-01-01T10:00:00Z"
    fake.verdicts.append({"user": who, "state": state, "commit_id": head, "submitted_at": at})


def merge(fake, by="owner") -> None:
    fake.pull_state = {
        "state": "closed",
        "merged_at": "2027-01-02T00:00:00Z",
        "merged_by": {"login": by},
    }


def watched(tmp_path, monkeypatch, decide, config=CONFIG):
    fake = make_repo(tmp_path, monkeypatch, config=config)

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        await decide(fake, task)

    scenario(body)
    return fake


async def ended(task) -> tuple:
    while not (found := [e for e in loop_events(task) if e[:2] == ("LOOP_ENDED", "approval")]):
        await asyncio.sleep(0.2)
    return found[0][2]


def test_an_approval_of_the_head_then_a_merge(tmp_path, monkeypatch):
    async def decide(fake, task):
        await until(task, state="waiting")
        # None of these count.
        verdict(fake, "APPROVED", user="stranger")
        verdict(fake, "APPROVED", user="owner", type="Bot")
        verdict(fake, "APPROVED", sha="0" * 40)
        await asyncio.sleep(1)
        assert approval(task)["state"] == "waiting"
        verdict(fake, "APPROVED")
        row = await until(task, state="approved")
        assert row["approved_by"] == "owner" and row["ci"] == "passed"
        merge(fake)
        row = await until(task, state="merged")
        assert row["merged_by"] == "owner" and row["approved_at"]
        assert await ended(task) == "passed"
        [state] = store().query("SELECT state FROM tasks WHERE id = ?", [task.task_id])
        assert state["state"] == "COMPLETED"  # the task itself is unchanged

    watched(tmp_path, monkeypatch, decide)


def test_changes_requested_then_closed(tmp_path, monkeypatch):
    async def decide(fake, task):
        verdict(fake, "APPROVED")
        await until(task, state="approved")
        fake.writers.add("second")
        verdict(fake, "CHANGES_REQUESTED", user="second")
        await until(task, state="changes requested")
        verdict(fake, "COMMENTED", user="second")  # does not withdraw it
        await asyncio.sleep(1)
        assert approval(task)["state"] == "changes requested"
        fake.pull_state, fake.closed_by = {"state": "closed"}, {"login": "owner"}
        row = await until(task, state="rejected")
        assert row["closed_by"] == "owner" and row["changes_requested"]
        assert await ended(task) == "failed"

    watched(tmp_path, monkeypatch, decide)


def test_a_new_commit_makes_an_approval_stale_then_merged_without_one(tmp_path, monkeypatch):
    async def decide(fake, task):
        verdict(fake, "APPROVED")
        first = await until(task, state="approved")
        branch = fake.pulls[0]["head"]
        tree = fake.git("rev-parse", f"{branch}^{{tree}}")
        by = ["-c", "user.name=p", "-c", "user.email=p@p"]
        new = fake.git(*by, "commit-tree", tree, "-p", branch, "-m", "by a person")
        fake.git("update-ref", f"refs/heads/{branch}", new)
        row = await until(task, state="waiting", head_sha=new)
        assert first["head_sha"] != new and not row["approved_by"]
        merge(fake, by="someone")
        row = await until(task, state="merged without approval")
        assert row["merged_by"] == "someone" and await ended(task) == "skipped"

    watched(tmp_path, monkeypatch, decide)


def test_expires(tmp_path, monkeypatch):
    async def decide(fake, task):
        await until(task, state="expired")
        assert await ended(task) == "skipped"

    watched(tmp_path, monkeypatch, decide, config=CONFIG + "  approval: {max_days: 0.00001}\n")


def test_carries_on_when_its_history_starts_again(tmp_path, monkeypatch):
    monkeypatch.setattr(ApprovalInput.model_fields["polls_per_run"], "default", 2)
    ApprovalInput.model_rebuild(force=True)

    async def decide(fake, task):
        await asyncio.sleep(3)  # several runs of the workflow
        verdict(fake, "APPROVED")
        await until(task, state="approved")
        merge(fake)
        await until(task, state="merged")
        assert await ended(task) == "passed"
        assert [e[:2] for e in loop_events(task)].count(("LOOP_STARTED", "approval")) == 1

    try:
        watched(tmp_path, monkeypatch, decide)
    finally:
        monkeypatch.undo()
        ApprovalInput.model_rebuild(force=True)


def test_each_commit_is_labelled_once(tmp_path, monkeypatch):
    config = CONFIG + "  approval: {green_lane: {paths: ['*.py']}}\n"

    async def decide(fake, task):
        row = await until(task, state="waiting")
        assert not row["green_lane"] and "test_calc.py" in row["reasons"]
        await asyncio.sleep(1)
        [note] = fake.notes
        assert "**Needs a person**" in note["body"] and "open-minion-green-lane" in note["body"]

    watched(tmp_path, monkeypatch, decide, config=config)


def files(*names, lines=1):
    return [{"filename": n, "additions": lines, "deletions": 0} for n in names]


def reasons(found, ci="passed", reviewed=True, paths=("docs/**", "*.md"), complete=True):
    rules = GreenLane(paths=list(paths), max_lines=10)
    return green_lane.reasons(rules, found, complete, ci, reviewed, "GUIDE.md")


def test_green_lane_rules():
    assert reasons(files("docs/a/b.txt", "README.md")) == []
    assert reasons(files("README.md"), paths=()) == ["no paths are enrolled"]
    for found, why in (
        (reasons(files("app.py")), "outside the enrolled paths"),
        (reasons(files("AGENTS.md")), "agent settings"),
        (reasons(files("GUIDE.md")), "agent settings"),
        (reasons(files("docs/x", lines=11)), "11 lines changed"),
        (reasons(files("docs/x"), ci="failed"), "CI is failed"),
        (reasons(files("docs/x"), reviewed=False), "review did not cover"),
        (reasons(files("docs/x"), complete=False), "too many files"),
    ):
        assert len(found) == 1 and why in found[0], found
    renamed = [{"filename": "docs/x", "previous_filename": "app.py"}]
    assert "outside" in reasons(renamed)[0]


def test_an_older_database_gains_new_tables(tmp_path):
    import duckdb

    duckdb.connect(str(tmp_path / "old.duckdb")).close()
    assert Store(tmp_path / "old.duckdb").query("SELECT * FROM approvals") == []
    with pytest.raises(duckdb.Error):
        Store(tmp_path / "old.duckdb").query("SELECT * FROM nothing")


def test_status_and_stats_show_the_decision(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MINION_HOME", str(tmp_path))
    records = store()
    records.create_task("t1", "w", "o/r", "u", "change", "me")
    records.update_task("t1", state="COMPLETED")
    task = TaskInput(task_id="t1", repo="o/r", issue=1, issue_url="u")
    seen = Observation(
        state="merged",
        head_sha="abc1234def",
        approvals=[Approval(user="alice", at="2027-01-01T12:00:00Z")],
        merged_by="alice",
        green_lane=True,
    )
    watch = ApprovalInput.model_construct(
        task=task,
        pr_url="https://github.com/o/r/pull/1",
        made_sha="abc1234def",
        seen=seen,
        opened_at=datetime(2027, 1, 1, 10, tzinfo=UTC),
        changes_requested=False,
    )
    records.approval(watch, "merged")

    done = CliRunner().invoke(app, ["status", "t1"])
    assert done.exit_code == 0, done.output
    assert "approval: merged by alice (abc1234)" in done.output and "green lane: yes" in done.output
    _approval_stats(records)
    out = capsys.readouterr().out
    assert "1/1 decided PRs" in out and "median hours to approval: 2.0" in out
    assert "1 decided, 0 rejected" in out
