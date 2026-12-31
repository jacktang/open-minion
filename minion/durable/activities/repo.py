"""The task's checkout: prepare it, commit, restore, and clean up."""

import shutil
from pathlib import Path

from temporalio import activity
from temporalio.exceptions import ApplicationError

from ... import ci
from ...factory import config, team
from ...schema import Commit, Diff, Prepared, TaskInput
from ...scm import checkout
from .common import blocking, github, repo_url, task_dir, team_fetcher

DIFF_CHARS = 60_000


@activity.defn
@blocking
def prepare(task: TaskInput) -> Prepared:
    gh = github()
    issue = gh.issue(task.repo, task.issue)
    if "pull_request" in issue:
        raise ApplicationError("that is a pull request", type="Blocked", non_retryable=True)
    default = gh.default_branch(task.repo)
    base_sha = gh.branch_sha(task.repo, default)
    branch = f"minion/{task.task_id}"
    path = task_dir(task.task_id)
    shutil.rmtree(path, ignore_errors=True)
    checkout.clone(repo_url(task.repo), path, base_sha, branch, gh.token(task.repo))
    repo_config = config.load(path, base_sha, default)
    if task.mode == "change" and (problem := ci.LocalDocker(repo_config.loops.inner).problem()):
        raise config.ConfigError(f"the inner loop cannot run: {problem}")
    if task.local:
        provider = ci.LocalDocker(repo_config.loops.inner)
    else:
        provider = ci.provider(repo_config.loops.pr.provider, gh)
    if problem := provider.preflight(path, base_sha, repo_config.loops.pr):
        raise config.ConfigError(f"{problem} on {default}")
    config.check_models(repo_config)
    rules, record = team.load(path, base_sha, repo_config, team_fetcher(gh))
    return Prepared(
        rules=rules,
        skills=record,
        title=issue["title"],
        body=issue.get("body") or "",
        guidance=team.guidance(path, base_sha, repo_config),
        default_branch=default,
        base_sha=base_sha,
        branch=branch,
        checkout=str(path),
        config=repo_config,
    )


@activity.defn
@blocking
def push_base(task: TaskInput, prepared: Prepared) -> None:
    token = github().token(task.repo)
    checkout.push(Path(prepared.checkout), prepared.base_sha, prepared.branch, token)


@activity.defn
@blocking
def commit_and_push(
    task: TaskInput,
    prepared: Prepared,
    message: str,
    only: list[str] | None,
    frozen: list[str] | None,
    allow_empty: bool,
    previous: str,
    push: bool,
) -> Commit:
    path = Path(prepared.checkout)
    made = checkout.commit(path, prepared.base_sha, message, only, frozen, allow_empty, previous)
    # The instructions file feeds every later task, whatever it is called.
    instructions = prepared.config.instructions
    if instructions in made.changed and instructions not in made.flagged:
        made.flagged = sorted([*made.flagged, instructions])
    if push:
        checkout.push(path, made.sha, prepared.branch, github().token(task.repo))
    return made


@activity.defn
@blocking
def push_commit(task: TaskInput, prepared: Prepared, sha: str) -> None:
    token = github().token(task.repo)
    checkout.push(Path(prepared.checkout), sha, prepared.branch, token)


@activity.defn
@blocking
def reset_checkout(prepared: Prepared, sha: str) -> None:
    """Drops what an agent wrote but did not finish. `sha` is the last commit."""
    checkout.restore(Path(prepared.checkout), sha, "Restore the last commit")


@activity.defn
@blocking
def restore_and_push(task: TaskInput, prepared: Prepared, good_sha: str, message: str) -> str:
    path = Path(prepared.checkout)
    sha = checkout.restore(path, good_sha, message)
    checkout.push(path, sha, prepared.branch, github().token(task.repo))
    return sha


@activity.defn
@blocking
def read_diff(prepared: Prepared, sha: str) -> Diff:
    text = checkout.diff(Path(prepared.checkout), prepared.base_sha, sha)
    return Diff(text=text[:DIFF_CHARS], truncated=len(text) > DIFF_CHARS)


@activity.defn
def cleanup(task: TaskInput, keep_branch: bool) -> None:
    path = task_dir(task.task_id)
    branch = f"minion/{task.task_id}"
    gh = github()
    ci.LocalDocker().cancel(task.repo, branch)
    if not keep_branch and (path / ".git").exists():
        ci.cancel(gh, task.repo, branch)
        checkout.delete_remote_branch(path, branch, gh.token(task.repo))
    # Only after the remote is clean: a retry needs the checkout.
    shutil.rmtree(path, ignore_errors=True)
