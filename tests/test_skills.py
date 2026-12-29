"""Skills from the project, the team and Minion, and what the worker refuses to read."""

import json
import subprocess
from pathlib import Path

import pytest

from minion.agents.roles import SEVERITIES
from minion.factory import config, team
from minion.schema import MINION_SKILLS, ROLES
from minion.scm import checkout

from . import scripted
from .test_lifecycle import CONFIG, make_repo, pytestmark, scenario, store  # noqa: F401
from .test_stage2 import run, skill

TEAM = ".minion/team/skills/code-style/SKILL.md"


def git(cwd: Path, *args: str) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def test_what_each_agent_is_offered():
    agents = (
        "agents:\n  default: {skills: [team:style]}\n"
        "  code: {skills: [add]}\n  review: {without: ['minion:code-review', 'team:style']}\n"
    )
    parsed = config.parse(CONFIG + agents)
    assert parsed.skills_for("code") == ["minion:small-change", "team:style", "add"]
    assert parsed.skills_for("review") == []
    off = config.parse(
        CONFIG + "defaults: false\nagents:\n  code: {skills: ['minion:write-tests']}\n"
    )
    assert off.skills_for("code") == ["minion:write-tests"] and off.skills_for("plan") == []
    assert parsed.active_roles() == ["plan", "investigate", "code"]


@pytest.mark.parametrize(
    "extra",
    [
        "agents:\n  code: {skills: ['minion:nope']}\n",
        "agents:\n  code: {skills: [team-style]}\n",
        "agents:\n  code: {skills: ['other:style']}\n",
        "agents:\n  default: {without: [add]}\n",
        "team: docs/team\n",
        "team: {repo: o/t, ref: '--upload-pack=x'}\n",
        "team: {repo: ../t, ref: v1}\n",
        "team: {repo: o/t, ref: v1, path: ../x}\n",
        "team: {repo: o/t}\n",
    ],
)
def test_rejects(extra):
    with pytest.raises(config.ConfigError):
        config.parse(CONFIG + extra)


def test_minions_skills_load():
    for name in MINION_SKILLS.values():
        text = (team.BUILTIN / name / "SKILL.md").read_text()
        assert team.skill_problem(name, text) is None, name
    assert set(MINION_SKILLS) == set(ROLES)


@pytest.mark.parametrize("name", ["../x", "a/../../x", "/etc/x", ".GIT/hooks/x", "a\\..\\x"])
def test_unsafe_file_names_are_refused(tmp_path, monkeypatch, name):
    monkeypatch.setattr(checkout, "files_at", lambda *a: [("SKILL.md", "1", 1), (name, "2", 1)])
    monkeypatch.setattr(checkout, "read_blob", lambda *a: b"x")
    folder = team._Folder(tmp_path, "sha", ".minion/team", "team")
    with pytest.raises(config.ConfigError, match="unsafe file name"):
        team._skill_files("team:code-style", folder, folder)


def test_local_team_and_default_skills_reach_the_agent(tmp_path, monkeypatch):
    agents = "agents:\n  code: {skills: ['team:code-style', add]}\n"
    extra = {
        TEAM: skill("code-style", "Team style"),
        ".minion/team/skills/code-style/references/names.md": "REFERENCE",
        ".minion/team/review/rules.md": "- Name the numbers.\n",
        ".minion/skills/add/SKILL.md": skill("add", "When changing add"),
    }
    fake = make_repo(tmp_path, monkeypatch, config=CONFIG + agents, extra=extra)
    scripted.seen.clear()
    monkeypatch.setattr(scripted, "load", "team-code-style")

    def check(task, made, show):
        instructions = next(i for i, _ in scripted.seen if "smallest change" in i)
        for line in ("- team-code-style: Team style", "- add:", "- minion-small-change:"):
            assert line in instructions
        assert any("Body of code-style." in text for _, text in scripted.seen)
        # Copied for the agent, and never committed.
        assert not [p for p in made if p.startswith(".minion")]
        [row] = store().query(
            "SELECT payload FROM events WHERE task_id = ? AND type = 'CONFIG'", [task.task_id]
        )
        record = json.loads(row["payload"])["skills"]
        assert record["agents"]["code"] == ["minion:small-change", "team:code-style", "add"]
        assert record["team"].startswith(".minion/team@")

    run(fake, check)


