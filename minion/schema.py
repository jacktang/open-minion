"""Data passed between the CLI, the workflow and the activities."""

from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

Mode = Literal["change", "investigate", "address"]
CheckStatus = Literal["PASS", "FAIL", "NOT_RUN"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


Severity = Literal["high", "medium", "low"]


class InnerLoopConfig(Strict):
    """The inner loop: checks run in Docker on the worker before the first push."""

    image: str = Field(pattern=r"^[\w][\w./:@-]*$")
    steps: dict[str, str] = Field(min_length=1)
    auto_fix_rounds: int = Field(default=2, ge=0, le=5)
    max_minutes: float = Field(default=15, gt=0)


DEFAULT_WORKFLOW = "minion-verify.yml"


class PrLoopConfig(Strict):
    """The pr loop: CI on the pushed commit, the result that counts."""

    provider: Literal["github-actions", "cloudflare-builds"] = "github-actions"
    workflow: str = Field(default=DEFAULT_WORKFLOW, pattern=r"^[\w.-]+\.ya?ml$")
    steps: list[str] = []  # names of the steps in the CI workflow
    worker: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")
    allow_previews: bool = False  # accept that Cloudflare deploys a Preview of agent code
    auto_fix_rounds: int = Field(default=2, ge=0, le=5)

    # Checks must accept what `model_dump` gives: the config travels through Temporal.
    max_minutes: float = Field(default=45, gt=0)

    @model_validator(mode="after")
    def _fits_the_provider(self):
        cloudflare = self.provider == "cloudflare-builds"
        if cloudflare and not self.worker:
            raise ValueError("cloudflare-builds needs `worker`")
        if cloudflare and self.workflow != DEFAULT_WORKFLOW:
            raise ValueError("`workflow` is for github-actions")
        if not cloudflare and (self.worker or self.allow_previews):
            raise ValueError("`worker` and `allow_previews` are for cloudflare-builds")
        if not self.steps and not cloudflare:
            raise ValueError("`steps` must name at least one step")
        return self


class Limits(Strict):
    max_minutes: float = Field(default=90, gt=0)  # the whole task; the loops have their own


class Budget(Strict):
    """What may be spent on models."""

    task_usd: float = Field(default=5, gt=0)  # one run
    issue_usd: float = Field(default=10, gt=0)  # every run for one issue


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
# `name` is the project's, `team:name` the team's and `minion:name` one of Minion's.
SkillRef = Annotated[str, Field(pattern=r"^(team:|minion:)?[a-z0-9]+(-[a-z0-9]+)*$")]
# Minion's own skill of each role, in `factory/builtin/`.
MINION_SKILLS = {
    "plan": "plan-mode",
    "investigate": "investigate",
    "code": "small-change",
    "test": "write-tests",
    "review": "code-review",
}
# Where the worker puts a task's skills in its checkout. Never committed.
LOADED_SKILLS = ".minion/.skills"


def skill_name(ref: str) -> str:
    """The name the model sees. A skill name cannot hold a colon."""
    return ref.replace(":", "-")


class TeamRepo(Strict):
    """A GitHub repository holding the team's `skills/` and `review/`."""

    repo: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9._-]*$")
    ref: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/+-]{0,199}$")  # a tag or a commit
    path: str = "."

    @field_validator("path")
    @classmethod
    def _inside(cls, path: str) -> str:
        return path if path == "." else _inside_repo(path)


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
    skills: list[SkillRef] = []
    without: list[SkillRef] = []


class TestAgent(Agent):
    enabled: bool = False
    paths: list[str] = Field(default=DEFAULT_TEST_PATHS, min_length=1)


class DefaultAgent(Strict):
    model: str | None = None
    skills: list[SkillRef] = []  # for every agent


Role = Literal["plan", "investigate", "code", "test", "review"]
ROLES: tuple[Role, ...] = ("plan", "investigate", "code", "test", "review")


class Agents(Strict):
    default: DefaultAgent = DefaultAgent()
    plan: Agent = Agent()
    investigate: Agent = Agent()
    code: Agent = Agent()
    test: TestAgent = TestAgent()
    review: Agent = Agent()


class ReviewLoopConfig(Strict):
    fix: list[Severity] = ["high", "medium"]  # [] reports only
    rules_dir: MinionPath = ".minion/review"
    max_minutes: float = Field(default=15, gt=0)


