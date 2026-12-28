"""`minion` commands. Talks to Temporal directly and reads DuckDB read-only."""

import asyncio
import getpass
import json
import re
import uuid
from importlib import metadata
from pathlib import Path

import duckdb
import httpx
import typer
from dotenv import load_dotenv
from temporalio.client import WorkflowUpdateFailedError
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

from . import settings
from .store import Store

app = typer.Typer(no_args_is_help=True, help="Turn a GitHub Issue into a verified draft PR.")

ISSUE_URL = re.compile(r"^https?://[^/]+/([\w.-]+)/([\w.-]+)/issues/(\d+)/?$")
TERMINAL = {"COMPLETED", "REJECTED", "EXPIRED", "BLOCKED", "FAILED", "CANCELLED"}


def _version_callback(value: bool) -> bool:
    if value:
        typer.echo(f"minion {metadata.version('open-minion')}")
        raise typer.Exit()
    return value


@app.callback()
def load_env(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """Turn a GitHub Issue into a verified draft PR."""
    # Only the current directory, and before any command imports the agents.
    load_dotenv(Path.cwd() / ".env", override=False)


def _store() -> Store:
    return Store(settings.load().db_path)


def _fail(message: str):
    typer.echo(message, err=True)
    raise typer.Exit(1)


def _task(task_id: str) -> dict:
    rows = _store().query("SELECT * FROM tasks WHERE id = ?", [task_id])
    return rows[0] if rows else _fail(f"unknown task {task_id}")


def parse_issue_url(url: str) -> tuple[str, int]:
    found = ISSUE_URL.match(url)
    if not found or ".." in (found[1], found[2]):
        raise ValueError(f"not a GitHub issue URL: {url}")
    return f"{found[1]}/{found[2]}", int(found[3])


@app.command()
def worker() -> None:
    """Run the worker."""
    from .worker import main

    asyncio.run(main())


@app.command()
def run(
    issue_url: str,
    plan: bool = False,
    investigate: bool = False,
    local: bool = typer.Option(False, help="Run the checks in Docker here, not in CI"),
) -> None:
    """Start a task for an issue and print its ID."""
    from .models import TaskInput
    from .worker import connect
    from .workflow import TaskWorkflow

    config = settings.load()
    try:
        repo, number = parse_issue_url(issue_url)
    except ValueError as exc:
        _fail(str(exc))
    task_id = f"{repo.split('/')[1]}-{number}-{uuid.uuid4().hex[:6]}"
    task = TaskInput(
        task_id=task_id,
        repo=repo,
        issue=number,
        issue_url=issue_url,
        mode="investigate" if investigate else "change",
        require_approval=plan,
        local=local,
        created_by=getpass.getuser(),
    )

    async def start() -> None:
        client = await connect(config)
        await client.start_workflow(
            TaskWorkflow.run,
            args=[task, config.poll_seconds, config.start_timeout_seconds],
            id=f"minion/{repo}/{number}".lower(),
            task_queue=config.task_queue,
            id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
        )

    try:
        asyncio.run(start())
    except WorkflowAlreadyStartedError:
        _fail("a task for this issue is already active")
    typer.echo(task_id)


@app.command()
def address(
    task_id: str,
    local: bool = typer.Option(False, help="Run the checks in Docker here, not in CI"),
) -> None:
    """Act on comments that people with write access left on a task's pull request."""
    from .models import AddressInput
    from .worker import connect
    from .workflow import AddressWorkflow

    config = settings.load()
    found = _task(task_id)
    if not found["pr_url"]:
        _fail("this task has no pull request")
    repo, number = parse_issue_url(found["issue_url"])
    new_id = f"{repo.split('/')[1]}-{number}-{uuid.uuid4().hex[:6]}"
    task = AddressInput(
        task_id=new_id,
        repo=repo,
        issue=number,
        issue_url=found["issue_url"],
        pr_url=found["pr_url"],
        local=local,
        created_by=getpass.getuser(),
    )

    async def start() -> None:
        client = await connect(config)
        await client.start_workflow(
            AddressWorkflow.run,
            args=[task, config.poll_seconds, config.start_timeout_seconds],
            id=f"minion/{repo}/{number}".lower(),
            task_queue=config.task_queue,
            id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
        )

    try:
        asyncio.run(start())
    except WorkflowAlreadyStartedError:
        _fail("a task for this issue is already active")
    typer.echo(new_id)


@app.command("list")
def list_tasks(limit: int = 20) -> None:
    """Recent tasks and their states."""
    sql = "SELECT id, state, issue_url FROM tasks ORDER BY created_at DESC LIMIT ?"
    for row in _store().query(sql, [limit]):
        typer.echo(f"{row['id']:<32} {row['state']:<18} {row['issue_url']}")


def _warn_if_closed(task: dict) -> None:
    """A terminated or timed-out workflow cannot record its own end."""
    from .worker import connect

    async def describe() -> str | None:
        client = await connect(settings.load())
        info = await client.get_workflow_handle(task["workflow_id"]).describe()
        current = await client.get_workflow_handle(task["workflow_id"]).query("status")
        running = info.status is not None and info.status.name == "RUNNING"
        return None if running and current["task_id"] == task["id"] else info.status.name

    try:
        closed = asyncio.run(describe())
    except (RPCError, RuntimeError):
        return  # Temporal is unreachable; show the recorded state only.
    if closed:
        typer.echo(
            f"warning: this task's workflow is no longer running ({closed})."
            f" Check branch minion/{task['id']} and {settings.load().checkouts / task['id']}."
        )


@app.command()
def status(task_id: str) -> None:
    """State, checks, cost and PR link."""
    task = _task(task_id)
    for key in ("id", "state", "reason", "issue_url", "base_sha", "pr_url"):
        if task[key]:
            typer.echo(f"{key}: {task[key]}")
    store = _store()
    cost = store.query("SELECT sum(cost_usd) AS c FROM usage WHERE task_id = ?", [task_id])
    typer.echo(f"cost_usd: {(cost[0]['c'] or 0):.4f}")
    if task["state"] not in TERMINAL:
        _warn_if_closed(task)
    sql = "SELECT attempt, step, status, run_url FROM checks WHERE task_id = ? ORDER BY 1, 2"
    for c in store.query(sql, [task_id]):
        label = "baseline" if c["attempt"] == 0 else f"attempt {c['attempt']}"
        typer.echo(f"  {label}: {c['step']} {c['status']}  {c['run_url'] or ''}")


@app.command()
def logs(task_id: str) -> None:
    """The event timeline."""
    _task(task_id)
    sql = "SELECT ts, type, actor, payload FROM events WHERE task_id = ? ORDER BY seq"
    for e in _store().query(sql, [task_id]):
        detail = json.loads(e["payload"])
        extra = " ".join(f"{k}={v}" for k, v in detail.items() if v)
        typer.echo(f"{e['ts']:%Y-%m-%d %H:%M:%S} {e['type']:<18} {e['actor']} {extra}")


@app.command()
def findings(task_id: str) -> None:
    """Review findings and whether they were fixed."""
    _task(task_id)
    sql = "SELECT * FROM findings WHERE task_id = ? ORDER BY round, seq"
    for f in _store().query(sql, [task_id]):
        typer.echo(
            f"round {f['round']}  {f['severity']:<6} {f['outcome']:<5} {f['path']}:{f['line']}"
            f"  {f['title']} ({f['source']})"
        )


@app.command()
def plan(task_id: str) -> None:
    """Show the plan (or the investigation report)."""
    _task(task_id)
    for name in ("plan.json", "report.json"):
        path = settings.load().artifacts / task_id / name
        if path.exists():
            typer.echo(path.read_text())
            return
    _fail("no plan yet")


def _decide(task_id: str, approved: bool, reason: str) -> None:
    from .worker import connect

    task = _task(task_id)

    async def send() -> None:
        client = await connect(settings.load())
        handle = client.get_workflow_handle(task["workflow_id"])
        await handle.execute_update("decide", args=[task_id, approved, getpass.getuser(), reason])

    try:
        asyncio.run(send())
    except WorkflowUpdateFailedError as exc:
        _fail(str(exc.cause))
    except RPCError as exc:
        _fail(f"could not reach the task: {exc.message}")
    typer.echo("approved" if approved else "rejected")


@app.command()
def approve(task_id: str) -> None:
    """Approve the plan of a waiting task."""
    _decide(task_id, True, "")


@app.command()
def reject(task_id: str, reason: str = typer.Option(..., help="Why")) -> None:
    """Reject the plan of a waiting task."""
    _decide(task_id, False, reason)


@app.command()
def cancel(task_id: str) -> None:
    """Stop a task and cancel its workflow runs."""
    from .worker import connect

    task = _task(task_id)
    if task["state"] in TERMINAL:
        _fail(f"task already ended: {task['state']}")

    async def send() -> None:
        client = await connect(settings.load())
        handle = client.get_workflow_handle(task["workflow_id"])
        current = await handle.query("status")
        if current["task_id"] != task_id:
            raise ValueError(f"the active task for this issue is {current['task_id']}")
        await handle.cancel()

    try:
        asyncio.run(send())
    except (ValueError, RPCError) as exc:
        _fail(str(exc))
    typer.echo("cancel requested")


@app.command()
def stats() -> None:
    """Outcomes, merge rate and cost. Merge state is read from GitHub."""
    from .github import GitHub

    store = _store()
    rows = store.query("SELECT state, count(*) AS n FROM tasks GROUP BY state ORDER BY n DESC")
    for row in rows:
        typer.echo(f"{row['state']:<18} {row['n']}")
    total = store.query("SELECT sum(cost_usd) AS c FROM usage")
    cost = total[0]["c"] if total and total[0]["c"] else 0
    typer.echo(f"total cost_usd: {cost:.4f}")
    prs = store.query("SELECT DISTINCT repo, pr_url FROM tasks WHERE pr_url IS NOT NULL")
    if not prs:
        return
    gh = GitHub(settings.load().github_api)
    try:
        merged = sum(
            bool(gh.pull(p["repo"], int(p["pr_url"].rstrip("/").split("/")[-1]))["merged_at"])
            for p in prs
        )
    except httpx.HTTPError as exc:
        _fail(f"could not read pull requests from GitHub: {exc}")
    typer.echo(f"merged: {merged}/{len(prs)} draft PRs")
    if merged:
        typer.echo(f"cost per merged PR: {cost / merged:.4f} (reverts are not detected)")
    _review_stats(store, gh, prs)


def _review_stats(store: Store, gh, prs: list[dict]) -> None:
    """Findings fixed by auto-fix, and reactions from people with write access."""
    try:
        rows = store.query("SELECT outcome, count(*) AS n FROM findings WHERE round = 1 GROUP BY 1")
    except duckdb.CatalogException:
        return  # written by a worker from before reviews existed
    if not rows:
        return
    counts = {r["outcome"]: r["n"] for r in rows}
    typer.echo(f"findings: {sum(counts.values())}, fixed by auto-fix: {counts.get('fixed', 0)}")
    votes = {"+1": 0, "-1": 0}
    try:
        for p in prs:
            number = int(p["pr_url"].rstrip("/").split("/")[-1])
            for c in gh.pages(p["repo"], f"/pulls/{number}/comments"):
                reactions = c.get("reactions") or {}
                if "<!-- open-minion-finding:" not in c["body"]:
                    continue
                if not (reactions.get("+1") or reactions.get("-1")):
                    continue
                for r in gh.pages(p["repo"], f"/pulls/comments/{c['id']}/reactions"):
                    if r["content"] in votes and gh.can_write(p["repo"], r["user"]["login"]):
                        votes[r["content"]] += 1
    except httpx.HTTPError as exc:
        _fail(f"could not read reactions from GitHub: {exc}")
    typer.echo(f"reactions from writers: {votes['+1']} useful, {votes['-1']} not useful")
