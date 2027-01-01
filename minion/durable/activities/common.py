"""What the activities share."""

import logging
from functools import wraps
from pathlib import Path

import httpx
from temporalio import activity
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory

from ... import ci, settings
from ...factory import config
from ...schema import RepoConfig, TaskInput, TeamRepo
from ...scm import checkout
from ...scm.github import GitHub
from ...store import Store


def load_settings():
    return settings.load()


def open_store() -> Store:
    return Store(load_settings().db_path)


def github() -> GitHub:
    return GitHub(load_settings().github_api)


def task_dir(task_id: str) -> Path:
    return load_settings().checkouts / task_id


def repo_url(repo: str) -> str:
    return f"{load_settings().git_base}/{repo}.git"


def team_fetcher(gh: GitHub):
    """Clones a team repository with the worker's access to that repository."""

    def fetch(source: TeamRepo, dest: Path) -> str:
        try:
            token = gh.token(source.repo)
            return checkout.clone_at(repo_url(source.repo), dest, source.ref, token)
        except checkout.CheckoutError as exc:
            # A network error is worth another try. A missing repository or ref is not.
            permanent = ("not found", "does not exist", "Authentication failed", "single revision")
            if any(reason in str(exc) for reason in permanent):
                raise config.ConfigError(f"cannot read {source.repo}@{source.ref}: {exc}") from exc
            raise

    return fetch


def blocked(message: str) -> ApplicationError:
    """Something a person must change. Expected, so one line in the log and no traceback."""
    task = f" ({activity.info().workflow_id})" if activity.in_activity() else ""
    logging.warning("blocked%s: %s", task, message)
    return ApplicationError(
        message, type="Blocked", non_retryable=True, category=ApplicationErrorCategory.BENIGN
    )


def blocking(fn):
    """Errors that a retry cannot fix are marked non-retryable."""

    @wraps(fn)
    def wrapper(*args):
        try:
            return fn(*args)
        except (
            ci.CloudflareError,
            config.ConfigError,
            checkout.ForbiddenChange,
            checkout.NoChanges,
            checkout.PushRefused,
        ) as exc:
            raise blocked(str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403, 404, 422) and "rate limit" not in exc.response.text.lower():
                message = f"GitHub returned {status} for {exc.request.url.path}"
                raise blocked(message) from exc
            raise

    return wrapper


def provider_name(task: TaskInput, repo_config: RepoConfig) -> str:
    """`--local` is chosen by the person starting the task, never by the repository."""
    return "local" if task.local else repo_config.loops.pr.provider
