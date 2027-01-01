"""Reads a pull request for the approval loop. It approves and merges nothing."""

import logging
from pathlib import Path

import httpx
from temporalio import activity

from ... import ci
from ...schema import Approval, ApprovalInput, Observation
from ...scm import green_lane, pr_text
from ...scm.github import GitHub
from .common import blocking, github, provider_name


def _decisions(gh: GitHub, repo: str, number: int, head: str, until: str | None):
    """Approvals of `head`, and who asks for changes: each writer's latest verdict."""
    latest: dict[str, dict] = {}
    for r in gh.pages(repo, f"/pulls/{number}/reviews"):
        user = r.get("user") or {}
        late = until and (r.get("submitted_at") or "") > until
        if r.get("state") == "COMMENTED" or user.get("type") == "Bot" or late:
            continue
        latest[user.get("login", "")] = r
    writers = {name: r for name, r in latest.items() if name and gh.can_write(repo, name)}
    approvals = [
        Approval(user=name, at=r.get("submitted_at") or "")
        for name, r in writers.items()
        if r["state"] == "APPROVED" and r.get("commit_id") == head
    ]
    wanted = [name for name, r in writers.items() if r["state"] == "CHANGES_REQUESTED"]
    return approvals, wanted


def _ci(gh: GitHub, watch: ApprovalInput, branch: str, head: str) -> str:
    if head == watch.made_sha:
        return "passed"  # the task verified it
    if watch.task.local:
        return "unknown"  # nothing checks a person's commits
    provider = ci.provider(provider_name(watch.task, watch.prepared.config), gh)
    try:
        args = (Path("."), watch.task.repo, head, branch, watch.prepared.config.loops.pr)
        state = provider.poll(*args).state
    except (httpx.HTTPError, ci.CloudflareError) as exc:
        logging.warning("could not read the checks of %s: %s", head, exc)
        return "unknown"
    return state if state in ("passed", "failed", "pending") else "unknown"


def _say(gh: GitHub, watch: ApprovalInput, number: int, seen: Observation) -> None:
    """One comment per commit with its label. Safe to retry: the marker identifies it."""
    marker = f"<!-- open-minion-green-lane:{watch.task.task_id}:{seen.head_sha} -->"
    path = f"/issues/{number}/comments"
    if any(marker in (c.get("body") or "") for c in gh.pages(watch.task.repo, path)):
        return
    if seen.green_lane:
        text = f"**Green lane** ({seen.head_sha[:7]}): low risk. A person still decides."
    else:
        listed = "\n".join(f"- {pr_text.quiet(r)}" for r in seen.reasons)
        text = f"**Needs a person** ({seen.head_sha[:7]}):\n{listed}"
    gh.post(watch.task.repo, path, {"body": f"{text}\n\n{marker}"})


@activity.defn
@blocking
def observe_pr(watch: ApprovalInput) -> Observation:
    gh = github()
    repo = watch.task.repo
    number = int(watch.pr_url.rstrip("/").split("/")[-1])
    pull = gh.pull(repo, number)
    head = pull["head"]["sha"]
    merged = bool(pull.get("merged_at"))
    state = "merged" if merged else "closed" if pull["state"] == "closed" else "open"
    approvals, wanted = _decisions(gh, repo, number, head, pull.get("merged_at"))
    seen = Observation(state=state, head_sha=head, approvals=approvals, changes_requested_by=wanted)
    if merged:
        seen.merged_by = (pull.get("merged_by") or {}).get("login", "")
    elif state == "closed":
        seen.closed_by = (gh.issue(repo, number).get("closed_by") or {}).get("login", "")
    before = watch.seen
    if state != "open":
        # The label is of the commit as it was last checked, while the PR was open.
        if before and before.head_sha == head:
            seen.ci, seen.green_lane, seen.reasons = before.ci, before.green_lane, before.reasons
        return seen
    config = watch.prepared.config
    rules = config.loops.approval.green_lane
    seen.ci = _ci(gh, watch, pull["head"]["ref"], head)
    files = gh.pages(repo, f"/pulls/{number}/files") if rules.paths else []
    seen.reasons = green_lane.reasons(
        rules,
        files,
        len(files) >= pull.get("changed_files", 0),
        seen.ci,
        head == watch.reviewed_sha,
        config.instructions,
    )
    seen.green_lane = not seen.reasons
    # Not while CI runs: the comment is written once.
    if rules.paths and seen.ci != "pending":
        _say(gh, watch, number, seen)
    return seen
