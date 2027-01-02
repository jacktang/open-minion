"""Task records in DuckDB. Each call opens the file briefly, because a lock is exclusive."""

import json
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import duckdb

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id VARCHAR PRIMARY KEY, workflow_id VARCHAR, repo VARCHAR, issue_url VARCHAR,
    base_sha VARCHAR, mode VARCHAR, state VARCHAR, reason VARCHAR, pr_url VARCHAR,
    created_by VARCHAR, created_at TIMESTAMP DEFAULT now(), updated_at TIMESTAMP DEFAULT now());
CREATE TABLE IF NOT EXISTS events (
    task_id VARCHAR, seq INTEGER, type VARCHAR, actor VARCHAR, payload VARCHAR,
    ts TIMESTAMP DEFAULT now(), PRIMARY KEY (task_id, seq));
CREATE TABLE IF NOT EXISTS checks (
    task_id VARCHAR, attempt INTEGER, step VARCHAR, status VARCHAR, commit_sha VARCHAR,
    run_url VARCHAR, log_path VARCHAR, PRIMARY KEY (task_id, attempt, step));
CREATE TABLE IF NOT EXISTS ledger (
    task_id VARCHAR, run VARCHAR, repo VARCHAR, issue BIGINT, loop VARCHAR, role VARCHAR,
    model VARCHAR, input_tokens BIGINT, output_tokens BIGINT, cost_usd DOUBLE, ts TIMESTAMP,
    PRIMARY KEY (task_id, run));
CREATE TABLE IF NOT EXISTS findings (
    task_id VARCHAR, round INTEGER, seq INTEGER, source VARCHAR, severity VARCHAR,
    path VARCHAR, line INTEGER, title VARCHAR, outcome VARCHAR, PRIMARY KEY (task_id, round, seq));
