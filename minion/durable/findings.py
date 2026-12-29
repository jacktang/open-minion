"""Pure rules for review findings. No I/O, so it is safe in workflow code."""

from ..schema import Finding, ReviewFinding

MAX_FINDINGS = 10


ORDER = {"high": 0, "medium": 1, "low": 2}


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
