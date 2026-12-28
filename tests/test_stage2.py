"""The review loop and the test role, on the whole workflow."""

import os
import sys

from minion import settings

from . import scripted
from .test_lifecycle import CONFIG, make_repo, pytestmark, scenario, store  # noqa: F401

REVIEW = CONFIG + "agents:\n  review: {enabled: true}\n"
TESTS = CONFIG + "agents:\n  test: {enabled: true}\n"
RULES = {".minion/review/rules.md": "- Name every number.\n"}


def run(fake, check):
    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        [made] = fake.pulls
        check(task, made, lambda path: fake.git("show", f"{made['head']}:{path}"))

    scenario(body)


def findings(task):
    sql = "SELECT * FROM findings WHERE task_id = ? AND round = 1 ORDER BY seq"
    return store().query(sql, [task.task_id])


def test_fixes_findings_and_posts_them(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=REVIEW, extra=RULES)

    def check(task, made, show):
        assert "# checked" in show("calc.py")
        assert "1 findings fixed, 1 open" in made["body"]
        rows = findings(task)
        assert [(r["source"], r["outcome"], r["line"]) for r in rows] == [
            ("general", "fixed", 2),
            ("team-rules", "open", 4),
        ]
        comments = [c for r in fake.reviews for c in r["comments"]]
        assert {c["path"] for c in comments} == {"calc.py", "test_calc.py"}
        assert all(r["event"] == "COMMENT" for r in fake.reviews)
        assert "Fixed in " in comments[0]["body"] + comments[1]["body"]
        assert not any("@you" in c["body"] for c in comments)

    run(fake, check)


def test_a_fix_that_breaks_checks_is_left_out(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, title="badfix", config=REVIEW)

    def check(task, made, show):
        assert "return a + b" in show("calc.py") and "# checked" not in show("calc.py")
        assert "broke the checks" in made["body"] and "| unit | PASS |" in made["body"]
        [row] = findings(task)
        assert row["outcome"] == "open"

    run(fake, check)


def test_nothing_is_called_fixed_without_a_verdict(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, title="noverdict", config=REVIEW)

    def check(task, made, show):
        assert "0 findings fixed, 1 open" in made["body"]
        assert [r["outcome"] for r in findings(task)] == ["open"]

    run(fake, check)


def test_tester_adds_tests(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=TESTS)

    def check(task, made, show):
        assert "test_more" in show("tests/test_more.py")
        assert "Tests: added in tests/test_more.py" in made["body"]

    run(fake, check)


def test_failing_new_test_is_left_out_and_reported(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, title="badtest", config=TESTS)

    def check(task, made, show):
        assert "tests/test_more.py" not in fake.git("ls-tree", "-r", "--name-only", made["head"])
        assert "were left out" in made["body"]
        assert not (settings.load().checkouts / task.task_id).exists()

    run(fake, check)


def test_tester_cannot_change_source(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, title="sneaky", config=TESTS)

    def check(task, made, show):
        assert "return a + b" in show("calc.py")
        assert "test role changed non-test files" in made["body"]

    run(fake, check)


def test_local_checks_replace_ci(tmp_path, monkeypatch):
    from .test_localrun import FAKE

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE)
    (bin_dir / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    pytest_command = f"{sys.executable} -m pytest -q -p no:cacheprovider"
    local = (
        "version: 1\nverify:\n  required_steps: [unit]\n  local:\n    image: img\n"
        f"    steps:\n      unit: {pytest_command}\n"
    )
    fake = make_repo(tmp_path, monkeypatch, config=local)

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        assert not fake.runs  # GitHub was never asked for a run
        assert "local Docker, image img" in fake.pulls[0]["body"]

    scenario(body, local=True)


def test_each_agent_is_told_about_its_own_skills(tmp_path, monkeypatch):
    agents = (
        "agents:\n  plan: {skills: [plans]}\n  code: {skills: [add]}\n"
        "  test: {enabled: true}\n  review: {enabled: true, skills: [add]}\n"
    )
    skills = {
        ".minion/skills/add.md": "---\ndescription: When changing add\n---\n# Changing add\n",
        ".minion/skills/plans.md": "# How we plan\n",
    }
    fake = make_repo(tmp_path, monkeypatch, config=CONFIG + agents, extra=skills)
    scripted.seen.clear()

    def check(task, made, show):
        add, plans = ".minion/skills/add.md: When changing add", ".minion/skills/plans.md: How we"
        wanted = {
            "Plan the change": (False, True),
            "smallest change": (True, False),
            "Write only test": (False, False),
            "Review the diff": (True, False),
        }
        for role, expected in wanted.items():
            prompts = [prompt for instructions, prompt in scripted.seen if role in instructions]
            assert prompts, role
            assert {(add in p, plans in p) for p in prompts} == {expected}, role

    run(fake, check)


def test_a_missing_skill_blocks_the_task(tmp_path, monkeypatch):
    make_repo(tmp_path, monkeypatch, config=CONFIG + "agents:\n  code: {skills: [gone]}\n")

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "BLOCKED"
        assert ".minion/skills/gone.md is missing" in outcome.reason

    scenario(body)
