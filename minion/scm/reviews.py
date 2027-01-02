"""What the people on a pull request have decided."""

from ..schema import Approval
from .github import GitHub


def decisions(gh: GitHub, repo: str, number: int, head: str, until: str | None):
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
