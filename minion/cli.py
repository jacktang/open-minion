"""`minion` commands. Talks to Temporal directly and reads DuckDB read-only."""

import asyncio
import getpass
import json
import re
import statistics
import uuid
from pathlib import Path

import httpx
import typer
from dotenv import load_dotenv
from temporalio.client import WorkflowUpdateFailedError
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

from . import progress, settings
from .store import Store

app = typer.Typer(no_args_is_help=True, help="Turn a GitHub Issue into a verified draft PR.")

ISSUE_URL = re.compile(r"^https?://[^/]+/([\w.-]+)/([\w.-]+)/issues/(\d+)/?$")
TERMINAL = {"COMPLETED", "REJECTED", "EXPIRED", "BLOCKED", "FAILED", "CANCELLED"}


@app.callback()
def load_env() -> None:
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
    from .durable.worker import main

    asyncio.run(main())


@app.command()
def run(
    issue_url: str,
    plan: bool = False,
    investigate: bool = False,
    local: bool = typer.Option(False, help="Run the checks in Docker here, not in CI"),
) -> None:
    """Start a task for an issue and print its ID."""
    from .durable.worker import connect
    from .durable.workflows import TaskWorkflow
    from .schema import TaskInput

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
    from .durable.worker import connect
    from .durable.workflows import AddressWorkflow
    from .schema import AddressInput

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
    from .durable.worker import connect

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
    """A task's state, checks, cost and PR link. Or, for owner/repo, the health of main."""
    if "/" in task_id:
        _main_status(task_id)
        return
    task = _task(task_id)
    for key in ("id", "state", "reason", "issue_url", "base_sha", "pr_url"):
        if task[key]:
            typer.echo(f"{key}: {task[key]}")
        if key == "reason" and (advice := _next_step(task)):
            typer.echo(advice)
    store = _store()
    cost = store.query("SELECT sum(cost_usd) AS c FROM ledger WHERE task_id = ?", [task_id])
    typer.echo(f"cost_usd: {(cost[0]['c'] or 0):.4f}")
    for a in store.query("SELECT * FROM approvals WHERE task_id = ?", [task_id]):
        by = a["approved_by"] if a["state"] in ("approved", "merged") else ""
        by = f" by {by}" if by else ""
        typer.echo(f"approval: {a['state']}{by} ({a['head_sha'][:7]})")
        if a["green_lane"]:
            typer.echo("green lane: yes")
        elif a["reasons"]:
            typer.echo(f"green lane: no, {a['reasons']}")
    if task["state"] not in TERMINAL:
        _warn_if_closed(task)
    _progress(store, task)


def _next_step(task: dict) -> str:
    """What to do about a task that ended without its result. It never resumes."""
    state = task["state"]
    if state not in TERMINAL or state == "COMPLETED":
        return ""
    if task["mode"] == "address":
        command = f"minion address {task['id']}"
    else:
        flag = " --investigate" if task["mode"] == "investigate" else ""
        command = f"minion run {task['issue_url']}{flag}"
    fix = "fix the cause, then " if state in ("BLOCKED", "FAILED") else ""
    return f"ended: this task will not resume; {fix}start a new one: {command}"


def _progress(store: Store, task: dict) -> None:
    sql = "SELECT ts, type, payload FROM events WHERE task_id = ? ORDER BY seq"
    events = store.query(sql, [task["id"]])
    # The database's clock, which stamped the events.
    now = store.query("SELECT now()::TIMESTAMP AS now")[0]["now"]
    sql = "SELECT attempt, step, status, run_url FROM checks WHERE task_id = ? ORDER BY 1, 2"
    runs: dict[int, dict[str, list[str]]] = {}
    for c in store.query(sql, [task["id"]]):
        urls = runs.setdefault(c["attempt"], {})
        urls.setdefault(c["run_url"] or "", []).append(f"{c['step']} {c['status']}")
    checks = {
        attempt: "; ".join(f"{', '.join(steps)}  {url}".rstrip() for url, steps in urls.items())
        for attempt, urls in runs.items()
    }
    for line in progress.lines(events, task["mode"], now, checks):
        typer.echo(line)