class GreenLane(Strict):
    """Which commits are low risk. It labels them and approves nothing."""

    paths: list[str] = []  # empty: nothing qualifies
    max_lines: int = Field(default=50, gt=0)  # added plus removed


class ApprovalLoopConfig(Strict):
    by: Literal["person"] = "person"
    max_days: float = Field(default=14, gt=0)  # then the loop stops watching
    green_lane: GreenLane = GreenLane()


class MergeStage(Strict):
    """The checks of one stage of the merge loop."""

    workflow: str | None = Field(default=None, pattern=r"^[\w.-]+\.ya?ml$")
    steps: list[str] = []
    max_minutes: float = Field(default=60, gt=0)  # no result by then: it failed


class MergeQueueConfig(Strict):
    """With this block, Minion merges the pull requests that people approve and queue."""

    batch_size: int = Field(default=5, ge=1, le=20)  # tested and merged together
    max_wait_minutes: float = Field(default=30, ge=0)  # then a smaller batch goes


class MergeLoopConfig(Strict):
    """Keeps the default branch healthy."""

    quick: MergeStage = MergeStage()  # queued PRs and main; default: the pr loop's checks
    full: MergeStage | None = None  # once for each batch
    queue: MergeQueueConfig | None = None  # None: people merge, and main is only watched
    verified_branch: str = ""  # moved to the last commit that passed; "": record only
    on_break: Literal["comment", "revert"] = "revert"  # revert: a draft PR, never merged

    @model_validator(mode="after")
    def _queue_has_full_checks(self):
        if self.queue and not (self.full and self.full.workflow and self.full.steps):
            raise ValueError("`queue` needs `full` with a `workflow` and `steps`")
        if self.full and not self.queue:
            raise ValueError("`full` is for the `queue`")
        return self


class Loops(Strict):
    """The loops every change goes through. `agents` says who does the work."""

    inner: InnerLoopConfig
    pr: PrLoopConfig
    review: ReviewLoopConfig = ReviewLoopConfig()
    approval: ApprovalLoopConfig = ApprovalLoopConfig()
    merge: MergeLoopConfig = MergeLoopConfig()

    @model_validator(mode="after")
    def _the_queue_can_tell_its_checks_apart(self):
        merge = self.merge
        if not merge.queue:
            return self
        if self.pr.provider != "github-actions":
            raise ValueError("the merge queue is for GitHub Actions")
        if merge.full.workflow == (merge.quick.workflow or self.pr.workflow):
            raise ValueError("`full.workflow` must differ from the quick checks' workflow")
        return self


class RepoConfig(Strict):
    version: Literal[2]
    defaults: bool = True  # give each agent Minion's skill for its role
    team: MinionPath | TeamRepo = ".minion/team"
    skills_dir: MinionPath = ".minion/skills"
    instructions: RepoPath = "AGENTS.md"
    models: dict[Name, ModelDef] = {}
    agents: Agents = Agents()
    loops: Loops
    budget: Budget = Budget()
    limits: Limits = Limits()

    @model_validator(mode="after")
    def _models_exist(self):
        for role in ("default", *ROLES):
            name = getattr(self.agents, role).model
            if name is not None and name not in self.models:
                defined = ", ".join(self.models) or "none"
                raise ValueError(f"agents.{role}.model {name!r} is not in models ({defined})")
        return self

    @model_validator(mode="after")
    def _skills_exist(self):
        for role in ("default", *ROLES):
            agent = getattr(self.agents, role)
            for ref in [*agent.skills, *getattr(agent, "without", [])]:
                source, _, name = ref.rpartition(":")
                if source == "minion" and name not in MINION_SKILLS.values():
                    known = ", ".join(MINION_SKILLS.values())
                    raise ValueError(f"{ref} is not one of Minion's skills ({known})")
                if not source and name.startswith(("team-", "minion-")):
                    raise ValueError(f"project skill {name!r} may not start with team- or minion-")
                if len(skill_name(ref)) > 64:
                    raise ValueError(f"skill name too long: {ref}")
        return self

    def skills_for(self, role: Role) -> list[str]:
        """The skills an agent is offered, as written in the config."""
        agent = getattr(self.agents, role)
        own = [f"minion:{MINION_SKILLS[role]}"] if self.defaults else []
        found = dict.fromkeys([*own, *self.agents.default.skills, *agent.skills])
        return [ref for ref in found if ref not in agent.without]

    def active_roles(self) -> list[Role]:
        return [r for r in ROLES if r != "test" or self.agents.test.enabled]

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
    skills: dict = {}  # where each agent's skills came from, for the task log


