"""Cost and time budgets, and the ledger they are read from."""

from datetime import datetime

import pytest
from typer.testing import CliRunner

from minion.cli import app
from minion.factory import config
from minion.schema import Spend

from .test_lifecycle import CONFIG, loop_events, make_repo, pytestmark, scenario, store  # noqa: F401


def limited(loop: str) -> str:
    """CONFIG with almost no time for one loop."""
    if loop == "review":
        return CONFIG + "  review: {max_minutes: 0.00001}\n"
    line = f"  {loop}: {{"
    return CONFIG.replace(line, f"{line}max_minutes: 0.00001, ")


def spent(task_id: str, issue: int, usd: float | None) -> Spend:
    return Spend(
        task_id=task_id,
        run="1-minion_coder",
        repo="o/r",
        issue=issue,
        loop="pr",
        role="code",
        model="m",
        input_tokens=10,
        output_tokens=5,
        cost_usd=usd,
    )


@pytest.mark.parametrize(
    "extra, why",
    [
        ("limits: {max_cost_usd: 5}\n", "limits.max_cost_usd"),
        ("budget: {month_usd: 100}\n", "budget.month_usd"),
        ("budget: {issue_usd: 0}\n", "budget.issue_usd"),
    ],
)
def test_rejects(extra, why):
    with pytest.raises(config.ConfigError, match=why):
        config.parse(CONFIG + extra)


def test_every_run_is_on_the_ledger_and_the_pr_shows_its_cost(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)

    async def body(handle, task):
        assert (await handle.result()).state == "COMPLETED"
        rows = store().query("SELECT * FROM ledger WHERE task_id = ?", [task.task_id])
        assert {(r["repo"], r["issue"]) for r in rows} == {("o/r", 1)}
        assert {("", "plan"), ("", "code"), ("pr", "code"), ("review", "review")} <= {
            (r["loop"], r["role"]) for r in rows
        }
        assert all(isinstance(r["ts"], datetime) for r in rows)
        body = fake.pulls[0]["body"]
        assert "## Cost" in body and "| pr | code |" in body and "of $10" in body

    scenario(body)


def test_a_spent_issue_budget_blocks_before_any_work(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch)
    store().spend(spent("earlier", 1, 10.0))

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "BLOCKED"
        assert outcome.reason == "issue budget reached: $10.00 of $10 already spent"
        assert not fake.runs and not fake.pulls

    try:
        scenario(body)
    finally:
        # Every test shares one database and one issue.
        store().write("DELETE FROM ledger WHERE task_id = 'earlier'")


def test_inner_loop_out_of_time_pushes_anyway(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=limited("inner"))

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        assert ("LOOP_ENDED", "inner", "failed", 0) in loop_events(task)
        assert "its time budget ran out" in fake.pulls[0]["body"]

    scenario(body)


def test_pr_loop_out_of_time_blocks(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=limited("pr"))

    async def body(handle, task):
        outcome = await handle.result()
        assert (outcome.state, outcome.reason) == ("BLOCKED", "the pr loop's time budget ran out")
        assert loop_events(task)[-1][:3] == ("LOOP_ENDED", "pr", "blocked")
        assert not fake.pulls

    scenario(body)


def test_review_loop_out_of_time_keeps_the_change(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=limited("review"))

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        assert ("LOOP_ENDED", "review", "failed", 0) in loop_events(task)
        assert "the review loop's time budget ran out" in fake.pulls[0]["body"]

    scenario(body)


def test_bill(tmp_path, monkeypatch):
    monkeypatch.setenv("MINION_HOME", str(tmp_path))
    store().create_task("t1", "w", "o/r", "u", "change", "me")
    store().update_task("t1", pr_url="https://github.com/o/r/pull/12")
    store().spend(spent("t1", 5, 0.25))
    store().spend(spent("t2", 6, None))

    def bill(*args: str) -> str:
        done = CliRunner().invoke(app, ["bill", *args])
        assert done.exit_code == 0, done.output
        return done.output

    assert "o/r#5" in bill("--issue", "5") and "o/r#6" not in bill("--issue", "5")
    assert "total cost_usd: 0.2500" in bill("--pr", "12")
    assert "nothing on the ledger" in bill("--pr", "2")
    assert "nothing on the ledger" in bill("--month", "1999-01")
    assert "1 runs had no price" in bill()
