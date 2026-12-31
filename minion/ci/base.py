"""What every CI provider offers: `preflight`, `poll` and `cancel`."""

from pathlib import Path
from typing import Protocol

from ..schema import PrLoopConfig, VerifyResult

LOG_TAIL_CHARS = 20_000


class Verifier(Protocol):
    def preflight(self, path: Path, base_sha: str, config: PrLoopConfig) -> str | None:
        """Why the repository is not set up, or None."""

    def poll(
        self, path: Path, repo: str, sha: str, branch: str, config: PrLoopConfig
    ) -> VerifyResult: ...

    def cancel(self, repo: str, branch: str) -> None: ...
