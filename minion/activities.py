"""All I/O of the workflow. Each activity is safe to retry."""

import os
import re
import shutil
from functools import wraps
from pathlib import Path

import httpx
from temporalio import activity
from temporalio.exceptions import ApplicationError

from . import checkout, config, modelspec, pr, review, settings, verify
from .github import GitHub
from .localrun import LocalDocker
from .models import (
    ROLES,
    AddressInput,
    Comment,
    Commit,
    Diff,
    Followup,
    Prepared,
    RepoConfig,
    ReviewFinding,
    TaskInput,
    VerifyResult,
)
from .store import Store

GUIDANCE_CHARS = 20_000
RULES_CHARS = 20_000
DIFF_CHARS = 60_000
COMMENT_CHARS = 4_000
MAX_COMMENTS = 30
REPLY_MARK = re.compile(r"<!-- open-minion-reply:(\d+) -->")


def _settings():
    return settings.load()


def _store() -> Store:
    return Store(_settings().db_path)


def _github() -> GitHub:
    return GitHub(_settings().github_api)


def _dir(task_id: str) -> Path:
    return _settings().checkouts / task_id


def _url(repo: str) -> str:
    return f"{_settings().git_base}/{repo}.git"


def blocking(fn):
    """Errors that a retry cannot fix are marked non-retryable."""

    @wraps(fn)
    def wrapper(*args):
        try:
            return fn(*args)
        except (
            config.ConfigError,
            checkout.ForbiddenChange,
            checkout.NoChanges,
            checkout.PushRefused,
        ) as exc:
            raise ApplicationError(str(exc), type="Blocked", non_retryable=True) from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403, 404, 422) and "rate limit" not in exc.response.text.lower():
                message = f"GitHub returned {status} for {exc.request.url.path}"
                raise ApplicationError(message, type="Blocked", non_retryable=True) from exc
            raise

    return wrapper


@activity.defn
def record_task(task: TaskInput, workflow_id: str) -> None:
    _store().create_task(
        task.task_id, workflow_id, task.repo, task.issue_url, task.mode, task.created_by
    )


@activity.defn
def record_state(task_id: str, seq: int, state: str, actor: str, detail: dict) -> None:
    store = _store()
    fields = {"state": state}
    for key in ("reason", "pr_url", "base_sha"):
        if key in detail:
            fields[key] = detail[key]
    store.update_task(task_id, **fields)
    store.event(task_id, seq, state, actor, detail)


@activity.defn
def record_event(task_id: str, seq: int, type: str, actor: str, detail: dict) -> None:
    _store().event(task_id, seq, type, actor, detail)


@activity.defn
@blocking
def prepare(task: TaskInput) -> Prepared:
    gh = _github()
    issue = gh.issue(task.repo, task.issue)
    if "pull_request" in issue:
        raise ApplicationError("that is a pull request", type="Blocked", non_retryable=True)
    default = gh.default_branch(task.repo)
    base_sha = gh.branch_sha(task.repo, default)
    branch = f"minion/{task.task_id}"
    path = _dir(task.task_id)
    shutil.rmtree(path, ignore_errors=True)
    checkout.clone(_url(task.repo), path, base_sha, branch, gh.token(task.repo))
    repo_config = config.load(path, base_sha, default)
    provider = verify.provider(_provider_name(task, repo_config), gh)
    if problem := provider.preflight(path, base_sha, repo_config.verify):
        raise config.ConfigError(f"{problem} on {default}")
    _check_models(repo_config)
    rules, skills = _team_files(path, base_sha, repo_config)
    return Prepared(
        rules=rules,
        skills=skills,
        title=issue["title"],
        body=issue.get("body") or "",
        guidance=_guidance(path, base_sha, repo_config),
        default_branch=default,
        base_sha=base_sha,
        branch=branch,
        checkout=str(path),
        config=repo_config,
    )


def _provider_name(task: TaskInput, repo_config: RepoConfig) -> str:
    """`--local` is chosen by the person starting the task, never by the repository."""
    return "local" if task.local else repo_config.verify.provider


def _guidance(path: Path, sha: str, repo_config: RepoConfig) -> str:
    return (checkout.read_at(path, sha, repo_config.instructions) or "")[:GUIDANCE_CHARS]


def _check_models(repo_config: RepoConfig) -> None:
    """Fail before any work when an agent's model cannot be used on this worker."""
    agents = repo_config.agents
    off = {r for r in ("test", "review") if not getattr(agents, r).enabled}
    used = [repo_config.model_name(r) for r in ROLES if r not in off]
    for name in dict.fromkeys(filter(None, used)):
        if problem := modelspec.problem(repo_config.models[name]):
            raise config.ConfigError(f"model {name}: {problem}")


