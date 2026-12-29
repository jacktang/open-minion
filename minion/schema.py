"""Data passed between the CLI, the workflow and the activities."""

from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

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


DEFAULT_TEST_PATHS = [
    "tests/**",
    "**/tests/**",
    "test/**",
    "**/test/**",
    "test_*",
    "*_test.*",
    "*.test.*",
]


def _inside_repo(path: str) -> str:
    parts = PurePosixPath(path).parts
    if not parts or path.startswith("/") or ".." in parts or "\\" in path:
        raise ValueError(f"must be a path inside the repository: {path!r}")
    return str(PurePosixPath(path))


def _inside_minion(path: str) -> str:
    """Under .minion/, which no agent can write."""
    path = _inside_repo(path)
    if not path.startswith(".minion/"):
        raise ValueError(f"must be under .minion/: {path!r}")
    return path


RepoPath = Annotated[str, AfterValidator(_inside_repo)]
MinionPath = Annotated[str, AfterValidator(_inside_minion)]
Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
# As https://agentskills.io/specification has it.
SkillName = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)]


class Price(Strict):
    """USD per million tokens."""

    input: float = Field(ge=0)
    output: float = Field(ge=0)


class ModelDef(Strict):
    """A model the repository defines. The key itself stays in the worker's environment."""

    api: Literal["openai", "anthropic"]
    model: str = Field(min_length=1, max_length=200)
    base_url: str | None = None
    key_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]*_API_KEY$")
    price: Price | None = None


class Agent(Strict):
    model: str | None = None  # a name in `models`
    skills: list[SkillName] = []


class TestAgent(Agent):
    enabled: bool = False
    paths: list[str] = Field(default=DEFAULT_TEST_PATHS, min_length=1)


class ReviewAgent(Agent):
    enabled: bool = False
    fix: list[Severity] = ["high", "medium"]
    rules_dir: MinionPath = ".minion/review"


class DefaultAgent(Strict):
    model: str | None = None


Role = Literal["plan", "investigate", "code", "test", "review"]
ROLES: tuple[Role, ...] = ("plan", "investigate", "code", "test", "review")


class Agents(Strict):
    default: DefaultAgent = DefaultAgent()
    plan: Agent = Agent()
    investigate: Agent = Agent()
    code: Agent = Agent()
    test: TestAgent = TestAgent()
    review: ReviewAgent = ReviewAgent()


class RepoConfig(Strict):
    version: Literal[1]
    skills_dir: MinionPath = ".minion/skills"
    instructions: RepoPath = "AGENTS.md"
    models: dict[Name, ModelDef] = {}
    agents: Agents = Agents()
    verify: VerifyConfig
    limits: Limits = Limits()

    @model_validator(mode="after")
    def _models_exist(self):
        for role in ("default", *ROLES):
            name = getattr(self.agents, role).model
            if name is not None and name not in self.models:
                defined = ", ".join(self.models) or "none"
                raise ValueError(f"agents.{role}.model {name!r} is not in models ({defined})")
        return self

    def model_name(self, role: Role) -> str | None:
        """The model of an agent, or None for the worker's MINION_MODEL."""
        return getattr(self.agents, role).model or self.agents.default.model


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
