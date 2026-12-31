# Open Minion: MVP Design

**Version:** 0.4 · **Date:** 2026-12-29 · **Status:** Proposed
**Requirements:** [PRD](minion-prd.md)

## 1. Scope

One team, one repository. The design was written for a Python repository; the test repository is now [open-minion-demo](https://github.com/jacktang/open-minion-demo), ESP32 firmware. A developer submits a GitHub Issue from the CLI and gets back a draft pull request with check results, or a clear reason why not.

Outside the MVP: web UI, REST API, multiple repositories, multiple tenants, review-comment fixes, results from other CI workflows, and merge or deploy.

## 2. Stack

| Concern | Choice |
|---|---|
| Language | Python 3.12+, managed with `uv` |
| CLI | Typer |
| Agent | Pydantic AI + Pydantic AI Harness (`FileSystem`, no shell) |
| Verification | A GitHub Actions workflow in the pilot repository |
| Durable workflow | Temporal (`TemporalDurability`) |
| Task records | DuckDB 2.0 |
| Telemetry | Logfire |
| Delivery | GitHub App |
| Model while developing | DeepSeek `deepseek-flash`, chosen for cost (§2.1) |
| Test repository | [open-minion-demo](https://github.com/jacktang/open-minion-demo) |

### 2.1 Model while developing

DeepSeek is used for development and the pilot. It is a choice for this stage, not a limit: a repository names its models in `factory.yaml`, and Anthropic and OpenAI models work the same way.

```yaml
models:
  flash:
    api: openai
    model: deepseek-flash
    base_url: https://api.deepseek.com
    key_env: DEEPSEEK_API_KEY     # the key is in the worker's .env only
agents:
  default: {model: flash}
```

- No `price` is needed for the cost limit. The installed price data knows `deepseek-flash`, at $0.30 input and $1.20 output per million tokens. Those are DeepSeek's [peak rates](https://api-docs.deepseek.com/quick_start/pricing/) for uncached input; off-peak is half, so reported cost can only be higher than the bill.
- Issue text and source code are sent to DeepSeek. The test repository is public. Decide again before pointing Minion at private code.
- Results measured on this model say nothing about another. Record the model with every pilot result.

## 3. Architecture

```mermaid
flowchart LR
    CLI[minion CLI] -->|start, update, query| T[Temporal service]
    T <--> W[Worker: workflow and activities]
    W -->|model calls| M[Model provider]
    W -->|read and edit files| C[Task checkout]
    W -->|push minion branch| G[GitHub]
    G -->|push event| A[Actions: minion-verify]
    A -->|results and logs| W
    W -->|open draft PR| G
    W -->|write| D[(DuckDB)]
    CLI -.->|read only| D
```

There are two processes of our own: the CLI and one worker. The CLI talks to Temporal directly, so the MVP needs no API server.

**Trust boundary.** The worker holds the model and GitHub credentials and **never executes repository code**. The agent has file tools only. Repository code runs on a GitHub-hosted runner, with a read-only token and no secrets.

**What this gives up.** The agent cannot run code while it works; it learns of a failure only after a push, minutes later. The runner has internet access, and agent-written code runs there before anyone reviews it (§10). Each attempt uses Actions minutes.

## 4. CLI

| Command | Effect |
|---|---|
| `minion worker` | Run the worker |
| `minion run ISSUE_URL [--plan] [--investigate]` | Start a task and print its ID |
| `minion list` | Recent tasks and states |
| `minion status TASK_ID` | State, checks, cost, PR link |
| `minion logs TASK_ID` | Event timeline |
| `minion plan TASK_ID` | Show the plan |
| `minion approve TASK_ID` / `reject TASK_ID --reason` | Decide on a plan |
| `minion cancel TASK_ID` | Stop the task and cancel its workflow runs |
| `minion bill` | Model cost by issue, task, loop and agent |
| `minion stats` | Outcomes, merge rate, cost |

`--plan` waits for approval before any code changes. `--investigate` returns a written report and opens no PR.

## 5. Task lifecycle

```mermaid
stateDiagram-v2
    [*] --> PREPARING
    PREPARING --> PLANNING
    PLANNING --> AWAITING_APPROVAL: --plan
    AWAITING_APPROVAL --> EXECUTING: approve
    AWAITING_APPROVAL --> REJECTED: reject
    AWAITING_APPROVAL --> EXPIRED: 7 days
    PLANNING --> EXECUTING
    PLANNING --> COMPLETED: --investigate
    EXECUTING --> VERIFYING
    VERIFYING --> AUTO_FIXING: check failed
    AUTO_FIXING --> VERIFYING
    VERIFYING --> PUBLISHING: all required checks pass
    PUBLISHING --> COMPLETED: draft PR open
```

Terminal states are `COMPLETED`, `REJECTED`, `EXPIRED`, `BLOCKED`, `FAILED` and `CANCELLED`. Any active state can end in the last three.

- `BLOCKED`: a person must change something (checks already fail on the base commit, budget spent, auto-fix limit reached, forbidden path edited). There is no resume in the MVP; fix the cause and run again.
- `FAILED`: an infrastructure or program error that retries did not clear.
- `COMPLETED` means the deliverable exists. It does not mean merged.

## 6. Workflow

One Temporal workflow per task. The workflow ID is `minion/{owner}/{repo}/{issue}`, with conflict policy `FAIL`, so one issue cannot have two active tasks. The task ID adds a short run suffix.

1. **Prepare.** Read the issue, pin the base commit SHA, clone it into a task directory with git hooks disabled, and load `.minion/factory.yaml` from that commit.
2. **Baseline.** Push `minion/{task-id}` at the base SHA and wait for the verify workflow. Stop as `BLOCKED` if it fails or does not start.
3. **Plan.** A separate planner agent returns a typed `Plan` (summary, files, risks, tests). It has read and search tools only.
4. **Approval** (with `--plan`). Wait. Nothing is running meanwhile.
5. **Execute.** The coding agent edits files in the checkout.
6. **Push.** The worker rejects forbidden paths **before** pushing, then commits and pushes the branch.
7. **Verify.** Poll the run for that exact commit SHA. Read step results and, on failure, the job logs.
8. **Auto-fix.** Give the agent the plan and the end of the failing log, then push again. At most two auto-fix rounds.
9. **Publish.** When the run passes, open a draft PR for the verified commit.
10. **Clean up.** Cancel active runs and delete the checkout. Delete the branch if no PR was opened.

Approve and reject are Temporal **updates**, which refuse the request unless the task is waiting. `status` uses a **query**.

### Temporal rules

- Keep I/O in activities. Workflow code must be deterministic.
- Payloads are limited to 2 MB by default, and workflow history is limited too. Each model call carries the run's message history, so configure compaction and external payload storage (or a compressing codec), and test a long run. Pass file paths for patches and logs.
- Model calls get 10 minutes and four attempts. Payloads are compressed, and old tool results are cleared from the history. External payload storage is not configured; add it if long runs still hit the size limit.
- Activities that write to git or GitHub are waited for on cancel, so that cleanup sees their effect.
- Wait for Actions with a workflow timer and a short polling activity, not one long activity.
- Activities can be retried. Pushing and publishing must check for an existing commit, branch and PR first.
- Do not retry budget, policy or input errors.

## 7. Verification

The agent's own claim of success is ignored. Only the verify workflow's result for the pushed commit counts.

```yaml
# .github/workflows/minion-verify.yml (added by a person, before the pilot)
name: minion-verify
on:
  push:
    branches: ["minion/**"]
permissions:
  contents: read
concurrency:
  group: minion-${{ github.ref }}
  cancel-in-progress: true
jobs:
  verify:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v6
        with:
          persist-credentials: false
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
      - run: pip install -e ".[dev]"   # adjust to the pilot repository
      - name: format
        run: ruff format --check .
      - name: lint
        if: ${{ !cancelled() }}
        run: ruff check .
      - name: unit
        if: ${{ !cancelled() }}
        run: pytest -q
```

- A patch that touches `.github/` or `.minion/` is rejected. The workflow file therefore stays as it was at the base commit.
- Changes to tests, `conftest.py`, `pyproject.toml`, lock files or `Makefile` are listed at the top of the PR, as are edits to `AGENTS.md` or `CLAUDE.md`.
- Each required step is recorded as `PASS`, `FAIL` or `NOT_RUN`. A skipped or missing step is not a pass.

**Limit:** tests run code that the patch can change, so this gate catches mistakes and obvious shortcuts, not a deliberately deceptive patch. Human review remains required.

## 8. Factory config and agents

The split follows Uber's factory building blocks ([architecture reference](uber_factory_engineering_architecture_reference.md)): **factory config** belongs to the team and lives in its repository; **agents** and the platform around them belong to Open Minion.

### 8.1 Factory config

| Item | Where | Used by | In the MVP |
|---|---|---|---|
| Validation config | `.minion/factory.yaml`, `.github/workflows/minion-verify.yml` | Workflow | Yes |
| Task limits (cost, time, auto-fix rounds) | `.minion/factory.yaml` | Workflow | Yes. Budgets per task and issue; no project-wide budget yet |
| Instructions | `AGENTS.md` | All agents | Yes |
| Models and agent settings | `.minion/factory.yaml` | Workflow | Stage 2 |
| Review rules | `.minion/review/*.md` | Review agent | Stage 2 |
| Team skills | `.minion/skills/` | The agents whose `skills` name them | Stage 2 |

```yaml
# .minion/factory.yaml
version: 2
loops:
  inner:
    image: my-verify-image
    steps: {unit: pytest -q}
  pr:
    workflow: minion-verify.yml
    steps: [format, lint, unit]
    auto_fix_rounds: 2
limits:
  max_minutes: 90
budget:
  task_usd: 5            # starting guess; tune in the prototype
  issue_usd: 10
```

Rules for factory config:

- It is read from the pinned base commit, so a task cannot change the rules it runs under. Later items follow the same rule.
- A patch that touches `.minion/` or `.github/` is rejected. A person changes these through a normal pull request.
- `AGENTS.md` is not protected, because it is ordinary documentation. It goes into the prompt as untrusted text, is cut off past a size limit, and an edit to it is flagged in the PR.
- Unknown keys in `.minion/factory.yaml` are an error. A new key therefore needs a new worker before any repository uses it.

The agent cannot run a package manager, so tasks that add or upgrade dependencies stay outside the MVP.

### 8.2 Agents

| Agent | Runs | Tools | Returns |
|---|---|---|---|
| Planner (`minion_planner`) | Every change task | Read and search | `Plan`: summary, files, risks, tests |
| Investigator (`minion_investigator`) | `--investigate` | Read and search | `Report`: summary, findings, next steps |
| Code agent (`minion_coder`) | After planning or approval, and for each auto-fix | Read, search, write, edit, create directory | `Change`: title, summary, risks |

All three:

- use one model, `MINION_MODEL`, set on the worker (stage 2 lets a repository choose per agent, see [Stage 2 design §9](STAGE2_DESIGN.md));
- have no shell, and cannot write `.git`, `.github`, `.minion`, `.env` or key files;
- share the task's cost and time limits, with at most 50 model requests per run;
- have fixed instructions in `minion/agents/roles.py`;
- keep their names stable, because Temporal activity names use them.

Auto-fix is not a separate agent. It is the code agent run again with the approved plan and the end of the failing log, at most `auto_fix_rounds` times.

### 8.3 Agent roles

Open Minion is one factory agent with several roles. The roles share the workflow, budgets, task records, repository config and interface. Each has its own instructions, tools and permissions.

| Role | Starts from | May change | Status |
|---|---|---|---|
| Code (with planner and investigator) | An issue | Its own `minion/**` branch | MVP |
| Review | A diff | Nothing; it reports findings | Later (8.4) |
| Test | A diff or a coverage gap | Tests only | Later |
| Maintenance | A schedule | Its own `minion/**` branch | Later |
| On-call | An alert | Nothing at first; it gathers evidence and suggests a cause | Later |

- No role judges its own work. The reviewer does not share the coder's conversation, and the verify workflow, not the test role, decides pass or fail.
- Permissions belong to the role and are enforced by the tools it is given, not by its instructions. Limiting the test role to test paths needs a new path rule.
- On-call needs read access to production signals, which no other role gets. It needs its own credentials and security review.

### 8.4 Review agent (later, proposed)

Built in stage 2; [Stage 2 design](STAGE2_DESIGN.md) is current where the two differ. The config is designed in [Factory config design](CONFIG_DESIGN.md).

Not part of the MVP. It would run after checks pass and before the PR is marked ready:

- read and search tools only: no shell, no writes;
- a general pass, then one pass for the team's review rules;
- findings on changed lines only, each with a severity (high, medium, low) and its source;
- its own time limit (8 minutes, taken from Uber's harness) and optionally its own model;
- high and medium findings go to the code agent, within the same auto-fix limit, and are then reviewed again.

Platform capabilities and infrastructure beyond this (model and MCP gateways, skills marketplace, benchmarks, risk-gated landing) are not designed here.

### 8.5 Agent wiring

```python
@dataclass
class TaskCheckout(AbstractCapability):
    """Gives a run the checkout of its task, and nothing outside `base`."""
    base: str = ""
    id: str | None = "task_checkout"

    def get_workspace(self, ctx, *, ref):
        if ref is None or ref.provider != "local":
            return None
        if Path(self.base).resolve() not in Path(ref.id).resolve().parents:
            return None
        return LocalWorkspaceBackend(ref.id)

coder = Agent(
    MODEL,
    name="minion_coder",  # must stay stable: Temporal activity names use it
    capabilities=[
        TaskCheckout(base=CHECKOUTS),
        FileSystem(tools=["read_file", "write_file", "edit_file",
                          "list_directory", "search_files", "find_files"],
                   read_only_patterns=["**/.git", "**/.github", "**/.minion",
                                       "**/.env", "**/.env.*", "*.pem", "*.key"]),
        TemporalDurability(),
    ],
)

# Inside the workflow; an earlier activity cloned the repository.
result = await coder.run(
    prompt,
    workspace=WorkspaceRef(provider="local", id=checkout_dir),
    usage_limits=UsageLimits(cost_limit=remaining_usd, request_limit=50),
)
```

In a plain (non-Temporal) run with `pydantic-ai-harness` 1.0.0, writes to `.git/` and outside the checkout were refused. The agent also constructs with `TemporalDurability`, but the full workflow has not been run. `LocalWorkspaceBackend` itself isolates nothing, so never add `Shell` or `Coder` to this agent. Repository text such as `AGENTS.md` goes into the prompt as untrusted content.

## 9. Data

Temporal holds workflow state. DuckDB holds the records used by the CLI after and during a run.

| Table | Key columns |
|---|---|
| `tasks` | id, issue_url, base_sha, mode, state, reason, pr_url, pr_outcome, created_by, timestamps |
| `events` | task_id, seq, type, actor, payload, at |
| `checks` | task_id, attempt, step, status, commit_sha, run_url, log_path |
| `ledger` | task_id, run, repo, issue, loop, role, model, input_tokens, output_tokens, cost_usd, ts |

Logs are files under `~/.minion/artifacts/{task_id}/`.

**Concurrency.** Only the worker writes. A writer blocks readers and a reader blocks the writer, so both sides open the file briefly, close it at once, and retry on a lock. The worker also serializes its own writes, and inserts use unique keys because activities retry. This assumes one worker and a CLI on the same machine. Move to Quack or PostgreSQL before adding either a second worker or remote users.

## 10. Security

| Risk | Control |
|---|---|
| Prompt injection from the issue or repository | File tools only; no secrets on the runner; tasks are started and approved only through authenticated Temporal access |
| Credential theft | Credentials stay on the worker, which runs no repository code |
| App pushes outside its branches | Rulesets (below); the app never merges |
| Agent-written code reads CI secrets on push or PR | **Required before the pilot** (below) |
| Agent-written code sends source code out from the runner | Accepted for a trusted team's repository; not suitable for untrusted input |
| Runaway cost or time | Cost, request and wall-clock limits; `cost_limit` needs price data for the model, so refuse models without it |
| Source code in telemetry | Logfire instrumentation with `include_content=False` |

**Rulesets.** Target all branches except `minion/**` and restrict creations, updates and deletions. Give bypass to the human roles or teams that push today, not to the app. Add a similar rule for tags, and check the effect on the team's normal pushes.

**CI secrets.** Every push to `minion/**` can run code the agent wrote, before any review. Before the pilot, check **every** workflow that a push or PR from these branches can trigger: none may receive secrets or a write token unless it is held behind required reviewers. Set the repository's default `GITHUB_TOKEN` permission to read only. Do not use self-hosted runners for these branches.

**Temporal access.** Temporal history holds issue text and source code, and anyone who can reach the namespace can start or approve tasks. Require authentication on any shared or cloud deployment.

GitHub App permissions: Contents read and write, Pull requests read and write, Issues read, Actions read and write (to cancel runs). Do **not** grant Workflows, so the app cannot change workflow files.

Source code and issue text are sent to the model provider. Confirm that this is allowed for the pilot repository.

## 11. Layout

```text
minion/
  cli.py          # Typer commands
  settings.py     # worker environment
  schema.py       # shared data types
  store.py        # DuckDB
  factory/        # what the repository asks for: factory.yaml, model rules, team files
  agents/         # roles, what they can do, and the models they run on
  durable/        # Temporal: worker, codec, workflows/ and activities/
  ci/             # who verifies a commit: GitHub Actions, local Docker
  scm/            # git and GitHub: checkout, path rules, diffs, PR text
tests/
```

Imports go one way, and `tests/test_layout.py` enforces it: `cli` uses `durable`, which uses `agents`, `ci`, `scm` and `factory`; all of them rest on `schema` and `settings`.

Only `agents/` builds agents, so the agent libraries can be replaced there (the workflows also use their run and usage types). A new CI provider is one module in `ci/`. Temporal records workflow class names, activity function names and agent names in every task's history, so renaming one breaks running tasks; moving a module does not.

## 12. Build order

| Step | Done when |
|---|---|
| 0. Prototype script on about 10 past issues, no Temporal | We know how often the patch passes checks and would be merged |
| 1. Verify workflow and result reading | A known good patch passes and a known bad one fails |
| 2. Temporal workflow and CLI | A killed worker resumes; cancel leaves no run active |
| 3. GitHub delivery | A real issue becomes a draft PR |
| 4. Pilot | Merge rate, unreverted merges and cost are reported |

Test in the prototype: how long one push-to-result cycle takes, and whether two auto-fix rounds are enough without local test runs.

**Later:** add E2B if the agent needs to run code while it works, or for untrusted repositories.

## 13. Open questions

1. ~~Which repository is the pilot?~~ Decided 2026-12-29: open-minion-demo.
2. What merge rate counts as success? Proposed starting point: 50%.
3. Temporal Cloud or self-hosted? Local development uses `temporal server start-dev`.
4. ~~Which model provider is approved?~~ Decided 2026-12-29: DeepSeek while developing (§2.1).
