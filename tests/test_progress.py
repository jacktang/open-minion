"""The timeline in `status`, and what it says about a task that ended."""

import json
import logging
from datetime import datetime, timedelta

from typer.testing import CliRunner

from minion import progress
from minion.cli import app

from .test_lifecycle import make_repo, pytestmark, scenario, store  # noqa: F401

START = datetime(2027, 1, 1, 12)


def events(*rows):
    """(seconds after the start, type, detail)"""
    return [
        {"ts": START + timedelta(seconds=at), "type": kind, "payload": json.dumps(detail or {})}
        for at, kind, detail in rows
    ]


def ended(loop, outcome, rounds=0, detail=""):
    return {"loop": loop, "outcome": outcome, "auto_fix_rounds": rounds, "detail": detail}


RUNNING = [
    (0, "PREPARING", None),
    (10, "BASELINE", None),
    (200, "PLANNING", None),
    (230, "AWAITING_APPROVAL", None),
    (290, "APPROVED", None),
    (290, "EXECUTING", None),
    (350, "LOOP_STARTED", {"loop": "inner"}),
    (351, "CHECKING", {"attempt": "1"}),
    (370, "AUTO_FIXING", None),
    (400, "LOOP_ENDED", ended("inner", "passed", 1)),
    (400, "LOOP_STARTED", {"loop": "pr"}),
    (401, "VERIFYING", {"attempt": "2"}),
]


def test_a_running_task_shows_what_ran_and_what_is_ahead():
    out = progress.lines(events(*RUNNING), "change", START + timedelta(seconds=521))
    assert out[:2] == ["elapsed: 8m 41s", "progress:"]
    rows = [line.split() for line in out[2:]]
    assert ["baseline", "done", "3m", "10s"] in rows
    assert ["plan", "approval", "done", "1m", "00s"] in rows
    assert ["inner", "loop", "passed", "50s", "1", "auto-fix", "round"] in rows
    assert ["pr", "loop", "running", "2m", "01s", "VERIFYING"] in rows
    assert rows[-3:] == [
        ["review", "loop", "pending"],
        ["publish", "pending"],
        ["approval", "loop", "pending"],
    ]


def test_each_loop_lists_its_steps_with_their_checks():
    checks = {0: "unit PASS  base", 1: "inner:unit FAIL  docker", 9: "unit PASS  old"}
    out = progress.lines(events(*RUNNING), "change", START + timedelta(seconds=521), checks)
    rows = [" ".join(line.split()) for line in out]
    at = rows.index("inner loop passed 50s 1 auto-fix round")
    assert rows[at + 1 : at + 3] == ["checks 19s inner:unit FAIL docker", "auto-fix 30s"]
    assert out[at + 1].startswith("    checks") and out[at].startswith("  inner loop")
    assert rows[rows.index("baseline done 3m 10s") + 1] == "CI unit PASS base"
    assert rows[-2:] == ["checks:", "attempt 9: unit PASS old"]  # no step claims it


def test_the_approval_loop_runs_on_after_the_task():
    done = events(
        (0, "PREPARING", None),
        (5, "PUBLISHING", None),
        (7, "LOOP_STARTED", {"loop": "approval"}),
        (8, "APPROVAL", {"status": "waiting"}),
        (9, "COMPLETED", None),
    )
    out = progress.lines(done, "change", START + timedelta(hours=2))
    assert out[0] == "elapsed: 9s"
    assert [line.split() for line in out[2:]] == [
        ["prepare", "done", "5s"],
        ["publish", "done", "2s"],
        ["approval", "loop", "waiting", "1h", "59m"],
        ["waiting", "1h", "59m"],
    ]
    done += events(
        (60, "APPROVAL", {"status": "merged"}),
        (60, "LOOP_ENDED", ended("approval", "passed")),
    )
    out = progress.lines(done, "change", START + timedelta(hours=2))
    assert out[-3].split() == ["approval", "loop", "merged", "53s"]


def test_a_task_that_stops_marks_where():
    stopped = events((0, "PREPARING", None), (8, "BRANCH_REMOVED", None), (8, "BLOCKED", None))
    out = progress.lines(stopped, "change", START + timedelta(days=1))
    assert [line.split() for line in out] == [
        ["elapsed:", "8s"],
        ["progress:"],
        ["prepare", "blocked", "8s"],
    ]
    # Cancelled inside a loop, which never reports its end.
    stopped = events(*RUNNING, (500, "CANCELLED", None))
    out = progress.lines(stopped, "change", START)
    assert ["pr", "loop", "cancelled"] in [line.split()[:3] for line in out]


def test_status_says_a_blocked_task_is_over_and_the_log_has_no_traceback(
    tmp_path, monkeypatch, caplog
):
    make_repo(tmp_path, monkeypatch)
    # No inner loop in the repository: expected, and for a person to fix.
    monkeypatch.setattr("minion.ci.LocalDocker.problem", lambda self: "the image is missing")
    ids = []

    async def body(handle, task):
        ids.append(task.task_id)
        assert (await handle.result()).state == "BLOCKED"

    with caplog.at_level(logging.INFO):
        scenario(body)

    warnings = [r for r in caplog.records if r.getMessage().startswith("blocked (")]
    assert len(warnings) == 1 and "the image is missing" in warnings[0].getMessage()
    assert not [r for r in caplog.records if r.exc_info and r.levelno >= logging.INFO]

    out = CliRunner().invoke(app, ["status", ids[0]]).output
    assert "ended: this task will not resume; fix the cause, then start a new one: " in out
    assert "minion run https://github.com/o/r/issues/1" in out
    assert "prepare        blocked" in out
