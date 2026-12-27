"""All I/O of the workflow. Each activity is safe to retry."""

import shutil
from functools import wraps
from pathlib import Path

import httpx
from temporalio import activity
from temporalio.exceptions import ApplicationError

from . import checkout, config, settings, verify
from .github import GitHub
from .models import Commit, Prepared, TaskInput, VerifyResult
from .store import Store

GUIDANCE_CHARS = 20_000


def _settings():
    return settings.load()


def _store() -> Store:
    return Store(_settings().db_path)


def _github() -> GitHub:
    return GitHub(_settings().github_api)


def _dir(task_id: str) -> Path:
    return _settings().checkouts / task_id


def _url(repo: str) -> str:
    return f"{_settings().git_base}/{repo}.git"


def blocking(fn):
    """Errors that a retry cannot fix are marked non-retryable."""

    @wraps(fn)
    def wrapper(*args):
        try:
            return fn(*args)
        except (config.ConfigError, checkout.ForbiddenChange, checkout.NoChanges) as exc:
            raise ApplicationError(str(exc), type="Blocked", non_retryable=True) from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403, 404, 422) and "rate limit" not in exc.response.text.lower():
                message = f"GitHub returned {status} for {exc.request.url.path}"
                raise ApplicationError(message, type="Blocked", non_retryable=True) from exc
            raise

    return wrapper


@activity.defn
def record_task(task: TaskInput, workflow_id: str) -> None:
    _store().create_task(
        task.task_id, workflow_id, task.repo, task.issue_url, task.mode, task.created_by
    )


@activity.defn
def record_state(task_id: str, seq: int, state: str, actor: str, detail: dict) -> None:
    store = _store()
    fields = {"state": state}
    for key in ("reason", "pr_url", "base_sha"):
        if key in detail:
            fields[key] = detail[key]
    store.update_task(task_id, **fields)
    store.event(task_id, seq, state, actor, detail)


@activity.defn
def record_event(task_id: str, seq: int, type: str, actor: str, detail: dict) -> None:
    _store().event(task_id, seq, type, actor, detail)


@activity.defn
@blocking
def prepare(task: TaskInput) -> Prepared:
    gh = _github()
    issue = gh.issue(task.repo, task.issue)
    if "pull_request" in issue:
        raise ApplicationError("that is a pull request", type="Blocked", non_retryable=True)
    default = gh.default_branch(task.repo)
    base_sha = gh.branch_sha(task.repo, default)
    branch = f"minion/{task.task_id}"
    path = _dir(task.task_id)
    shutil.rmtree(path, ignore_errors=True)
    checkout.clone(_url(task.repo), path, base_sha, branch, gh.token(task.repo))
    text = checkout.read_at(path, base_sha, config.CONFIG_PATH)
    if text is None:
        raise config.ConfigError(f"{config.CONFIG_PATH} is missing on {default}")
    repo_config = config.parse(text)
    provider = verify.provider(repo_config.verify.provider, gh)
    if problem := provider.preflight(path, base_sha, repo_config.verify):
        raise config.ConfigError(f"{problem} on {default}")
    guidance = checkout.read_at(path, base_sha, "AGENTS.md") or ""
    return Prepared(
        title=issue["title"],
        body=issue.get("body") or "",
        guidance=guidance[:GUIDANCE_CHARS],
        default_branch=default,
        base_sha=base_sha,
        branch=branch,
        checkout=str(path),
        config=repo_config,
    )


@activity.defn
@blocking
def push_base(task: TaskInput, prepared: Prepared) -> None:
    token = _github().token(task.repo)
    checkout.push(Path(prepared.checkout), prepared.base_sha, prepared.branch, token)


@activity.defn
@blocking
def commit_and_push(task: TaskInput, prepared: Prepared, message: str) -> Commit:
    path = Path(prepared.checkout)
    made = checkout.commit(path, prepared.base_sha, message)
    checkout.push(path, made.sha, prepared.branch, _github().token(task.repo))
    return made


@activity.defn
@blocking
def poll_checks(task: TaskInput, prepared: Prepared, sha: str) -> VerifyResult:
    wanted = prepared.config.verify
    provider = verify.provider(wanted.provider, _github())
    return provider.poll(task.repo, sha, prepared.branch, wanted)


@activity.defn
def record_checks(task_id: str, attempt: int, sha: str, result: VerifyResult) -> None:
    log_path = None
    if result.log_tail:
        log_path = save_artifact(task_id, f"checks-{attempt}.log", result.log_tail)
    store = _store()
    for c in result.checks:
        store.check(task_id, attempt, c.step, c.status, sha, result.run_url, log_path)


@activity.defn
def record_usage(
    task_id: str, run: str, input_tokens: int, output_tokens: int, cost: float | None
) -> None:
    _store().usage(task_id, run, _settings().model, input_tokens, output_tokens, cost)


@activity.defn
def save_artifact(task_id: str, name: str, text: str) -> str:
    path = _settings().artifacts / task_id / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)


@activity.defn
@blocking
def publish(task: TaskInput, prepared: Prepared, title: str, body: str) -> str:
    return _github().open_draft_pr(task.repo, prepared.branch, prepared.default_branch, title, body)


@activity.defn
def cleanup(task: TaskInput, keep_branch: bool) -> None:
    path = _dir(task.task_id)
    branch = f"minion/{task.task_id}"
    gh = _github()
    if not keep_branch and (path / ".git").exists():
        # Only one provider exists, so this also holds when `prepare` failed early.
        verify.provider("github-actions", gh).cancel(task.repo, branch)
        checkout.delete_remote_branch(path, branch, gh.token(task.repo))
    # Only after the remote is clean: a retry needs the checkout.
    shutil.rmtree(path, ignore_errors=True)


ALL = [
    record_task,
    record_state,
    record_event,
    prepare,
    push_base,
    commit_and_push,
    poll_checks,
    record_checks,
    record_usage,
    save_artifact,
    publish,
    cleanup,
]
