"""The repository's own files for the agents, all read from the base commit."""

from pathlib import Path

from ..schema import ROLES, RepoConfig
from ..scm import checkout
from . import config

GUIDANCE_CHARS = 20_000


RULES_CHARS = 20_000


def skill_summary(text: str) -> str:
    """What a skill is for: its front-matter `description`, or else its first line."""
    lines = text.strip().splitlines()
    if lines and lines[0].strip() == "---":
        for number, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                lines = lines[number + 1 :]
                break
            key, _, value = line.partition(":")
            if key.strip() == "description" and value.strip():
                return value.strip().strip("\"'")[:200]
    first = next((line for line in lines if line.strip()), "")
    return first.lstrip("# ").strip()[:200]


def guidance(path: Path, sha: str, repo_config: RepoConfig) -> str:
    return (checkout.read_at(path, sha, repo_config.instructions) or "")[:GUIDANCE_CHARS]


def team_files(path: Path, sha: str, repo_config: RepoConfig) -> tuple[str, dict[str, str]]:
    """Review rules and what each configured skill is for, both as of the base commit."""
    rules = [
        f"## {name}\n{checkout.read_at(path, sha, name) or ''}"
        for name in checkout.list_at(path, sha, repo_config.agents.review.rules_dir)
    ]
    skills = {}
    for role in ROLES:
        for name in getattr(repo_config.agents, role).skills:
            file = f"{repo_config.skills_dir}/{name}.md"
            if (text := checkout.read_at(path, sha, file)) is None:
                raise config.ConfigError(f"agents.{role}.skills: {file} is missing")
            skills[name] = skill_summary(text)
    return "\n\n".join(rules)[:RULES_CHARS], skills
