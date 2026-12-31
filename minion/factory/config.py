"""`.minion/factory.yaml`, always read from the base commit."""

from pathlib import Path

import yaml

from ..schema import RepoConfig
from ..scm import checkout
from . import model_rules

CONFIG_PATH = ".minion/factory.yaml"


class ConfigError(ValueError):
    pass


def parse(text: str) -> RepoConfig:
    try:
        return RepoConfig.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValueError) as exc:
        raise ConfigError(f"invalid {CONFIG_PATH}: {exc}") from exc


def load(path: Path, sha: str, branch: str) -> RepoConfig:
    if (text := checkout.read_at(path, sha, CONFIG_PATH)) is None:
        raise ConfigError(f"{CONFIG_PATH} is missing on {branch}")
    return parse(text)


def check_models(repo_config: RepoConfig) -> None:
    """Fail before any work when an agent's model cannot be used on this worker."""
    used = [repo_config.model_name(r) for r in repo_config.active_roles()]
    for name in dict.fromkeys(filter(None, used)):
        if problem := model_rules.problem(repo_config.models[name]):
            raise ConfigError(f"model {name}: {problem}")
