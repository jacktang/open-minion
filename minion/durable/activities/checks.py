"""Waits for the checks of a commit, or cancels them."""

from pathlib import Path

from temporalio import activity

from ... import ci
from ...schema import AddressInput, Prepared, TaskInput, VerifyResult
from .common import blocking, github, provider_name


@activity.defn
@blocking
def poll_checks(task: TaskInput, prepared: Prepared, sha: str) -> VerifyResult:
    wanted = prepared.config.verify
    provider = ci.provider(provider_name(task, prepared.config), github())
    args = (Path(prepared.checkout), task.repo, sha, prepared.branch, wanted)
    if task.local:
        return ci.LocalDocker(beat=activity.heartbeat).poll(*args)
    return provider.poll(*args)


@activity.defn
def cancel_checks(task: AddressInput, branch: str) -> None:
    if task.local:
        ci.provider("local", github()).cancel(task.repo, branch)
    else:
        ci.cancel(github(), task.repo, branch)