class AddressInput(TaskInput):
    mode: Mode = "address"
    pr_url: str


class Approval(BaseModel):
    user: str
    at: str  # ISO 8601, as GitHub gives it


class Observation(BaseModel):
    """A pull request as the approval loop sees it now."""

    state: Literal["open", "merged", "closed"]
    head_sha: str
    approvals: list[Approval] = []  # by writers, of the head commit
    changes_requested_by: list[str] = []
    merged_by: str = ""
    closed_by: str = ""
    ci: Literal["passed", "failed", "pending", "unknown"] = "unknown"
    green_lane: bool = False
    reasons: list[str] = []  # why it needs a person

    @property
    def approved(self) -> bool:
        return bool(self.approvals) and not self.changes_requested_by


class ApprovalInput(BaseModel):
    """What the approval loop starts from, and carries when its history starts again."""

    task: TaskInput
    prepared: Prepared
    pr_url: str
    made_sha: str  # the commit the task verified
    reviewed_sha: str = ""  # set when review covered it and left nothing serious open
    opened_at: datetime | None = None
    seq: int = 10_000  # after the task's own events
    seen: Observation | None = None
    changes_requested: bool = False  # ever
    polls_per_run: int = 500
    resumed: bool = False


class Suspect(BaseModel):
    """One pull request on the default branch, or a commit pushed without one."""

    pr: int | None
    sha: str  # its newest commit
    shas: list[str]  # all of them, newest first
    title: str = ""
    author: str = ""


class Landed(BaseModel):
    pr: int | None
    sha: str


class Queued(BaseModel):
    """A pull request with the queue label."""

    pr: int
    since: datetime  # when it was labelled
    sha: str = ""  # the head its quick checks are about
    title: str = ""
    quick: Literal["waiting", "running", "passed"] = "waiting"
    tested: str = ""  # the commit of main and this PR that the quick checks run on
    started: datetime | None = None
    why: str = ""  # why it cannot go on yet


class Batch(BaseModel):
    id: str
    base: str  # main when the batch was built
    sha: str  # the commit that full CI tests
    members: list[Queued]  # in merge order
    started: datetime
    failed: str = ""  # why; set until every member has been given back


class BatchResult(BaseModel):
    id: str
    prs: list[int]
    outcome: Literal["merged", "failed"]
    minutes: float = 0  # from queued to done, on average


class QueueState(BaseModel):
    items: list[Queued] = []  # oldest first
    batch: Batch | None = None
    note: str = ""
    finished: list[BatchResult] = []  # ended at the last look


class MainState(BaseModel):
    """What the merge loop knows about a repository's default branch."""

    repo: str
    branch: str = ""
    status: Literal["unknown", "healthy", "checking", "broken"] = "unknown"
    note: str = ""
    head: str = ""
    head_since: datetime | None = None
    verified: str = ""  # the newest commit that passed
    failing: str = ""  # the commit that showed the breakage
    floor: str = ""  # suspects are newer than this; default: `verified`
    steps: list[str] = []  # the failing ones
    run_url: str = ""
    broke_at: datetime | None = None
    searched: bool = False  # the culprit has been looked for, found or not
    culprit: Suspect | None = None
    revert_url: str = ""
    bisecting: str = ""
    bisect_since: datetime | None = None
    results: dict[str, list[str]] = {}  # commit to failed steps, while searching
    landed: list[Landed] = []  # new on the branch at the last look
    reverted: list[str] = []  # commits that a new commit says it reverts
    queue: QueueState = QueueState()
    tested_tree: str = ""  # the files full CI passed on, for the batch that just landed


class MainInput(BaseModel):
    state: MainState
    polls_per_run: int = 500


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
    run_id: int | str | None = None  # text for Cloudflare
    run_url: str | None = None
    checks: list[Check] = []
    log_tail: str = ""


class Commit(BaseModel):
    sha: str
    flagged: list[str]
    changed: list[str]
    step: list[str] = []  # what this commit changed


class Spend(BaseModel):
    """One model run, as the ledger keeps it."""

    task_id: str
    run: str
    repo: str
    issue: int
    loop: str  # "" outside the loops
    role: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None  # None: no price is known


class Outcome(BaseModel):
    state: str
    reason: str = ""
    pr_url: str | None = None
    cost_usd: float = 0
