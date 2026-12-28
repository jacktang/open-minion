"""`.minion/factory.yaml`, always read from the base commit."""

from pathlib import Path

import yaml

from . import checkout
from .models import RepoConfig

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
