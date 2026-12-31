"""The pull request: open it, post findings, and read and answer comments."""

import os
import re
import shutil

from temporalio import activity
from temporalio.exceptions import ApplicationError

from ... import ci
from ...factory import config, team
from ...schema import AddressInput, Comment, Followup, Prepared, ReviewFinding, TaskInput
from ...scm import checkout, pr_text
from ...scm.github import GitHub
from .common import blocking, github, provider_name, repo_url, task_dir, team_fetcher
from .repo import DIFF_CHARS

COMMENT_CHARS = 4_000


MAX_COMMENTS = 30


REPLY_MARK = re.compile(r"<!-- open-minion-reply:(\d+) -->")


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
    gh = github()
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
    path = task_dir(task.task_id)
    shutil.rmtree(path, ignore_errors=True)
    checkout.clone(repo_url(task.repo), path, head_sha, branch, gh.token(task.repo))
    repo_config = config.load(path, base_sha, default)
    provider = ci.provider(provider_name(task, repo_config), gh)
    if problem := provider.preflight(path, base_sha, repo_config.loops.pr):
        raise config.ConfigError(f"{problem} on {default}")
    config.check_models(repo_config)
    rules, record = team.load(path, base_sha, repo_config, team_fetcher(gh))
    issue = gh.issue(task.repo, task.issue)
    prepared = Prepared(
        title=issue["title"],
        body=issue.get("body") or "",
        guidance=team.guidance(path, base_sha, repo_config),
        default_branch=default,
        base_sha=head_sha,  # so that only what this run changes is checked
        branch=branch,
        checkout=str(path),
        config=repo_config,
        rules=rules,
        skills=record,
    )
    diff = checkout.diff(path, f"{base_sha}...{head_sha}")[:DIFF_CHARS]
    return Followup(prepared=prepared, diff=diff, comments=_comments(gh, task.repo, number))


@activity.defn
@blocking
def reply(task: AddressInput, comments: list[Comment], text: str) -> None:
    gh = github()
    number = int(task.pr_url.rstrip("/").split("/")[-1])
    done = gh.pages(task.repo, f"/pulls/{number}/comments")
    done += gh.pages(task.repo, f"/issues/{number}/comments")
    answered = _answered(done, *_trusted(gh, task.repo))
    for c in comments:
        marker = f"<!-- open-minion-reply:{c.id} -->"
        if c.id in answered:
            continue
        body = f"{pr_text.quiet(text)}\n\n{marker}"
        if c.thread:
            path = f"/pulls/{number}/comments/{c.thread}/replies"
        else:
            path = f"/issues/{number}/comments"
        gh.post(task.repo, path, {"body": body})


@activity.defn
@blocking
def post_findings(task: TaskInput, pr_url: str, findings: list[ReviewFinding]) -> None:
    number = int(pr_url.rstrip("/").split("/")[-1])
    gh = github()
    for sha in dict.fromkeys(f.sha for f in findings):
        mine = [(n, f) for n, f in enumerate(findings) if f.sha == sha]
        comments = [
            {"path": f.path, "line": f.line, "side": "RIGHT", "body": pr_text.comment(task, n, f)}
            for n, f in mine
        ]
        marker = f"<!-- open-minion:{task.task_id}:{sha} -->"
        gh.post_review(task.repo, number, sha, marker, "Open Minion review.", comments)


@activity.defn
@blocking
def publish(task: TaskInput, prepared: Prepared, title: str, body: str) -> str:
    return github().open_draft_pr(task.repo, prepared.branch, prepared.default_branch, title, body)
