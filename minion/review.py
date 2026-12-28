"""Pure rules for review findings and test paths. No I/O, so it is safe in workflow code."""

import re
from fnmatch import fnmatchcase

from .models import Finding, ReviewFinding

MAX_FINDINGS = 10
ORDER = {"high": 0, "medium": 1, "low": 2}
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def changed_lines(diff: str) -> dict[str, set[int]]:
    """For each file, the line numbers in its new version that the diff added or changed."""
    lines: dict[str, set[int]] = {}
    path, number = None, 0
    in_hunk = False
    for text in diff.split("\n"):
        if text.startswith("diff --git "):
            path, in_hunk = None, False
        elif not in_hunk and text.startswith("+++ "):
            name = text[4:].rstrip("\t")
            path = name[2:] if name.startswith("b/") else None
        elif found := _HUNK.match(text):
            number, in_hunk = int(found[1]), True
        elif in_hunk and path:
            if text.startswith("+"):
                lines.setdefault(path, set()).add(number)
                number += 1
            elif text.startswith(" "):
                number += 1
    return lines


def select(
    found: list[tuple[str, Finding]], changed: dict[str, set[int]], sha: str
) -> list[ReviewFinding]:
    """Keeps findings on changed lines, one per line, the most severe first."""
    best: dict[tuple[str, int], ReviewFinding] = {}
    for source, f in found:
        if f.line not in changed.get(f.path, ()):
            continue
        item = ReviewFinding(**f.model_dump(), source=source, sha=sha)
        key = (f.path, f.line)
        if key not in best or ORDER[item.severity] < ORDER[best[key].severity]:
            best[key] = item
    ranked = sorted(best.values(), key=lambda f: (ORDER[f.severity], f.path, f.line))
    return ranked[:MAX_FINDINGS]


def skill_summary(text: str) -> str:
    """What a skill is for: its front-matter `description`, or else its first line."""
    lines = text.strip().splitlines()
    if lines and lines[0].strip() == "---":
        for number, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                lines = lines[number + 1 :]
                break
            key, _, value = line.partition(":")
            if key.strip() == "description" and value.strip():
                return value.strip().strip("\"'")[:200]
    first = next((line for line in lines if line.strip()), "")
    return first.lstrip("# ").strip()[:200]


def is_test(path: str, patterns: list[str]) -> bool:
    """A pattern with a slash matches the whole path, otherwise the file name."""
    name = path.rsplit("/", 1)[-1]
    return any(fnmatchcase(path if "/" in p else name, p) for p in patterns)
