"""Text of the pull request. Agent-written text must not mention people or close issues."""

import re

from ..schema import Change, Commit, Plan, ReviewFinding, Spend, TaskInput, VerifyResult

_CLOSING = re.compile(
    r"(?i)\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?)(\s*:?\s+)(?=\S*(?:#\d|/issues/\d|\bGH-\d))"
)


def quiet(text: str) -> str:
    text = text.replace("@", "@\u200b").replace("<!--", "<!\u200b--")
    return _CLOSING.sub(lambda m: f"{m[1]}{m[2]}issue ", text)


def code(path: str) -> str:
    """A path the agent chose, safe inside an inline code span."""
    return "`" + " ".join(path.replace("`", "'").split()) + "`"


def title(change: Change) -> str:
    return quiet(" ".join(change.title.split()))[:200] or "Open Minion change"


def comment(task: TaskInput, number: int, f: ReviewFinding) -> str:
    source = "team rule" if f.source == "team-rules" else "general review"
    lines = [f"**{f.severity.upper()}** · {quiet(' '.join(f.title.split()))} ({source})", ""]
    lines.append(quiet(f.detail))
    if f.outcome == "fixed":
        lines += ["", f"Fixed in {f.fixed_in}."]
    return "\n".join([*lines, "", f"<!-- open-minion-finding:{task.task_id}:{number} -->"])


def cost(ledger: list[Spend], spent_before: float, issue_usd: float) -> str:
    """This task's model cost. A copy for readers: the ledger on the worker is the record."""
    rows: dict[tuple[str, str, str], float | None] = {}
    for s in ledger:
        key = (s.loop or "-", s.role, s.model)
        old = rows.get(key, 0.0)
        rows[key] = None if old is None or s.cost_usd is None else old + s.cost_usd
    total = sum(s.cost_usd or 0 for s in ledger)
    lines = ["## Cost", "", "| Loop | Agent | Model | USD |", "|---|---|---|---|"]
    for (loop, role, model), usd in rows.items():
        lines.append(
            f"| {loop} | {role} | {code(model)} | {'?' if usd is None else f'{usd:.4f}'} |"
        )
    lines += [f"| **Total** | | | {total:.4f} |", ""]
    lines.append(f"All runs on this issue: ${spent_before + total:.4f} of ${issue_usd:g}")
    return "\n".join(lines)


def body(
    task: TaskInput,
    change: Change,
    plan: Plan,
    made: Commit,
    result: VerifyResult,
    notes: list[str] | None = None,
) -> str:
    lines = []
    if made.flagged:
        lines += ["> [!WARNING]", "> Review these first: tests, build or agent settings changed."]
        lines += [f"> - {code(p)}" for p in made.flagged] + [""]
    lines += [quiet(change.summary), "", f"Refs #{task.issue}", "", "## Checks", ""]
    lines += ["| Step | Result |", "|---|---|"]
    lines += [f"| {c.step} | {c.status} |" for c in result.checks]
    lines += ["", f"Run: {result.run_url}", f"Commit: {made.sha}", ""]
    if notes:
        lines += ["## Notes", ""] + [f"- {quiet(n)}" for n in notes] + [""]
    lines += ["## Risks", ""]
    lines += [f"- {quiet(r)}" for r in (change.risks or plan.risks)] or ["- None reported"]
    lines += ["", f"Task `{task.task_id}` by Open Minion. A person must review before merging."]
    return "\n".join(lines)