def _team_files(path: Path, sha: str, repo_config: RepoConfig) -> tuple[str, dict[str, str]]:
    """Review rules and what each configured skill is for, both as of the base commit."""
    rules = [
        f"## {name}\n{checkout.read_at(path, sha, name) or ''}"
        for name in checkout.list_at(path, sha, repo_config.agents.review.rules_dir)
    ]
    skills = {}
    for role in ROLES:
        for name in getattr(repo_config.agents, role).skills:
            file = f"{repo_config.skills_dir}/{name}.md"
            if (text := checkout.read_at(path, sha, file)) is None:
                raise config.ConfigError(f"agents.{role}.skills: {file} is missing")
            skills[name] = review.skill_summary(text)
    return "\n\n".join(rules)[:RULES_CHARS], skills


def _trusted(gh: GitHub, repo: str):
    """Whose comments count: people with write access, and Minion's own GitHub App."""
    allowed: dict[str, bool] = {}
    app_id = os.environ.get("MINION_GITHUB_APP_ID")

    def writer(c: dict) -> bool:
        user = (c.get("user") or {}).get("login", "")
        if user not in allowed:
            allowed[user] = bool(user) and gh.can_write(repo, user)
        return allowed[user]

    def ours(c: dict) -> bool:
        app = c.get("performed_via_github_app") or {}
        return bool(app_id) and str(app.get("id")) == app_id

    return writer, ours


def _answered(comments: list[dict], writer, ours) -> set[int]:
    return {
        int(n)
        for c in comments
        if REPLY_MARK.search(c.get("body") or "") and (ours(c) or writer(c))
        for n in REPLY_MARK.findall(c["body"])
    }


def _comments(gh: GitHub, repo: str, number: int) -> list[Comment]:
    """Unanswered comments by people with write access. Nobody else's text is returned."""
    review = gh.pages(repo, f"/pulls/{number}/comments")
    general = gh.pages(repo, f"/issues/{number}/comments")
    writer, ours = _trusted(gh, repo)
    answered = _answered(review + general, writer, ours)
    found = []
    for c, inline in [(c, True) for c in review] + [(c, False) for c in general]:
        body = c.get("body") or ""
        if c["id"] in answered or "<!-- open-minion" in body or not body.strip():
            continue
        if ours(c) or not writer(c):
            continue
        found.append(
            Comment(
                id=c["id"],
                thread=(c.get("in_reply_to_id") or c["id"]) if inline else None,
                author=c["user"]["login"],
                path=c.get("path") or "",
                line=c.get("line") or c.get("original_line") or 0,
                body=body[:COMMENT_CHARS],
            )
        )
    return found[:MAX_COMMENTS]


@activity.defn
@blocking
def prepare_followup(task: AddressInput) -> Followup:
    gh = _github()
    number = int(task.pr_url.rstrip("/").split("/")[-1])
    found = gh.pull(task.repo, number)
    branch = found["head"]["ref"]
    source = (found["head"].get("repo") or {}).get("full_name")
    if found["state"] != "open" or not branch.startswith("minion/") or source != task.repo:
        message = "not an open pull request from a minion/ branch of this repository"
        raise ApplicationError(message, type="Blocked", non_retryable=True)
    default = found["base"]["ref"]
    base_sha = gh.branch_sha(task.repo, default)
    head_sha = found["head"]["sha"]
    path = _dir(task.task_id)
    shutil.rmtree(path, ignore_errors=True)
    checkout.clone(_url(task.repo), path, head_sha, branch, gh.token(task.repo))
    repo_config = config.load(path, base_sha, default)
    provider = verify.provider(_provider_name(task, repo_config), gh)
    if problem := provider.preflight(path, base_sha, repo_config.verify):
        raise config.ConfigError(f"{problem} on {default}")
    _check_models(repo_config)
    rules, skills = _team_files(path, base_sha, repo_config)
    issue = gh.issue(task.repo, task.issue)
    prepared = Prepared(
        title=issue["title"],
        body=issue.get("body") or "",
        guidance=_guidance(path, base_sha, repo_config),
        default_branch=default,
        base_sha=head_sha,  # so that only what this run changes is checked
        branch=branch,
        checkout=str(path),
        config=repo_config,
        rules=rules,
        skills=skills,
    )
    diff = checkout.diff(path, f"{base_sha}...{head_sha}")[:DIFF_CHARS]
    return Followup(prepared=prepared, diff=diff, comments=_comments(gh, task.repo, number))


@activity.defn
@blocking
def reply(task: AddressInput, comments: list[Comment], text: str) -> None:
    gh = _github()
    number = int(task.pr_url.rstrip("/").split("/")[-1])
    done = gh.pages(task.repo, f"/pulls/{number}/comments")
    done += gh.pages(task.repo, f"/issues/{number}/comments")
    answered = _answered(done, *_trusted(gh, task.repo))
    for c in comments:
        marker = f"<!-- open-minion-reply:{c.id} -->"
        if c.id in answered:
            continue
        body = f"{pr.quiet(text)}\n\n{marker}"
        if c.thread:
            path = f"/pulls/{number}/comments/{c.thread}/replies"
        else:
            path = f"/issues/{number}/comments"
        gh.post(task.repo, path, {"body": body})


