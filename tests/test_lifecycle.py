"""The whole workflow on a real Temporal dev server, with a fake GitHub and a scripted model."""

import asyncio
import json
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from pydantic_ai_harness.temporal import PydanticAIPlugin
from temporalio.client import WorkflowFailureError, WorkflowUpdateFailedError
from temporalio.testing import WorkflowEnvironment

from minion import settings
from minion.durable.codec import DATA_CONVERTER
from minion.durable.worker import build_worker
from minion.durable.workflows import TaskWorkflow
from minion.schema import TaskInput
from minion.scm import checkout
from minion.store import Store

from .fake_github import FakeGitHub

TEMPORAL = os.environ.get("TEMPORAL_BIN") or shutil.which("temporal")
pytestmark = pytest.mark.skipif(not TEMPORAL, reason="needs the temporal CLI (or TEMPORAL_BIN)")

WORKFLOW = "name: minion-verify\non: push\n"
INNER = "  inner: {image: img, steps: {format: 'true', lint: 'true', unit: 'true'}}\n"
CONFIG = f"version: 2\nloops:\n{INNER}  pr: {{steps: [format, lint, unit]}}\n"


def make_repo(tmp_path, monkeypatch, title="Add is wrong", config=CONFIG, extra=None) -> FakeGitHub:
    bare = tmp_path / "o" / "r.git"
    seed = tmp_path / "seed"
    seed.mkdir()
    files = {
        "calc.py": "def add(a, b):\n    return a - b\n",
        "test_smoke.py": "def test_smoke():\n    pass\n",
        ".minion/factory.yaml": config,
        ".github/workflows/minion-verify.yml": WORKFLOW,
    } | (extra or {})
    for name, text in files.items():
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(text)
    fake = FakeGitHub(bare, title)
    fake.git("init", "-q", "-b", "main", cwd=seed)
    fake.git("add", "-A", cwd=seed)
    fake.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init", cwd=seed)
    fake.git("clone", "-q", "--bare", str(seed), str(bare), cwd=tmp_path)
    monkeypatch.setenv("MINION_GITHUB_API", fake.url)
    monkeypatch.setenv("MINION_GIT_BASE", str(tmp_path))
    return fake


def scenario(body, **task_fields):
    async def go():
        env = await WorkflowEnvironment.start_local(
            dev_server_existing_path=TEMPORAL,
            data_converter=DATA_CONVERTER,
            plugins=[PydanticAIPlugin()],
        )
        async with env:
            config = replace(settings.load(), task_queue=uuid.uuid4().hex)
            config.checkouts.mkdir(parents=True, exist_ok=True)
            with ThreadPoolExecutor(4) as pool:
                async with build_worker(env.client, config, pool):
                    task = TaskInput(
                        task_id=f"r-1-{uuid.uuid4().hex[:6]}",
                        repo="o/r",
                        issue=1,
                        issue_url="https://github.com/o/r/issues/1",
                        **task_fields,
                    )
                    handle = await env.client.start_workflow(
                        TaskWorkflow.run,
                        args=[task, 0.2, 10.0],
                        id=task.task_id,
                        task_queue=config.task_queue,
                    )
                    await asyncio.wait_for(body(handle, task), 120)

    asyncio.run(go())


def store() -> Store:
    return Store(settings.load().db_path)


def branches(fake):
    return fake.git("branch", "--format=%(refname:short)").split()


async def wait_state(handle, state):
    while (await handle.query("status"))["state"] != state:
        await asyncio.sleep(0.2)


