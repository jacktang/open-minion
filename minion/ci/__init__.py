"""CI/CD providers: each turns a run for one commit into check results.

GitHub Actions is the default. Local Docker is chosen with `--local`.
"""

from ..scm.github import GitHub
from .base import Verifier
from .github_actions import GitHubActions
from .local_docker import LocalDocker


def provider(name: str, gh: GitHub) -> Verifier:
    return LocalDocker() if name == "local" else GitHubActions(gh)
