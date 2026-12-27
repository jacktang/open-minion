"""Data passed between the CLI, the workflow and the activities."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Mode = Literal["change", "investigate", "address"]
CheckStatus = Literal["PASS", "FAIL", "NOT_RUN"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


Severity = Literal["high", "medium", "low"]


class LocalChecks(Strict):
    """How to run the required steps in Docker on the worker, for `--local`."""

    image: str = Field(pattern=r"^[\w][\w./:@-]*$")
    steps: dict[str, str]


class VerifyConfig(Strict):
    provider: Literal["github-actions"] = "github-actions"
    workflow: str = Field(default="minion-verify.yml", pattern=r"^[\w.-]+\.ya?ml$")
    required_steps: list[str] = Field(min_length=1)
    local: LocalChecks | None = None


class Limits(Strict):
    max_cost_usd: float = Field(default=5, gt=0)
    max_minutes: int = Field(default=45, gt=0)
    max_repairs: int = Field(default=2, ge=0, le=5)


class ReviewConfig(Strict):
    enabled: bool = False
    fix: list[Severity] = ["high", "medium"]


DEFAULT_TEST_PATHS = [
    "tests/**",
    "**/tests/**",
    "test/**",
    "**/test/**",
    "test_*",
    "*_test.*",
    "*.test.*",
]


class TestsConfig(Strict):
    enabled: bool = False
    paths: list[str] = Field(default=DEFAULT_TEST_PATHS, min_length=1)


class RepoConfig(Strict):
    version: Literal[1]
    verify: VerifyConfig
    limits: Limits = Limits()
    review: ReviewConfig = ReviewConfig()
    tests: TestsConfig = TestsConfig()


class TaskInput(BaseModel):
    task_id: str
    repo: str
    issue: int
    issue_url: str
    mode: Mode = "change"
    require_approval: bool = False
    local: bool = False  # run the checks in Docker on the worker
    created_by: str = "unknown"


class Prepared(BaseModel):
    title: str
    body: str
    guidance: str
    default_branch: str
    base_sha: str
    branch: str
    checkout: str
    config: RepoConfig
    rules: str = ""
    skills: list[str] = []


class AddressInput(TaskInput):
    mode: Mode = "address"
    pr_url: str


class Comment(BaseModel):
    """A comment from someone with write access, on a Minion pull request."""

    id: int
    thread: int | None = None  # the review thread to reply in; None for a PR comment
    author: str
    path: str = ""
    line: int = 0
    body: str


class Followup(BaseModel):
    prepared: Prepared
    diff: str
    comments: list[Comment]


class Plan(BaseModel):
    summary: str
    files: list[str]
    risks: list[str]
    tests: list[str]


class Report(BaseModel):
    summary: str
    findings: list[str]
    suggested_next_steps: list[str]


class Change(BaseModel):
    title: str
    summary: str
    risks: list[str]


class Finding(BaseModel):
    path: str
    line: int
    severity: Severity
    title: str
    detail: str


class Findings(BaseModel):
    findings: list[Finding]
    resolved: list[int] = []  # numbers of earlier findings that are now fixed
    resolved: list[int] = []  # numbers of earlier findings that are now fixed


class ReviewFinding(Finding):
    """A finding as Minion records it. `source`, `sha` and `outcome` are set by code."""

    source: str
    sha: str
    outcome: Literal["open", "fixed"] = "open"
    fixed_in: str = ""


class Diff(BaseModel):
    text: str
    truncated: bool = False


class Check(BaseModel):
    step: str
    status: CheckStatus


class VerifyResult(BaseModel):
    state: Literal["pending", "passed", "failed", "infrastructure"]
    run_id: int | None = None
    run_url: str | None = None
    checks: list[Check] = []
    log_tail: str = ""


class Commit(BaseModel):
    sha: str
    flagged: list[str]
    changed: list[str]
    step: list[str] = []  # what this commit changed


class Outcome(BaseModel):
    state: str
    reason: str = ""
    pr_url: str | None = None
    cost_usd: float = 0
