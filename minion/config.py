"""`.minion/config.yaml`, always read from the base commit."""

import yaml

from .models import RepoConfig

CONFIG_PATH = ".minion/config.yaml"


class ConfigError(ValueError):
    pass


def parse(text: str) -> RepoConfig:
    try:
        return RepoConfig.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValueError) as exc:
        raise ConfigError(f"invalid {CONFIG_PATH}: {exc}") from exc
