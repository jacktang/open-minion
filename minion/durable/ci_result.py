"""What CI says about one commit. A failure counts after one rerun, for flaky tests."""

from collections.abc import Callable
from dataclasses import dataclass

import httpx

from ..ci.github_actions import evaluate

# Cancelled, usually by the next push: its running steps say nothing about the change.
NO_VERDICT = ("cancelled", "startup_failure", "stale", "action_required")


@dataclass
class Result:
    value: list[str] | str  # the failed steps ([] passed), or "pending" or "none"
    url: str = ""  # of a failing run
    rerunning: bool = False


def of(
    gh, repo: str, workflow: str, steps: list[str], sha: str, ours: Callable[[dict], bool]
) -> Result:
    runs = [r for r in gh.sha_runs(repo, workflow, sha) if ours(r)]
    if not runs:
        return Result("none")
    run = max(runs, key=lambda r: r["id"])
    if run["status"] != "completed":
        return Result("pending")
    conclusion = run["conclusion"]
    if conclusion in NO_VERDICT:
        return Result("none")
    checks = evaluate(steps, gh.jobs(repo, run["id"]))
    if conclusion == "success":
        # A step that did not run is a wrong name in factory.yaml, not a broken change.
        return Result([] if all(c.status == "PASS" for c in checks) else "none")
    if run.get("run_attempt", 1) < 2:
        try:
            gh.rerun_failed(repo, run["id"])
            return Result("pending", rerunning=True)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (403, 409, 422):
                raise
    failed = [c.step for c in checks if c.status == "FAIL"]
    return Result(failed or ["(the run)"], url=run["html_url"])
