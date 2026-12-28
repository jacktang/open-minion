"""Checks on the models a repository defines, and how they travel to the worker's libraries.

A repository's config chooses `base_url` and `key_env`, so the worker must limit both. Without
that, a merged change could send a key or the GitHub token to any server.
"""

import os
from urllib.parse import urlsplit

from ..schema import ModelDef

PREFIX = "minion-model:"
OFFICIAL = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
}
KNOWN_HOSTS = {"api.openai.com", "api.anthropic.com", "api.deepseek.com"}


def allowed_hosts() -> set[str]:
    """Extra hosts the person running the worker trusts, as `host` or `host:port`."""
    listed = os.environ.get("MINION_MODEL_HOSTS", "")
    return {h.strip().lower() for h in listed.split(",") if h.strip()}


VENDOR = {"openai": "api.openai.com", "anthropic": "api.anthropic.com"}
# The clients add these to every request on their own, whatever the host.
VENDOR_ONLY = {
    "openai": ("OPENAI_CUSTOM_HEADERS",),
    "anthropic": ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS"),
}


def base_url(model: ModelDef) -> str:
    return (model.base_url or OFFICIAL[model.api]).rstrip("/")


def host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def problem(model: ModelDef) -> str | None:
    """Why the worker will not use this model, or None."""
    url = base_url(model)
    try:
        parts = urlsplit(url)
        name, port = host(url), parts.port
    except ValueError:
        return f"base_url is not a URL: {url}"
    if parts.scheme not in ("http", "https") or not name or "@" in parts.netloc or "\\" in url:
        return f"base_url must be a plain http(s) URL: {url}"
    address = f"{name}:{port}" if port else name
    known = parts.scheme == "https" and port in (None, 443) and name in KNOWN_HOSTS
    if not known and address not in allowed_hosts():
        return f"host {address} is not allowed; add it to MINION_MODEL_HOSTS on the worker"
    if known and not model.key_env:
        return f"key_env is required for {name}"
    if model.key_env and not os.environ.get(model.key_env):
        return f"{model.key_env} is not set on the worker"
    if name != VENDOR[model.api]:
        for variable in VENDOR_ONLY[model.api]:
            if os.environ.get(variable):
                return f"unset {variable} on the worker before using {name}"
    return None


def encode(model: ModelDef) -> str:
    """The model ID of a run. It names the key's variable and never holds the key."""
    return PREFIX + model.model_dump_json(exclude_none=True)


def decode(model_id: str) -> ModelDef:
    return ModelDef.model_validate_json(model_id.removeprefix(PREFIX))
