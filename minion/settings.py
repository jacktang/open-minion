"""Process settings, read from the environment."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    home: Path
    model: str
    temporal_address: str
    temporal_namespace: str
    task_queue: str
    github_api: str
    git_base: str
    allow_unpriced: bool
    poll_seconds: float
    start_timeout_seconds: float
    approval_poll_seconds: float
    main_poll_seconds: float

    @property
    def db_path(self) -> Path:
        return self.home / "minion.duckdb"

    @property
    def checkouts(self) -> Path:
        return self.home / "checkouts"

    @property
    def artifacts(self) -> Path:
        return self.home / "artifacts"


def load() -> Settings:
    env = os.environ
    model = env.get("MINION_MODEL", "anthropic:claude-sonnet-5-6")
    return Settings(
        home=Path(env.get("MINION_HOME", "~/.minion")).expanduser().resolve(),
        model=model,
        temporal_address=env.get("TEMPORAL_ADDRESS", "localhost:7233"),
        temporal_namespace=env.get("TEMPORAL_NAMESPACE", "default"),
        task_queue=env.get("MINION_TASK_QUEUE", "minion"),
        github_api=env.get("MINION_GITHUB_API", "https://api.github.com"),
        git_base=env.get("MINION_GIT_BASE", "https://github.com"),
        allow_unpriced=env.get("MINION_ALLOW_UNPRICED") == "1",
        poll_seconds=float(env.get("MINION_POLL_SECONDS", "20")),
        start_timeout_seconds=float(env.get("MINION_START_TIMEOUT_SECONDS", "600")),
        approval_poll_seconds=float(env.get("MINION_APPROVAL_POLL_SECONDS", "300")),
        main_poll_seconds=float(env.get("MINION_MAIN_POLL_SECONDS", "120")),
    )