@activity.defn
def cancel_checks(task: AddressInput, branch: str) -> None:
    verify.provider("local" if task.local else "github-actions", _github()).cancel(
        task.repo, branch
    )


@activity.defn
@blocking
def push_base(task: TaskInput, prepared: Prepared) -> None:
    token = _github().token(task.repo)
    checkout.push(Path(prepared.checkout), prepared.base_sha, prepared.branch, token)


@activity.defn
@blocking
def commit_and_push(
    task: TaskInput,
    prepared: Prepared,
    message: str,
    only: list[str] | None,
    frozen: list[str] | None,
    allow_empty: bool,
    previous: str,
) -> Commit:
    path = Path(prepared.checkout)
    made = checkout.commit(path, prepared.base_sha, message, only, frozen, allow_empty, previous)
    # The instructions file feeds every later task, whatever it is called.
    instructions = prepared.config.instructions
    if instructions in made.changed and instructions not in made.flagged:
        made.flagged = sorted([*made.flagged, instructions])
    checkout.push(path, made.sha, prepared.branch, _github().token(task.repo))
    return made


@activity.defn
@blocking
def restore_and_push(task: TaskInput, prepared: Prepared, good_sha: str, message: str) -> str:
    path = Path(prepared.checkout)
    sha = checkout.restore(path, good_sha, message)
    checkout.push(path, sha, prepared.branch, _github().token(task.repo))
    return sha


@activity.defn
@blocking
def read_diff(prepared: Prepared, sha: str) -> Diff:
    text = checkout.diff(Path(prepared.checkout), prepared.base_sha, sha)
    return Diff(text=text[:DIFF_CHARS], truncated=len(text) > DIFF_CHARS)


@activity.defn
def record_findings(task_id: str, round: int, findings: list[ReviewFinding]) -> None:
    store = _store()
    for seq, f in enumerate(findings):
        store.finding(task_id, round, seq, f)


@activity.defn
@blocking
def post_findings(task: TaskInput, pr_url: str, findings: list[ReviewFinding]) -> None:
    number = int(pr_url.rstrip("/").split("/")[-1])
    gh = _github()
    for sha in dict.fromkeys(f.sha for f in findings):
        mine = [(n, f) for n, f in enumerate(findings) if f.sha == sha]
        comments = [
            {"path": f.path, "line": f.line, "side": "RIGHT", "body": pr.comment(task, n, f)}
            for n, f in mine
        ]
        marker = f"<!-- open-minion:{task.task_id}:{sha} -->"
        gh.post_review(task.repo, number, sha, marker, "Open Minion review.", comments)


@activity.defn
@blocking
def poll_checks(task: TaskInput, prepared: Prepared, sha: str) -> VerifyResult:
    wanted = prepared.config.verify
    provider = verify.provider(_provider_name(task, prepared.config), _github())
    args = (Path(prepared.checkout), task.repo, sha, prepared.branch, wanted)
    if task.local:
        return LocalDocker(beat=activity.heartbeat).poll(*args)
    return provider.poll(*args)


@activity.defn
def record_checks(task_id: str, attempt: int, sha: str, result: VerifyResult) -> None:
    log_path = None
    if result.log_tail:
        log_path = save_artifact(task_id, f"checks-{attempt}.log", result.log_tail)
    store = _store()
    for c in result.checks:
        store.check(task_id, attempt, c.step, c.status, sha, result.run_url, log_path)


@activity.defn
def record_usage(
    task_id: str, run: str, model: str, input_tokens: int, output_tokens: int, cost: float | None
) -> None:
    """`model` is from the repository's config, or "" for the worker's own setting."""
    if not model:
        settings_ = _settings()
        model = settings_.review_model if run.endswith("minion_reviewer") else settings_.model
    _store().usage(task_id, run, model, input_tokens, output_tokens, cost)


@activity.defn
def save_artifact(task_id: str, name: str, text: str) -> str:
    path = _settings().artifacts / task_id / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)


@activity.defn
@blocking
def publish(task: TaskInput, prepared: Prepared, title: str, body: str) -> str:
    return _github().open_draft_pr(task.repo, prepared.branch, prepared.default_branch, title, body)


@activity.defn
def cleanup(task: TaskInput, keep_branch: bool) -> None:
    path = _dir(task.task_id)
    branch = f"minion/{task.task_id}"
    gh = _github()
    if task.local:
        verify.provider("local", gh).cancel(task.repo, branch)
    if not keep_branch and (path / ".git").exists():
        verify.provider("github-actions", gh).cancel(task.repo, branch)
        checkout.delete_remote_branch(path, branch, gh.token(task.repo))
    # Only after the remote is clean: a retry needs the checkout.
    shutil.rmtree(path, ignore_errors=True)


ALL = [
    record_task,
    record_state,
    record_event,
    prepare,
    prepare_followup,
    reply,
    cancel_checks,
    push_base,
    commit_and_push,
    restore_and_push,
    read_diff,
    record_findings,
    post_findings,
    poll_checks,
    record_checks,
    record_usage,
    save_artifact,
    publish,
    cleanup,
]
