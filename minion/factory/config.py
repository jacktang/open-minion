"""`.minion/factory.yaml`, always read from the base commit."""

from pathlib import Path

import yaml

from ..schema import ROLES, RepoConfig
from ..scm import checkout
from . import model_rules

CONFIG_PATH = ".minion/factory.yaml"
OLD_PATH = ".minion/config.yaml"  # still read when there is no factory.yaml


class ConfigError(ValueError):
    pass


def parse(text: str, name: str = CONFIG_PATH) -> RepoConfig:
    try:
        return RepoConfig.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValueError) as exc:
        raise ConfigError(f"invalid {name}: {exc}") from exc


def load(path: Path, sha: str, branch: str) -> RepoConfig:
    for name in (CONFIG_PATH, OLD_PATH):
        if (text := checkout.read_at(path, sha, name)) is not None:
            return parse(text, name)
    raise ConfigError(f"{CONFIG_PATH} is missing on {branch}")


def check_models(repo_config: RepoConfig) -> None:
    """Fail before any work when an agent's model cannot be used on this worker."""
    agents = repo_config.agents
    off = {r for r in ("test", "review") if not getattr(agents, r).enabled}
    used = [repo_config.model_name(r) for r in ROLES if r not in off]
    for name in dict.fromkeys(filter(None, used)):
        if problem := model_rules.problem(repo_config.models[name]):
            raise ConfigError(f"model {name}: {problem}")