def _main_status(repo: str) -> None:
    rows = _store().query("SELECT * FROM main_health WHERE repo = ?", [repo])
    if not rows:
        _fail(f"{repo} has not been watched; start with `minion watch {repo}`")
    m = rows[0]
    typer.echo(f"{repo} {m['branch']}: {m['status']}")
    typer.echo(f"verified: {m['verified'][:7] or 'none'}  head: {m['head'][:7]}")
    if m["status"] == "broken":
        typer.echo(f"failing: {m['steps']}  {m['run_url']}")
        if m["culprit_sha"]:
            number = f"#{m['culprit_pr']} " if m["culprit_pr"] else ""
            typer.echo(f"culprit: {number}{m['culprit_sha'][:7]} {m['culprit_title']}")
        if m["revert_url"]:
            typer.echo(f"revert: {m['revert_url']}")
    if m["note"]:
        typer.echo(f"note: {m['note']}")
    _queue_status(repo)
    typer.echo(f"as of {m['updated_at']:%Y-%m-%d %H:%M} UTC")


def _queue_status(repo: str) -> None:
    rows = _store().query("SELECT data FROM merge_queue WHERE repo = ?", [repo])
    if not rows:
        return
    queue = json.loads(rows[0]["data"])
    batch = queue["batch"]
    batched = {q["pr"] for q in batch["members"]} if batch else set()
    if batch:
        listed = ", ".join(f"#{q['pr']}" for q in batch["members"])
        typer.echo(f"batch {batch['id']}: {listed}  full CI on {batch['sha'][:7]}")
    if waiting := [q for q in queue["items"] if q["pr"] not in batched]:
        typer.echo("queue:")
    for q in waiting:
        state = (
            q["why"]
            or {
                "waiting": "quick checks next",
                "running": "running quick checks",
                "passed": "ready for a batch",
            }[q["quick"]]
        )
        typer.echo(f"  #{q['pr']} {q['title']}  ({state})")
    if queue["note"]:
        typer.echo(f"queue note: {queue['note']}")


@app.command()
def watch(repo: str, stop: bool = typer.Option(False, help="End the watch")) -> None:
    """Start the merge loop on a repository (owner/name)."""
    from temporalio.service import RPCError

    from .durable.worker import connect
    from .durable.workflows import MainWorkflow
    from .schema import MainInput, MainState

    if repo.count("/") != 1:
        _fail("give the repository as owner/name")
    config = settings.load()
    workflow_id = f"minion-main/{repo}".lower()

    async def go() -> None:
        client = await connect(config)
        if stop:
            await client.get_workflow_handle(workflow_id).cancel()
            return
        await client.start_workflow(
            MainWorkflow.run,
            MainInput(state=MainState(repo=repo)),
            id=workflow_id,
            task_queue=config.task_queue,
            id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
        )

    try:
        asyncio.run(go())
    except WorkflowAlreadyStartedError:
        _fail(f"{repo} is already watched")
    except RPCError as exc:
        _fail(f"{repo} is not watched: {exc}")
    typer.echo(f"{'stopped watching' if stop else 'watching'} {repo}")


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
    from .durable.worker import connect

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
    from .durable.worker import connect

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
def bill(
    repo: str = typer.Option("", help="owner/name"),
    issue: int = typer.Option(0, help="Issue number"),
    pr: int = typer.Option(0, help="Pull request number"),
    month: str = typer.Option("", help="YYYY-MM, in UTC"),
) -> None:
    """Model cost from the ledger, by issue, task, loop and agent."""
    wanted = [
        ("l.repo = ?", repo),
        ("l.issue = ?", issue),
        ("ends_with(t.pr_url, ?)", f"/pull/{pr}" if pr else ""),
        ("strftime(l.ts, '%Y-%m') = ?", month),
    ]
    used = [(sql, value) for sql, value in wanted if value]
    where = f"WHERE {' AND '.join(sql for sql, _ in used)}" if used else ""
    rows = _store().query(
        "SELECT l.repo, l.issue, l.task_id, l.loop, l.role, l.model,"
        " sum(l.input_tokens) AS input, sum(l.output_tokens) AS output,"
        " sum(l.cost_usd) AS cost, count(*) - count(l.cost_usd) AS unpriced"
        f" FROM ledger l LEFT JOIN tasks t ON t.id = l.task_id {where}"
        " GROUP BY ALL ORDER BY min(l.ts)",
        [value for _, value in used],
    )
    if not rows:
        typer.echo("nothing on the ledger for that")
        return
    line = "{:<28} {:<28} {:<7} {:<12} {:<24} {:>9} {:>8} {:>9}"
    names = ["issue", "task", "loop", "agent", "model", "input", "output", "cost_usd"]
    typer.echo(line.format(*names))
    for r in rows:
        cost = "?" if r["unpriced"] else f"{r['cost']:.4f}"
        issue_name = f"{r['repo']}#{r['issue']}"
        fields = [issue_name, r["task_id"], r["loop"] or "-", r["role"], r["model"]]
        typer.echo(line.format(*fields, r["input"], r["output"], cost))
    typer.echo(f"total cost_usd: {sum(r['cost'] or 0 for r in rows):.4f}")
    if unpriced := sum(r["unpriced"] for r in rows):
        typer.echo(f"{unpriced} runs had no price and are not in the total")


