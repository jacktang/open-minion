"""Turns a GitHub Actions run into check results. The only module that knows about Actions."""

from .github import GitHub
from .models import Check, VerifyResult

LOG_TAIL_CHARS = 20_000


def evaluate(required: list[str], jobs: list[dict]) -> list[Check]:
    checks = []
    for name in required:
        found = [s["conclusion"] for j in jobs for s in j.get("steps", []) if s["name"] == name]
        if any(c in ("failure", "timed_out", "cancelled") for c in found):
            status = "FAIL"
        elif found and all(c == "success" for c in found):
            status = "PASS"
        else:
            status = "NOT_RUN"
        checks.append(Check(step=name, status=status))
    return checks


def poll(
    gh: GitHub, repo: str, workflow: str, required: list[str], sha: str, branch: str
) -> VerifyResult:
    runs = [r for r in gh.runs(repo, workflow, sha, branch) if r["head_sha"] == sha]
    if not runs:
        return VerifyResult(state="pending")
    run = max(runs, key=lambda r: r["id"])
    base = {"run_id": run["id"], "run_url": run["html_url"]}
    if run["status"] != "completed":
        return VerifyResult(state="pending", **base)
    conclusion = run["conclusion"]
    if conclusion in ("startup_failure", "stale", "action_required"):
        return VerifyResult(state="infrastructure", log_tail=str(conclusion), **base)
    jobs = gh.jobs(repo, run["id"])
    checks = evaluate(required, jobs)
    # A job that hits `timeout-minutes` ends "cancelled". If a required step was running,
    # that is a failed check (often a hung test) which a repair can address.
    if conclusion == "cancelled" and not any(c.status == "FAIL" for c in checks):
        return VerifyResult(state="infrastructure", log_tail=str(conclusion), **base)
    if conclusion == "success" and all(c.status == "PASS" for c in checks):
        return VerifyResult(state="passed", checks=checks, **base)
    logs = [
        gh.job_log(repo, j["id"]) for j in jobs if j["conclusion"] not in ("success", "skipped")
    ]
    if not logs:
        missing = ", ".join(c.step for c in checks if c.status != "PASS") or "unknown"
        logs = [f"The run ended '{conclusion}'. Required steps not passed: {missing}."]
    tail = "\n".join(logs)[-LOG_TAIL_CHARS:]
    return VerifyResult(state="failed", checks=checks, log_tail=tail, **base)
