import os

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.workspaces import WorkspaceRef
from pydantic_ai_harness.file_system import FileSystem

from minion.agents.capabilities import PROTECTED, WRITE_TOOLS, TaskCheckout
from minion.ci import github_actions as verify
from minion.cli import load_env, parse_issue_url
from minion.factory import config
from minion.schema import Limits
from minion.scm import checkout
from minion.scm import pr_text as pr


@pytest.fixture
def repo(tmp_path):
    checkout.git(None, "init", "-q", "-b", "main", str(tmp_path))
    (tmp_path / "a.py").write_text("x = 1\n")
    checkout.git(tmp_path, "add", "-A")
    checkout.git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    return tmp_path, checkout.git(tmp_path, "rev-parse", "HEAD").strip()


INNER = "local: {image: i, steps: {unit: 'true'}}"


def test_commit_includes_new_files_and_flags_tests(repo):
    path, base = repo
    (path / "test_a.py").write_text("def test_a():\n    pass\n")
    made = checkout.commit(path, base, "msg")
    assert made.changed == ["test_a.py"] and made.flagged == ["test_a.py"]
    assert checkout.commit(path, base, "msg").sha == made.sha  # a retry adds nothing


def test_commit_refuses_forbidden_paths_and_empty_changes(repo):
    path, base = repo
    with pytest.raises(checkout.NoChanges):
        checkout.commit(path, base, "msg")
    (path / ".minion").mkdir()
    (path / ".minion" / "config.yaml").write_text("x")
    with pytest.raises(checkout.ForbiddenChange):
        checkout.commit(path, base, "msg")


def test_push_only_to_minion_branches(repo):
    path, base = repo
    with pytest.raises(checkout.CheckoutError):
        checkout.push(path, base, "main", None)


def test_read_at_ignores_symlinks(repo):
    path, _ = repo
    (path / "link").symlink_to("/etc/hostname")
    checkout.git(path, "add", "-A")
    checkout.git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "link")
    assert checkout.read_at(path, "HEAD", "link") is None


@pytest.mark.parametrize(
    ("steps", "expected"),
    [(["success"], "PASS"), (["failure"], "FAIL"), (["skipped"], "NOT_RUN"), ([], "NOT_RUN")],
)
def test_evaluate(steps, expected):
    jobs = [{"steps": [{"name": "unit", "conclusion": c} for c in steps]}]
    assert verify.evaluate(["unit"], jobs)[0].status == expected


def test_config_rejects_unknown_keys_and_empty_steps():
    with pytest.raises(config.ConfigError):
        config.parse(f"version: 1\nverify: {{required_steps: [], {INNER}}}")
    with pytest.raises(config.ConfigError):
        config.parse(f"version: 1\nverify: {{required_steps: [unit], {INNER}}}\nextra: 1")


def test_pr_text_cannot_mention_or_close():
    text = pr.quiet("Fixes #3, closes o/r#4, thanks @bob")
    assert "Fixes #3" not in text and "closes o/r#4" not in text and "@bob" not in text


def test_issue_url():
    assert parse_issue_url("https://github.com/o/r/issues/7") == ("o/r", 7)
    for bad in ("https://github.com/o/r/pull/7", "https://github.com/../r/issues/1"):
        with pytest.raises(ValueError):
            parse_issue_url(bad)


@pytest.mark.parametrize(
    "target", [".git/config", ".github/workflows/a.yml", ".minion/config.yaml", "../x", "/etc/x"]
)
def test_agent_cannot_write_protected_paths(tmp_path, target):
    task = tmp_path / "task"
    task.mkdir()

    def reply(messages, info):
        if len(messages) == 1:
            call = ToolCallPart("write_file", {"path": target, "content": "x"})
            return ModelResponse(parts=[call])
        return ModelResponse(parts=[TextPart("done")])

    agent = Agent(
        FunctionModel(reply),
        capabilities=[
            TaskCheckout(base=str(tmp_path)),
            FileSystem(tools=WRITE_TOOLS, read_only_patterns=PROTECTED),
        ],
    )
    agent.run_sync("go", workspace=WorkspaceRef(provider="local", id=str(task)))
    assert not (task / target).exists()


def test_commit_includes_ignored_files_and_flags_gitignore(repo):
    path, base = repo
    (path / ".gitignore").write_text("lib/\n")
    (path / "lib").mkdir()
    (path / "lib" / "x.py").write_text("y = 1\n")
    made = checkout.commit(path, base, "msg")
    assert "lib/x.py" in made.changed and ".gitignore" in made.flagged


@pytest.mark.parametrize("text", ["Fixes https://github.com/o/r/issues/1", "Closes GH-2"])
def test_pr_text_cannot_close_by_url(text):
    assert "issue " in pr.quiet(text)


def test_timed_out_step_is_auto_fixable_but_a_cancelled_run_is_not():
    class GH:
        def __init__(self, step):
            self.step = step

        def runs(self, *a):
            run = {"id": 1, "head_sha": "s", "status": "completed", "conclusion": "cancelled"}
            return [{**run, "html_url": "u"}]

        def jobs(self, *a):
            steps = [{"name": "unit", "conclusion": self.step}]
            return [{"id": 1, "conclusion": "cancelled", "steps": steps}]

        def job_log(self, *a):
            return "log"

    assert verify.poll(GH("cancelled"), "o/r", "w.yml", ["unit"], "s", "b").state == "failed"
    state = verify.poll(GH("skipped"), "o/r", "w.yml", ["unit"], "s", "b").state
    assert state == "infrastructure"


def test_env_file_fills_gaps_but_does_not_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Set then delete, so that monkeypatch removes what the file adds.
    monkeypatch.setenv("MINION_TEST_FROM_FILE", "")
    monkeypatch.delenv("MINION_TEST_FROM_FILE")
    monkeypatch.setenv("MINION_TEST_SET", "shell")
    (tmp_path / ".env").write_text("MINION_TEST_FROM_FILE=file\nMINION_TEST_SET=file\n")
    load_env()
    assert os.environ["MINION_TEST_FROM_FILE"] == "file"
    assert os.environ["MINION_TEST_SET"] == "shell"


def test_the_old_name_max_repairs_is_still_read():
    assert Limits.model_validate({"max_repairs": 4}).auto_fix_rounds == 4
    assert Limits.model_validate({"auto_fix_rounds": 3}).auto_fix_rounds == 3
    assert Limits(auto_fix_rounds=1).model_dump()["auto_fix_rounds"] == 1
    with pytest.raises(ValidationError):
        Limits.model_validate({"auto_fix_rounds": 1, "max_repairs": 2})
