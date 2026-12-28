"""Gathers what the agents are given: skills, review rules and repository guidance.

The project's files are read from the base commit, the team's from that commit or from the
team repository, and Minion's from this package.
"""

import os
import shutil
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from ..schema import LOADED_SKILLS, RepoConfig, TeamRepo, skill_name
from ..scm import checkout
from . import config

GUIDANCE_CHARS = 20_000
RULES_CHARS = 20_000
MAX_FILE_BYTES = 200_000
MAX_TOTAL_BYTES = 2_000_000
BUILTIN = Path(__file__).parent / "builtin"

# Clones a team repository into a directory and returns the commit of its `ref`.
Fetch = Callable[[TeamRepo, Path], str]


def skill_problem(name: str, text: str) -> str | None:
    """Why `SKILL.md` would not load. Pydantic AI leaves a bad skill out with only a warning."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return "has no front matter"
    try:
        end = next(n for n, line in enumerate(lines[1:], start=1) if line.strip() == "---")
        front = yaml.safe_load("\n".join(lines[1:end]))
    except (StopIteration, yaml.YAMLError):
        return "has broken front matter"
    if not isinstance(front, dict) or not str(front.get("description") or "").strip():
        return "needs a `description`"
    if front.get("name", name) != name:
        return f"`name` must be {name}, as its folder is"
    if front.get("disable-model-invocation"):
        return "sets disable-model-invocation, so no agent could load it"
    return None


def guidance(path: Path, sha: str, repo_config: RepoConfig) -> str:
    return (checkout.read_at(path, sha, repo_config.instructions) or "")[:GUIDANCE_CHARS]


def allowed_repos() -> set[str]:
    """Team repositories the person running the worker lets it read."""
    listed = os.environ.get("MINION_TEAM_REPOS", "")
    return {r.strip().lower() for r in listed.split(",") if r.strip()}


class _Folder:
    """A directory at one commit: the project's skills, or the team's folder."""

    def __init__(self, repo: Path, sha: str, directory: str, label: str):
        self.repo, self.sha, self.directory, self.label = repo, sha, directory, label

    def _join(self, path: str) -> str:
        return path if self.directory == "." else f"{self.directory}/{path}"

    def files(self, path: str) -> list[tuple[str, str, int]]:
        return checkout.files_at(self.repo, self.sha, self._join(path))

    def rules(self, path: str, label: str) -> list[str]:
        directory = self._join(path) if path else self.directory
        return [
            f"## {label}{name.removeprefix(directory + '/')}\n"
            f"{checkout.read_at(self.repo, self.sha, name) or ''}"
            for name in checkout.list_at(self.repo, self.sha, directory)
        ]


def _skill_files(ref: str, project: _Folder, team: _Folder) -> list[tuple[str, bytes]]:
    """(path, content) of every file of one skill, with a `SKILL.md` that will load."""
    source, _, name = ref.rpartition(":")
    if source == "minion":
        root = BUILTIN / name
        found = [(p.relative_to(root).as_posix(), p.read_bytes()) for p in root.rglob("*.md")]
        where = f"Minion's {name}"
    else:
        folder, path = (team, f"skills/{name}") if source == "team" else (project, name)
        listed = folder.files(path)
        if any(size > MAX_FILE_BYTES for _, _, size in listed):
            raise config.ConfigError(f"skill {ref}: a file is larger than {MAX_FILE_BYTES} bytes")
        if sum(size for _, _, size in listed) > MAX_TOTAL_BYTES:
            raise config.ConfigError(f"skill {ref} is larger than {MAX_TOTAL_BYTES} bytes")
        found = [(rel, checkout.read_blob(folder.repo, blob)) for rel, blob, _ in listed]
        where = f"{folder.label}/{path}"
    for rel, _ in found:
        # A team repository is never checked out, so Git has not vetted these names.
        parts = rel.split("/")
        if any(p in ("", ".", "..") or p.lower() == ".git" for p in parts) or "\\" in rel:
            raise config.ConfigError(f"skill {ref}: unsafe file name {rel!r}")
    files = dict(found)
    if "SKILL.md" not in files:
        raise config.ConfigError(f"skill {ref}: {where}/SKILL.md is missing")
    text = files["SKILL.md"].decode(errors="replace")
    if problem := skill_problem(name, text):
        raise config.ConfigError(f"skill {ref}: {where}/SKILL.md {problem}")
    if source:
        files["SKILL.md"] = _renamed(text, skill_name(ref)).encode()
    return list(files.items())


def _renamed(text: str, name: str) -> str:
    lines = text.split("\n")
    end = next(n for n, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    front = yaml.safe_load("\n".join(lines[1:end])) | {"name": name}
    header = yaml.safe_dump(front, sort_keys=False, allow_unicode=True)
    return "\n".join(["---", header.rstrip("\n"), "---", *lines[end + 1 :]])


def _write(repo: Path, skills: dict[str, list[tuple[str, bytes]]]) -> None:
    """Puts the skills into the checkout, where no agent can write and nothing is committed."""
    target = repo / LOADED_SKILLS
    if (repo / ".minion").is_symlink() or checkout.git(repo, "ls-files", "--", LOADED_SKILLS):
        raise config.ConfigError(f"{LOADED_SKILLS} is reserved for Minion; remove it")
    if target.is_symlink():
        target.unlink()
    shutil.rmtree(target, ignore_errors=True)
    if sum(len(data) for files in skills.values() for _, data in files) > MAX_TOTAL_BYTES:
        raise config.ConfigError(f"the skills are larger than {MAX_TOTAL_BYTES} bytes together")
    for name, files in skills.items():
        for rel, data in files:
            file = target / name / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a") as out:
        out.write(f"\n/{LOADED_SKILLS}/\n")


def load(repo: Path, sha: str, repo_config: RepoConfig, fetch: Fetch) -> tuple[str, dict]:
    """Copies each agent's skills into the checkout.

    Returns the review rules, the team's first, and a record of where everything came from.
    """
    with TemporaryDirectory() as scratch:
        source = repo_config.team
        if isinstance(source, TeamRepo):
            if source.repo.lower() not in allowed_repos():
                raise config.ConfigError(
                    f"team repository {source.repo} is not allowed; "
                    "add it to MINION_TEAM_REPOS on the worker"
                )
            clone = Path(scratch) / "team"
            commit = fetch(source, clone)
            team = _Folder(clone, commit, source.path, source.repo)
            origin = f"{source.repo}@{commit}"
        else:
            team = _Folder(repo, sha, source, source)
            origin = f"{source}@{sha}"
        asked_for = "team" in repo_config.model_fields_set
        if asked_for and not team.files("skills") and not team.files("review"):
            raise config.ConfigError(f"team: {origin} has no skills/ or review/")
        project = _Folder(repo, sha, repo_config.skills_dir, repo_config.skills_dir)
        offered = {role: repo_config.skills_for(role) for role in repo_config.active_roles()}
        refs = dict.fromkeys(ref for found in offered.values() for ref in found)
        _write(repo, {skill_name(ref): _skill_files(ref, project, team) for ref in refs})
        own = _Folder(repo, sha, repo_config.agents.review.rules_dir, "")
        rules = team.rules("review", "team/") + own.rules("", "")
    record = {"minion": version("open-minion"), "team": origin, "agents": offered}
    return "\n\n".join(rules)[:RULES_CHARS], record
