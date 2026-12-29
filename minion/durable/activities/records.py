"""Writes to the task records and artifacts."""

from temporalio import activity

from ...schema import ReviewFinding, TaskInput, VerifyResult
from .common import load_settings, open_store


@activity.defn
def record_task(task: TaskInput, workflow_id: str) -> None:
    open_store().create_task(
        task.task_id, workflow_id, task.repo, task.issue_url, task.mode, task.created_by
    )


@activity.defn
def record_state(task_id: str, seq: int, state: str, actor: str, detail: dict) -> None:
    records = open_store()
    fields = {"state": state}
    for key in ("reason", "pr_url", "base_sha"):
        if key in detail:
            fields[key] = detail[key]
    records.update_task(task_id, **fields)
    records.event(task_id, seq, state, actor, detail)


@activity.defn
def record_event(task_id: str, seq: int, type: str, actor: str, detail: dict) -> None:
    open_store().event(task_id, seq, type, actor, detail)


@activity.defn
def record_findings(task_id: str, round: int, findings: list[ReviewFinding]) -> None:
    records = open_store()
    for seq, f in enumerate(findings):
        records.finding(task_id, round, seq, f)


@activity.defn
def record_checks(task_id: str, attempt: int, sha: str, result: VerifyResult) -> None:
    log_path = None
    if result.log_tail:
        log_path = save_artifact(task_id, f"checks-{attempt}.log", result.log_tail)
    records = open_store()
    for c in result.checks:
        records.check(task_id, attempt, c.step, c.status, sha, result.run_url, log_path)


@activity.defn
def record_usage(
    task_id: str, run: str, model: str, input_tokens: int, output_tokens: int, cost: float | None
) -> None:
    """`model` is from the repository's config, or "" for the worker's own setting."""
    if not model:
        settings_ = load_settings()
        model = settings_.review_model if run.endswith("minion_reviewer") else settings_.model
    open_store().usage(task_id, run, model, input_tokens, output_tokens, cost)


@activity.defn
def save_artifact(task_id: str, name: str, text: str) -> str:
    path = load_settings().artifacts / task_id / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)