@app.command()
def stats() -> None:
    """Outcomes, merge rate and cost. Merge state is read from GitHub."""
    from .scm.github import GitHub

    store = _store()
    rows = store.query("SELECT state, count(*) AS n FROM tasks GROUP BY state ORDER BY n DESC")
    for row in rows:
        typer.echo(f"{row['state']:<18} {row['n']}")
    total = store.query("SELECT sum(cost_usd) AS c FROM ledger")
    cost = total[0]["c"] if total and total[0]["c"] else 0
    typer.echo(f"total cost_usd: {cost:.4f}")
    _approval_stats(store)
    _main_stats(store)
    _queue_stats(store)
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


def _queue_stats(store: Store) -> None:
    """What the merge queue saved: pull requests for each run of full CI."""
    rows = store.query("SELECT * FROM batches")
    if not rows:
        return
    failed = sum(r["outcome"] == "failed" for r in rows)
    prs = sum(r["size"] for r in rows)
    waited = sum(r["minutes"] * r["size"] for r in rows) / prs
    typer.echo(
        f"queue: {len(rows)} batches ({failed} failed), {prs / len(rows):.1f} PRs per batch,"
        f" {waited:.0f} minutes queued on average"
    )


def _main_stats(store: Store) -> None:
    """Breaks and reverts on the branches watched, also among green lane changes."""
    landed = store.query("SELECT * FROM landed")
    if not landed:
        return
    breaks = store.query("SELECT * FROM breaks")
    reverted = sum(bool(x["reverted"]) for x in landed)
    typer.echo(
        f"main: {len(breaks)} breaks in {len(landed)} merges"
        f" ({100 * len(breaks) / len(landed):.1f} per 100), {reverted} reverted"
    )
    if hours := [
        (b["healed_at"] - b["found_at"]).total_seconds() / 3600 for b in breaks if b["healed_at"]
    ]:
        typer.echo(f"hours main was broken: {sum(hours):.1f}")
    green = {
        (a["repo"], int(a["pr_url"].rstrip("/").split("/")[-1]))
        for a in store.query("SELECT repo, pr_url FROM approvals WHERE green_lane")
    }
    if green:
        broke = sum((b["repo"], b["pr"]) in green for b in breaks)
        back = sum((x["repo"], x["pr"]) in green and bool(x["reverted"]) for x in landed)
        typer.echo(f"green lane: {broke} broke main, {back} reverted")


def _approval_stats(store: Store) -> None:
    """Decisions, how long they took, and whether the green lane label agreed with them."""
    rows = store.query("SELECT * FROM approvals")
    if not rows:
        return
    ended = [r for r in rows if r["state"] in ("merged", "merged without approval", "rejected")]
    approved = sum(r["state"] == "merged" for r in ended)
    typer.echo(f"approval: {approved}/{len(ended)} decided PRs merged with an approval")
    waits = sorted(
        (r["approved_at"] - r["opened_at"]).total_seconds() / 3600 for r in rows if r["approved_at"]
    )
    if waits:
        typer.echo(f"median hours to approval: {statistics.median(waits):.1f}")
    green = [r for r in ended if r["green_lane"]]
    rejected = sum(r["state"] == "rejected" for r in green)
    changed = sum(bool(r["changes_requested"]) for r in green)
    typer.echo(
        f"green lane: {len(green)} decided, {rejected} rejected, {changed} had changes requested"
    )


def _review_stats(store: Store, gh, prs: list[dict]) -> None:
    """Findings fixed by auto-fix, and reactions from people with write access."""
    rows = store.query("SELECT outcome, count(*) AS n FROM findings WHERE round = 1 GROUP BY 1")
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
