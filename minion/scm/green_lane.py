"""Which commits are low risk. Fixed rules, no model, no I/O."""

from ..schema import GreenLane
from .paths import flagged, forbidden, matches


def reasons(
    rules: GreenLane,
    files: list[dict],
    complete: bool,
    ci: str,
    reviewed: bool,
    instructions: str,
) -> list[str]:
    """Why a commit needs a person. Empty means it is in the green lane.

    `files` is GitHub's list of the pull request's files, and `complete` says it has them all.
    """
    if not rules.paths:
        return ["no paths are enrolled"]
    names = [n for f in files for n in (f["filename"], f.get("previous_filename")) if n]
    found = []
    if not complete:
        found.append("the pull request has too many files to check")
    if outside := [n for n in names if not matches(n, rules.paths)]:
        found.append(f"files outside the enrolled paths: {', '.join(outside[:5])}")
    if risky := [n for n in names if flagged(n) or forbidden(n) or n == instructions]:
        found.append(f"tests, build or agent settings changed: {', '.join(risky[:5])}")
    lines = sum(f.get("additions", 0) + f.get("deletions", 0) for f in files)
    if lines > rules.max_lines:
        found.append(f"{lines} lines changed, more than {rules.max_lines}")
    if ci != "passed":
        found.append(f"CI is {ci} on this commit")
    if not reviewed:
        found.append("review did not cover this commit, or left a finding open")
    return found
