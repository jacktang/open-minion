"""Waits for the checks of a commit, or cancels them."""

from pathlib import Path

from temporalio import activity

from ... import ci
from ...schema import AddressInput, Prepared, TaskInput, VerifyResult
from .common import blocking, github, provider_name


@activity.defn
@blocking
def poll_checks(task: TaskInput, prepared: Prepared, sha: str) -> VerifyResult:
    wanted = prepared.config.loops.pr
    provider = ci.provider(provider_name(task, prepared.config), github())
    args = (Path(prepared.checkout), task.repo, sha, prepared.branch, wanted)
    if task.local:
        return ci.LocalDocker(prepared.config.loops.inner, activity.heartbeat).poll(*args)
    return provider.poll(*args)


@activity.defn
@blocking
def run_inner_checks(prepared: Prepared, sha: str) -> VerifyResult:
    """The inner loop's steps on a commit that need not have been pushed."""
    inner = prepared.config.loops.inner
    runner = ci.LocalDocker(inner, activity.heartbeat)
    return runner.run(Path(prepared.checkout), sha, prepared.branch, inner.steps)


@activity.defn
def cancel_checks(task: AddressInput, branch: str) -> None:
    ci.LocalDocker().cancel(task.repo, branch)
    if not task.local:
        ci.cancel(github(), task.repo, branch)