def test_auto_fixes_then_opens_a_draft_pr(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        [made] = fake.pulls
        assert made["draft"] and made["base"] == "main"
        assert made["head"] == f"minion/{task.task_id}"
        assert "| unit | PASS |" in made["body"] and "`test_calc.py`" in made["body"]
        assert "@someone" not in made["title"] and "Fixes #1" not in made["body"]
        assert "a + b" in fake.git("show", f"{made['head']}:calc.py")
        sql = "SELECT attempt, status FROM checks WHERE task_id = ? AND step = 'unit' ORDER BY 1"
        rows = store().query(sql, [task.task_id])
        # The last one checks the commit that fixes what review found.
        assert [r["status"] for r in rows] == ["PASS", "FAIL", "PASS", "PASS"]
        assert not (settings.load().checkouts / task.task_id).exists()
        sql = "SELECT type FROM events WHERE task_id = ?"
        types = [e["type"] for e in store().query(sql, [task.task_id])]
        assert {"CONFIG", "PUSHED", "PR_OPENED"} <= set(types)
        # The approval loop runs apart, and may or may not have started yet.
        assert [e for e in loop_events(task) if e[1] != "approval"] == [
            ("LOOP_STARTED", "inner"),
            ("LOOP_ENDED", "inner", "passed", 0),
            ("LOOP_STARTED", "pr"),
            ("LOOP_ENDED", "pr", "passed", 1),
            ("LOOP_STARTED", "review"),
            ("LOOP_ENDED", "review", "passed", 0),
        ]

    scenario(body)


def loop_events(task):
    sql = "SELECT type, payload FROM events WHERE task_id = ? AND type LIKE 'LOOP_%' ORDER BY seq"
    found = []
    for row in store().query(sql, [task.task_id]):
        d = json.loads(row["payload"])
        ended = (d["outcome"], d["auto_fix_rounds"]) if "outcome" in d else ()
        found.append((row["type"], d["loop"], *ended))
    return found


def test_a_blocked_loop_stops_the_engine(tmp_path, monkeypatch):
    fake = make_repo(
        tmp_path,
        monkeypatch,
        config=CONFIG.replace("[format, lint, unit]}", "[format, lint, unit], auto_fix_rounds: 0}"),
    )

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "BLOCKED"
        assert outcome.reason.startswith("checks still fail after 0 auto-fix rounds")
        assert loop_events(task)[-2:] == [
            ("LOOP_STARTED", "pr"),
            ("LOOP_ENDED", "pr", "blocked", 0),
        ]
        assert not fake.pulls and branches(fake) == ["main"]

    scenario(body)


def test_cancel_during_push_leaves_no_branch(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)
    real_push = checkout.push
    started = threading.Event()

    def slow_push(*args):
        started.set()
        time.sleep(3)
        real_push(*args)

    monkeypatch.setattr(checkout, "push", slow_push)

    async def body(handle, task):
        await asyncio.to_thread(started.wait, 30)
        await handle.cancel()
        with pytest.raises(WorkflowFailureError):
            await handle.result()
        await asyncio.sleep(4)
        assert branches(fake) == ["main"]
        [row] = store().query("SELECT state FROM tasks WHERE id = ?", [task.task_id])
        assert row["state"] == "CANCELLED"

    scenario(body)


def test_approval_refuses_wrong_task_then_rejects(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)

    async def body(handle, task):
        await wait_state(handle, "AWAITING_APPROVAL")
        with pytest.raises(WorkflowUpdateFailedError):
            await handle.execute_update("decide", args=["other", True, "me", ""])
        await handle.execute_update("decide", args=[task.task_id, False, "me", "not now"])
        outcome = await handle.result()
        assert (outcome.state, outcome.reason) == ("REJECTED", "not now")
        assert branches(fake) == ["main"] and not fake.pulls

    scenario(body, require_approval=True)


def test_approval_continues(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)

    async def body(handle, task):
        await wait_state(handle, "AWAITING_APPROVAL")
        assert branches(fake) == ["main", f"minion/{task.task_id}"]
        await handle.execute_update("decide", args=[task.task_id, True, "me", ""])
        assert (await handle.result()).state == "COMPLETED"

    scenario(body, require_approval=True)


def test_cancel_cleans_up(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)

    async def body(handle, task):
        await wait_state(handle, "AWAITING_APPROVAL")
        await handle.cancel()
        with pytest.raises(WorkflowFailureError):
            await handle.result()
        assert branches(fake) == ["main"]
        assert not (settings.load().checkouts / task.task_id).exists()
        [row] = store().query("SELECT state FROM tasks WHERE id = ?", [task.task_id])
        assert row["state"] == "CANCELLED"

    scenario(body, require_approval=True)


def test_forbidden_change_is_blocked_before_push(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, title="forbidden")

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "BLOCKED" and "no changes" in outcome.reason, outcome.reason
        assert len(fake.runs) == 1 and not fake.pulls  # only the baseline ran

    scenario(body)


def test_investigate_opens_no_pr(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)

    async def body(handle, task):
        assert (await handle.result()).state == "COMPLETED"
        assert (settings.load().artifacts / task.task_id / "report.json").exists()
        assert branches(fake) == ["main"] and not fake.pulls

    scenario(body, mode="investigate")
