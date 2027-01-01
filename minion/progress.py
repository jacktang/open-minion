"""A task's events as a timeline: what ran, how it ended, and how long it took. No I/O."""

import json
from dataclasses import dataclass, field
from datetime import datetime

# The state that opens each phase outside the loops. Inside a loop, a state says what it is doing.
PHASES = {
    "PREPARING": "prepare",
    "BASELINE": "baseline",
    "PLANNING": "plan",
    "AWAITING_APPROVAL": "plan approval",
    "EXECUTING": "code",
    "VERIFYING": "checks",  # `address` checks outside a loop
    "PUBLISHING": "publish",
}
# The steps inside a loop, by the state that starts each one.
STEPS = {
    "CHECKING": "checks",
    "VERIFYING": "CI",
    "AUTO_FIXING": "auto-fix",
    "REVIEWING": "review",
    "TESTING": "write tests",
}
ENDED = {"COMPLETED", "REJECTED", "EXPIRED", "BLOCKED", "FAILED", "CANCELLED"}

# What an issue's task still has ahead of it, in order.
AHEAD = {
    "change": ["prepare", "baseline", "plan", "code", "inner loop", "pr loop", "review loop"]
    + ["publish", "approval loop"],
    "investigate": ["prepare", "baseline", "plan"],
}


@dataclass
class Step:
    name: str
    started: datetime
    ended: datetime | None = None
    attempt: int | None = None  # of the checks it ran


@dataclass
class Phase:
    name: str
    started: datetime
    ended: datetime | None = None
    result: str = ""  # "" while it runs
    note: str = ""
    steps: list[Step] = field(default_factory=list)

    def step(self, name: str, ts: datetime, attempt: str | None = None) -> None:
        self.stop_step(ts)
        self.steps.append(Step(name, ts, attempt=int(attempt) if attempt else None))

    def stop_step(self, ts: datetime) -> None:
        if self.steps and self.steps[-1].ended is None:
            self.steps[-1].ended = ts


def phases(events: list[dict]) -> list[Phase]:
    """`events` are rows of the events table in `seq` order."""
    found: list[Phase] = []
    current: Phase | None = None
    loop: Phase | None = None

    def close(ts: datetime, result: str) -> None:
        nonlocal current
        if current:
            current.stop_step(ts)
            current.ended, current.result, current = ts, result, None

    for e in events:
        kind, ts, detail = e["type"], e["ts"], json.loads(e["payload"])
        if kind == "LOOP_STARTED":
            close(ts, "done")
            loop = Phase(f"{detail['loop']} loop", ts)
            found.append(loop)
        elif kind == "LOOP_ENDED" and loop:
            if detail["loop"] == "approval":
                # Its own words ("merged", "expired") say more than its outcome.
                result, notes = loop.note or detail["outcome"], []
            else:
                rounds = detail.get("auto_fix_rounds") or 0
                result = detail["outcome"]
                notes = [f"{rounds} auto-fix round{'' if rounds == 1 else 's'}"] if rounds else []
                if result in ("failed", "skipped") and detail.get("detail"):
                    notes.append(detail["detail"])
            loop.stop_step(ts)
            loop.ended, loop.result, loop.note = ts, result, "; ".join(notes)
            loop = None
        elif kind == "APPROVAL" and loop:
            loop.note = detail["status"]
            loop.step(detail["status"], ts)
        elif loop and kind in STEPS:
            loop.note = kind
            loop.step(STEPS[kind], ts, detail.get("attempt"))
        elif kind in ENDED:
            result = "done" if kind == "COMPLETED" else kind.lower()
            if loop and loop.name != "approval loop":  # it ended before the loop could report
                loop.stop_step(ts)
                loop.ended, loop.result, loop.note, loop = ts, result, "", None
            elif not (loop or current or kind == "COMPLETED") and found:
                found[-1].result = result  # between phases
            close(ts, result)  # the approval loop outlives the task, and stays open
        elif kind == "APPROVED":
            close(ts, "done")
        elif kind in PHASES and not loop:
            if not (current and current.name == PHASES[kind]):
                close(ts, "done")
                current = Phase(PHASES[kind], ts)
                found.append(current)
            if kind == "VERIFYING":  # `address`, which has no loop around its checks
                current.step(STEPS[kind], ts, detail.get("attempt"))
        elif current and current.name == "checks" and kind in STEPS:
            current.step(STEPS[kind], ts)
    return found


def duration(seconds: float) -> str:
    seconds = max(0, round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def lines(
    events: list[dict], mode: str, now: datetime, checks: dict[int, str] | None = None
) -> list[str]:
    """The whole run, then each phase or loop, then the steps inside it.

    `now` is on the same clock as the events. `checks` is the results of each attempt.
    """
    if not events:
        return []
    left = dict(checks or {})
    found = phases(events)
    last = next((e for e in reversed(events) if e["type"] in ENDED), None)
    total = (last["ts"] if last else now) - events[0]["ts"]

    def took(started: datetime, ended: datetime | None) -> str:
        return duration(((ended or now) - started).total_seconds())

    rows: list[tuple[str, str, str, str]] = []  # indented name, result, duration, note
    for p in found:
        result = p.result or "running"
        note = p.note
        if not p.result and p.name == "approval loop":
            result, note = p.note or "running", ""
        if not p.result and p.name == "plan approval":
            result = "waiting"
        rows.append((f"  {p.name}", result, took(p.started, p.ended), note))
        if p.name == "baseline" and 0 in left:
            rows.append(("    CI", "", "", left.pop(0)))
        for s in p.steps:
            rows.append((f"    {s.name}", "", took(s.started, s.ended), left.pop(s.attempt, "")))
    ahead = AHEAD.get(mode, [])
    seen = [ahead.index(p.name) for p in found if p.name in ahead]
    if not last and seen:
        rows += [(f"  {name}", "pending", "", "") for name in ahead[max(seen) + 1 :]]
    wide = max((len(r[1]) for r in rows), default=0)
    out = [f"elapsed: {duration(total.total_seconds())}", "progress:"]
    out += [
        f"{name:<16} {result:<{wide}}  {length:<7}  {note}".rstrip()
        for name, result, length, note in rows
    ]
    if left:  # from a task recorded before steps carried their attempt
        out.append("checks:")
        out += [f"  attempt {n}: {text}" for n, text in sorted(left.items())]
    return out