CREATE TABLE IF NOT EXISTS approvals (
    task_id VARCHAR PRIMARY KEY, repo VARCHAR, pr_url VARCHAR, state VARCHAR, head_sha VARCHAR,
    approved_by VARCHAR, merged_by VARCHAR, closed_by VARCHAR, ci VARCHAR, green_lane BOOLEAN,
    reasons VARCHAR, changes_requested BOOLEAN, opened_at TIMESTAMP, approved_at TIMESTAMP,
    updated_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS main_health (
    repo VARCHAR PRIMARY KEY, branch VARCHAR, status VARCHAR, note VARCHAR, head VARCHAR,
    verified VARCHAR, steps VARCHAR, run_url VARCHAR, culprit_pr BIGINT, culprit_sha VARCHAR,
    culprit_title VARCHAR, revert_url VARCHAR, updated_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS landed (
    repo VARCHAR, sha VARCHAR, pr BIGINT, reverted BOOLEAN, ts TIMESTAMP,
    PRIMARY KEY (repo, sha));
CREATE TABLE IF NOT EXISTS breaks (
    repo VARCHAR, sha VARCHAR, pr BIGINT, steps VARCHAR, found_at TIMESTAMP,
    healed_at TIMESTAMP, revert_url VARCHAR, PRIMARY KEY (repo, sha));
CREATE TABLE IF NOT EXISTS merge_queue (
    repo VARCHAR PRIMARY KEY, data VARCHAR, updated_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS batches (
    repo VARCHAR, id VARCHAR, prs VARCHAR, size INTEGER, outcome VARCHAR, minutes DOUBLE,
    ts TIMESTAMP, PRIMARY KEY (repo, id, ts));
"""

_write_lock = threading.Lock()


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def _connect(self, read_only: bool):
        deadline = time.monotonic() + 10
        while True:
            try:
                con = duckdb.connect(str(self.path), read_only=read_only)
                break
            except duckdb.IOException:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        try:
            yield con
        finally:
            con.close()

    def write(self, sql: str, params: list | None = None) -> None:
        with _write_lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect(read_only=False) as con:
                con.execute(SCHEMA)
                con.execute(sql, params or [])

    def query(self, sql: str, params: list | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        # A writer in this process must not overlap a read-only open of the same file.
        try:
            return self._read(sql, params)
        except duckdb.CatalogException:
            # A database from before a table was added: create it, then ask again.
            self.write("SELECT 1")
            return self._read(sql, params)

    def _read(self, sql: str, params: list | None) -> list[dict]:
        with _write_lock, self._connect(read_only=True) as con:
            cursor = con.execute(sql, params or [])
            names = [d[0] for d in cursor.description]
            return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def create_task(self, id, workflow_id, repo, issue_url, mode, created_by) -> None:
        self.write(
            "INSERT OR IGNORE INTO tasks (id, workflow_id, repo, issue_url, mode, state,"
            " created_by) VALUES (?, ?, ?, ?, ?, 'PREPARING', ?)",
            [id, workflow_id, repo, issue_url, mode, created_by],
        )

    def update_task(self, id: str, **fields: str | None) -> None:
        allowed = {"state", "reason", "pr_url", "base_sha"}
        if not fields or set(fields) - allowed:
            raise ValueError(f"cannot update {set(fields)}")
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.write(
            f"UPDATE tasks SET {sets}, updated_at = now() WHERE id = ?", [*fields.values(), id]
        )

    def event(self, task_id: str, seq: int, type: str, actor: str, payload: dict) -> None:
        self.write(
            "INSERT OR IGNORE INTO events (task_id, seq, type, actor, payload)"
            " VALUES (?, ?, ?, ?, ?)",
            [task_id, seq, type, actor, json.dumps(payload)],
        )

    def check(self, task_id, attempt, step, status, sha, run_url, log_path) -> None:
        self.write(
            "INSERT OR REPLACE INTO checks VALUES (?, ?, ?, ?, ?, ?, ?)",
            [task_id, attempt, step, status, sha, run_url, log_path],
        )

    def finding(self, task_id, round, seq, f) -> None:
        self.write(
            "INSERT OR REPLACE INTO findings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [task_id, round, seq, f.source, f.severity, f.path, f.line, f.title, f.outcome],
        )

    def spend(self, s) -> None:
        self.write(
            "INSERT OR REPLACE INTO ledger VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                *[s.task_id, s.run, s.repo, s.issue, s.loop, s.role, s.model],
                *[s.input_tokens, s.output_tokens, s.cost_usd],
                datetime.now(UTC).replace(tzinfo=None),
            ],
        )

    def spent_on_issue(self, repo: str, issue: int, task_id: str) -> float:
        """What the other tasks on this issue cost."""
        sql = "SELECT sum(cost_usd) AS c FROM ledger WHERE repo = ? AND issue = ? AND task_id != ?"
        rows = self.query(sql, [repo, issue, task_id])
        return (rows[0]["c"] or 0.0) if rows else 0.0

    def approval(self, watch, state: str) -> None:
        seen = watch.seen
        opened = watch.opened_at.astimezone(UTC).replace(tzinfo=None)
        times = sorted(a.at for a in seen.approvals) if seen else []
        approved_at = None
        if times and times[0]:
            approved_at = datetime.fromisoformat(times[0]).astimezone(UTC).replace(tzinfo=None)
        self.write(
            "INSERT OR REPLACE INTO approvals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                *[watch.task.task_id, watch.task.repo, watch.pr_url, state],
                seen.head_sha if seen else watch.made_sha,
                ", ".join(a.user for a in seen.approvals) if seen else "",
                *([seen.merged_by, seen.closed_by, seen.ci] if seen else ["", "", "unknown"]),
                seen.green_lane if seen else False,
                "; ".join(seen.reasons) if seen else "",
                *[watch.changes_requested, opened, approved_at],
                datetime.now(UTC).replace(tzinfo=None),
            ],
        )

    def main(self, s) -> None:
        """The merge loop's latest look, and what it adds to the history."""
        now = datetime.now(UTC).replace(tzinfo=None)
        c = s.culprit
        self.write(
            "INSERT OR REPLACE INTO main_health VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                *[s.repo, s.branch, s.status, s.note, s.head, s.verified, ", ".join(s.steps)],
                s.run_url,
                *([c.pr, c.sha, c.title] if c else [None, None, None]),
                *[s.revert_url, now],
            ],
        )
        self.write(
            "INSERT OR REPLACE INTO merge_queue VALUES (?, ?, ?)",
            [s.repo, s.queue.model_dump_json(exclude={"finished"}), now],
        )
        for b in s.queue.finished:
            prs = ", ".join(f"#{n}" for n in b.prs)
            self.write(
                "INSERT INTO batches VALUES (?, ?, ?, ?, ?, ?, ?)",
                [s.repo, b.id, prs, len(b.prs), b.outcome, b.minutes, now],
            )
        for x in s.landed:
            self.write(
                "INSERT OR IGNORE INTO landed VALUES (?, ?, ?, false, ?)",
                [s.repo, x.sha, x.pr, now],
            )
        for sha in s.reverted:
            self.write(
                "UPDATE landed SET reverted = true WHERE repo = ? AND sha = ?", [s.repo, sha]
            )
        if s.status == "healthy":
            self.write(
                "UPDATE breaks SET healed_at = ? WHERE repo = ? AND healed_at IS NULL",
                [now, s.repo],
            )
        elif s.status == "broken" and s.searched and s.failing:
            self.write(
                "INSERT INTO breaks VALUES (?, ?, ?, ?, ?, NULL, ?) ON CONFLICT DO NOTHING",
                [
                    *[s.repo, s.failing, c.pr if c else None, ", ".join(s.steps)],
                    s.broke_at.astimezone(UTC).replace(tzinfo=None),
                    s.revert_url,
                ],
            )
