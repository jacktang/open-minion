"""CI/CD providers: each turns a run for one commit into check results.

GitHub Actions is the default and Cloudflare Workers Builds an alternative. Local Docker is
chosen with `--local`.
"""

from ..scm.github import GitHub
from .base import Verifier
from .cloudflare_builds import CloudflareBuilds, CloudflareError, allowed_workers
from .github_actions import GitHubActions
from .local_docker import LocalDocker

__all__ = [
    "CloudflareBuilds",
    "CloudflareError",
    "GitHubActions",
    "LocalDocker",
    "Verifier",
    "allowed_workers",
    "cancel",
    "provider",
]


def provider(name: str, gh: GitHub) -> Verifier:
    if name == "local":
        return LocalDocker()
    return CloudflareBuilds() if name == "cloudflare-builds" else GitHubActions(gh)


def cancel(gh: GitHub, repo: str, branch: str) -> None:
    """Stops the branch's runs at every CI the worker uses, without needing the config."""
    GitHubActions(gh).cancel(repo, branch)
    if allowed_workers():
        CloudflareBuilds().cancel(repo, branch)
