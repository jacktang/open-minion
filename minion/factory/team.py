"""The repository's own files for the agents, all read from the base commit."""

from pathlib import Path

import yaml

from ..schema import ROLES, RepoConfig
from ..scm import checkout
from . import config

GUIDANCE_CHARS = 20_000


RULES_CHARS = 20_000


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


def team_files(path: Path, sha: str, repo_config: RepoConfig) -> str:
    """The review rules as of the base commit, after checking every configured skill."""
    rules = [
        f"## {name}\n{checkout.read_at(path, sha, name) or ''}"
        for name in checkout.list_at(path, sha, repo_config.agents.review.rules_dir)
    ]
    for role in ROLES:
        for name in getattr(repo_config.agents, role).skills:
            file = f"{repo_config.skills_dir}/{name}/SKILL.md"
            if (text := checkout.read_at(path, sha, file)) is None:
                raise config.ConfigError(f"agents.{role}.skills: {file} is missing")
            if problem := skill_problem(name, text):
                raise config.ConfigError(f"agents.{role}.skills: {file} {problem}")
    return "\n\n".join(rules)[:RULES_CHARS]