def test_severity_meanings_do_not_depend_on_a_skill(tmp_path, monkeypatch):
    agents = "agents:\n  review: {enabled: true, without: ['minion:code-review']}\n"
    fake = make_repo(tmp_path, monkeypatch, config=CONFIG + agents)
    scripted.seen.clear()

    def check(task, made, show):
        reviews = [i for i, _ in scripted.seen if "Review the diff" in i]
        assert reviews and all(SEVERITIES.strip() in i for i in reviews)
        assert not any("minion-code-review" in i for i in reviews)

    run(fake, check)


def team_repo(tmp_path: Path) -> str:
    """`o/team.git` beside the project, with one skill, a rule and a symlink, tagged v1."""
    seed = tmp_path / "team-seed"
    (seed / "skills" / "code-style").mkdir(parents=True)
    (seed / "review").mkdir()
    (seed / "skills" / "code-style" / "SKILL.md").write_text(skill("code-style", "From the repo"))
    (seed / "skills" / "code-style" / "leak.md").symlink_to("/etc/passwd")
    (seed / "review" / "rules.md").write_text("- From the team repository.\n")
    git(seed, "init", "-q", "-b", "main")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "init")
    git(seed, "tag", "-a", "v1", "-m", "v1")
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(tmp_path / "o" / "team.git"))
    return git(seed, "rev-parse", "HEAD")


REPO = "team: {repo: o/team, ref: v1}\nagents:\n  code: {skills: ['team:code-style']}\n"


def test_team_repository(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=CONFIG + REPO)
    commit = team_repo(tmp_path)
    monkeypatch.setenv("MINION_TEAM_REPOS", "O/Team")
    scripted.seen.clear()

    def check(task, made, show):
        assert any("- team-code-style: From the repo" in i for i, _ in scripted.seen)
        [row] = store().query(
            "SELECT payload FROM events WHERE task_id = ? AND type = 'CONFIG'", [task.task_id]
        )
        assert json.loads(row["payload"])["skills"]["team"] == f"o/team@{commit}"

    run(fake, check)


def test_team_repository_files_are_copied_without_symlinks(tmp_path, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "-qm", "init", "--allow-empty")
    (tmp_path / "o").mkdir()
    commit = team_repo(tmp_path)
    monkeypatch.setenv("MINION_TEAM_REPOS", "o/team")

    def fetch(source, dest):
        return checkout.clone_at(str(tmp_path / "o" / "team.git"), dest, source.ref, None)

    parsed = config.parse(CONFIG + REPO)
    sha = checkout.head(repo)
    rules, record = team.load(repo, sha, parsed, fetch)
    copied = repo / ".minion" / ".skills" / "team-code-style"
    assert [p.name for p in copied.iterdir()] == ["SKILL.md"]
    assert "name: team-code-style" in (copied / "SKILL.md").read_text()
    assert "From the team repository" in rules and "## team/rules.md" in rules
    assert record["team"] == f"o/team@{commit}"
    # Loading again, as a retried activity would, gives the same files.
    assert team.load(repo, sha, parsed, fetch)[0] == rules
    # Neither a commit nor a restore touches them.
    (repo / "new.txt").write_text("x")
    made = checkout.commit(repo, sha, "change")
    assert made.changed == ["new.txt"]
    checkout.restore(repo, sha, "undo")
    assert copied.is_dir() and not (repo / "new.txt").exists()


@pytest.mark.parametrize(
    "extra, allowed, reason",
    [
        (REPO, "", "MINION_TEAM_REPOS"),
        (REPO.replace("v1", "v9"), "o/team", "cannot read o/team@v9"),
        (REPO.replace("v1", "main"), "o/team", "cannot read o/team@main"),
        ("team: .minion/shared\n", "", "has no skills/ or review/"),
        ("agents:\n  code: {skills: ['team:gone']}\n", "", "skills/gone/SKILL.md is missing"),
    ],
)
def test_team_problems_block_the_task(tmp_path, monkeypatch, extra, allowed, reason):
    make_repo(tmp_path, monkeypatch, config=CONFIG + extra)
    team_repo(tmp_path)
    monkeypatch.setenv("MINION_TEAM_REPOS", allowed)

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "BLOCKED"
        assert reason in outcome.reason

    scenario(body)


def test_a_repository_cannot_take_the_reserved_folder(tmp_path, monkeypatch):
    make_repo(tmp_path, monkeypatch, extra={".minion/.skills/x": "x"})

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "BLOCKED" and "reserved" in outcome.reason

    scenario(body)
