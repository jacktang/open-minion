"""A draft pull request that reverts one that broke the default branch. Nothing is merged."""

import tempfile
from pathlib import Path

from ..schema import MainState, Suspect
from . import checkout, pr_text
from .paths import forbidden

_AUTHOR = ("-c", "user.name=Open Minion", "-c", "user.email=open-minion@users.noreply.github.com")


class CannotRevert(RuntimeError):
    pass


def open_revert(gh, url: str, token: str | None, state: MainState, culprit: Suspect) -> str:
    """The URL of the draft PR. Safe to retry."""
    repo, branch = state.repo, f"minion/revert-{culprit.pr}-{culprit.sha[:7]}"
    if existing := gh.find_pr(repo, branch):
        return existing["html_url"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "repo"
        checkout.clone(url, path, state.head, branch, token)
        for sha in culprit.shas:  # newest first
            parents = checkout.git(path, "rev-list", "--parents", "-n", "1", sha).split()[1:]
            mainline = ["-m", "1"] if len(parents) > 1 else []
            try:
                checkout.git(path, *_AUTHOR, "revert", "--no-edit", *mainline, sha)
            except checkout.CheckoutError as exc:
                raise CannotRevert("the revert does not apply cleanly") from exc
        changed = checkout.git(path, "diff", "--name-only", "--no-renames", "-z", state.head)
        if any(forbidden(p) for p in changed.split("\0") if p):
            raise CannotRevert("it changed .github/ or .minion/")
        checkout.delete_remote_branch(path, branch, token)  # left by a try that stopped
        checkout.push(path, checkout.head(path), branch, token)
    title = f"Revert #{culprit.pr}: {culprit.title}"[:200]
    body = (
        f"Reverts #{culprit.pr}, after which {', '.join(pr_text.code(s) for s in state.steps)}"
        f" failed on {state.branch}.\n\n{state.run_url}\n\n"
        "Opened by Open Minion. A person decides whether to merge it."
    )
    return gh.open_draft_pr(repo, branch, state.branch, title, body)
