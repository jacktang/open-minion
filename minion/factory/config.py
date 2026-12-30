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


def _mapping(value, key: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{key} must be a mapping")
    return dict(value)


def _only(found: dict, allowed: set[str], key: str) -> None:
    if unknown := sorted(set(map(str, found)) - allowed):
        raise ValueError(f"{key} has unknown keys: {', '.join(unknown)}")


def _from_v1(data: dict) -> dict:
    """`verify.local` is the inner loop."""
    verify = _mapping(data.get("verify"), "verify")
    if "local" not in verify:
        raise ValueError(
            "the inner loop is required: set `verify.local` with `image` and `steps`,"
            " or use `loops.inner` in version 2"
        )
    return data | {"inner": verify.pop("local"), "verify": verify}


def _from_v2(data: dict) -> dict:
    """`loops` says when and how often; `agents` says who."""
    if "verify" in data:
        raise ValueError("version 2 has no `verify`; use `loops.pr`")
    loops = _mapping(data.pop("loops", None), "loops")
    _only(loops, {"inner", "pr", "review"}, "loops")
    for required in ("inner", "pr"):
        if required not in loops:
            raise ValueError(f"loops.{required} is required")
    pr = _mapping(loops["pr"], "loops.pr")
    limits = _mapping(data.get("limits"), "limits")
    if "auto_fix_rounds" in limits or "max_repairs" in limits:
        raise ValueError("version 2 sets auto_fix_rounds in `loops.pr`, not in `limits`")
    if "auto_fix_rounds" in pr:
        limits["auto_fix_rounds"] = pr.pop("auto_fix_rounds")
    review = _mapping(loops.get("review"), "loops.review")
    _only(review, {"fix", "rules_dir"}, "loops.review")
    agents = _mapping(data.get("agents"), "agents")
    reviewer = _mapping(agents.get("review"), "agents.review")
    if moved := sorted({"enabled", "fix", "rules_dir"} & set(reviewer)):
        raise ValueError(f"version 2 does not take agents.review.{moved[0]}; see `loops.review`")
    agents["review"] = reviewer | review | {"enabled": True}
    return data | {"inner": loops["inner"], "verify": pr, "limits": limits, "agents": agents}


def parse(text: str, name: str = CONFIG_PATH) -> RepoConfig:
    try:
        data = yaml.safe_load(text)
        if isinstance(data, dict):
            if "inner" in data:
                raise ValueError("unknown key `inner`")
            data = _from_v2(data) if data.get("version") == 2 else _from_v1(data)
        return RepoConfig.model_validate(data)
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
