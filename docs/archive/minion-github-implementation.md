> **Archived 2026-12-26. Superseded by [PRD](../minion-prd.md) and [DESIGN](../DESIGN.md).** Kept for reference; its stack and scope are out of date.

# Minion — GitHub-Based Implementation Blueprint

**Version:** 0.1  
**Date:** 2026-12-26  
**Status:** Proposed technical implementation plan

> This document maps the proposed Minion product to public GitHub projects. It is an implementation blueprint, not a claim that Uber uses these exact open-source projects. Uber's Minion is an internal product; the public sources describe its concepts and selected platform building blocks, not a complete installable Minion codebase.

---

## 1. Executive recommendation

Build a **Minion-like background coding-agent service** by composing proven projects rather than writing an agent runtime from scratch.

### Recommended MVP stack

| Layer | Choice | Role |
|---|---|---|
| Task API | FastAPI (new service) | Task intake and query API |
| Durable workflow | [Temporal](https://github.com/temporalio/temporal) | Long-running workflow, retries, pause/resume |
| Coding agent | [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | Agent execution and coding tools |
| Workspace | Docker initially; Kubernetes Pods/Jobs next | Per-task isolated environment |
| GitHub automation | GitHub App + Octokit / PyGithub | Clone, branch, push, draft PR |
| CI | GitHub Actions | Deterministic build/test/lint |
| Agentic repo workflows | [GitHub Agentic Workflows](https://github.com/github/gh-aw) | Optional scheduled/issue-triggered repository automations |
| Model gateway | [LiteLLM](https://github.com/BerriAI/litellm) | Provider routing and spend control |
| MCP | [MCP TypeScript SDK](https://github.com/modelcontextprotocol/typescript-sdk) | Standardized tool servers |
| Observability/evals | [Langfuse](https://github.com/langfuse/langfuse) | Agent traces, cost, datasets, evaluations |
| Metadata | PostgreSQL | Tasks, events, policy, usage |
| Artifacts | S3-compatible object store | Logs, patches, test reports |

### Key design decision

Use **Temporal for the task lifecycle** and **OpenHands as an execution adapter**. Do not make an agent framework responsible for durable business workflow state.

The coding agent can restart or be replaced. The task lifecycle must remain durable and independent.

---

## 2. GitHub projects evaluated

### 2.1 OpenHands Software Agent SDK — recommended agent runtime

Repository: https://github.com/OpenHands/software-agent-sdk

Why:
- Purpose-built SDK for coding agents.
- Python, TypeScript, and REST interfaces.
- Supports local workspaces and ephemeral workspaces such as Docker/Kubernetes through its Agent Server.
- Suitable for one-off tasks, maintenance, and larger coding work.

Use it for:
- Repository exploration.
- Code editing.
- Command execution inside a workspace.
- Agent session lifecycle.
- Streaming agent events into Minion.

Do not delegate to OpenHands:
- Task tenancy.
- Approval state.
- Budget authority.
- GitHub App credential ownership.
- Merge/release policy.
- Durable workflow state.

Those belong to Minion's control plane.

### 2.2 Temporal — recommended durable orchestrator

Repository: https://github.com/temporalio/temporal

Why:
- Durable workflow execution.
- Retries and recovery after transient failures.
- Long-running workflows and human approval waits.
- Explicit workflow/activity separation.

Use it for:
- Task lifecycle.
- Workspace provisioning and cleanup.
- Plan approval wait.
- Agent execution timeout.
- Validation loops.
- PR creation.
- CI/review feedback.
- Cancellation and resume.

Temporal was originally created from Uber's Cadence lineage, but this proposal uses Temporal as an independent open-source dependency, not as a claim about Uber's current internal workflow stack.

### 2.3 GitHub Agentic Workflows (`gh-aw`) — optional repo automation

Repository: https://github.com/github/gh-aw

Why:
- Markdown source files with YAML frontmatter.
- Runs agentic workflows through GitHub Actions.
- Supports triggers, permissions, tools, AI engine selection, and controlled safe outputs.
- Useful for repository-native automations such as issue triage, investigation, and scheduled reports.

Use it for:
- Daily issue triage.
- Scheduled maintenance discovery.
- CI failure summaries.
- Documentation drift reports.
- Creating structured task requests for Minion.

Do not use it as the primary runtime for long-lived interactive task sessions if Minion needs durable multi-stage state, isolated workspace lifecycle, and a central approval model. Keep GitHub Actions for deterministic CI and small repo-native agentic workflows.

### 2.4 LiteLLM — model gateway

Repository: https://github.com/BerriAI/litellm

Use it for:
- OpenAI-compatible provider interface.
- Model aliases.
- Routing and fallback.
- Spend and key management.
- Provider credentials outside agent workspaces.

Minion should store the selected model alias and provider response metadata, not provider secrets.

### 2.5 MCP TypeScript SDK — tool integration

Repository: https://github.com/modelcontextprotocol/typescript-sdk

Use it to implement internal MCP servers such as:
- `github-mcp`: repository metadata, issues, PRs, checks.
- `ci-mcp`: build/test execution and result retrieval.
- `docs-mcp`: engineering documentation search.
- `catalog-mcp`: service/repository ownership and dependency lookup.
- `hil-mcp`: approved HIL scheduling and result retrieval (later phase).

Important: MCP standardizes tool communication; it does not automatically provide authorization, tenancy, or safety. Enforce those in the gateway and each tool.

### 2.6 Langfuse — observability and evaluations

Repository: https://github.com/langfuse/langfuse

Use it for:
- Traces for agent sessions and model calls.
- Token, cost, and latency visibility.
- Prompt/skill version tracking.
- Dataset and evaluation workflows.
- Comparing agent/model versions.

Do not use traces as the only audit log. Store privileged actions and approvals in Minion's own append-only event/audit store.

### 2.7 Workspace runtime caution

The public repository `daytonaio/daytona` states that it is no longer maintained and that core development moved to a private codebase in June 2026. Do not select that public repository as a new production dependency without a fresh maintenance and licensing review.

For MVP, use:
- Docker containers on dedicated workers for a controlled pilot.
- Kubernetes Pods/Jobs with dedicated service accounts, resource quotas, NetworkPolicy, and ephemeral volumes for scale.
- A workspace adapter so the runtime can be replaced later.

---

## 3. Proposed repository layout

Start with a modular monolith plus separate workers. Split services only when scale or ownership requires it.

```text
minion/
├── README.md
├── pyproject.toml
├── docker-compose.yml
├── .env.example
├── docs/
│   ├── product-spec.md
│   ├── prd.md
│   ├── architecture.md
│   ├── security.md
│   └── runbooks/
├── apps/
│   ├── api/
│   │   ├── main.py
│   │   ├── routes/
│   │   └── auth/
│   ├── worker/
│   │   ├── temporal_worker.py
│   │   └── activities/
│   └── web/                       # later
├── minion/
│   ├── domain/
│   │   ├── task.py
│   │   ├── events.py
│   │   ├── states.py
│   │   └── policies.py
│   ├── application/
│   │   ├── task_service.py
│   │   └── workflow_service.py
│   ├── adapters/
│   │   ├── agent/
│   │   │   ├── base.py
│   │   │   └── openhands.py
│   │   ├── workspace/
│   │   │   ├── base.py
│   │   │   ├── docker.py
│   │   │   └── kubernetes.py
│   │   ├── github/
│   │   │   ├── app_auth.py
│   │   │   ├── repository.py
│   │   │   └── pull_request.py
│   │   ├── models/
│   │   │   └── litellm.py
│   │   ├── tools/
│   │   │   └── mcp_client.py
│   │   └── observability/
│   │       └── langfuse.py
│   ├── workflows/
│   │   ├── task_workflow.py
│   │   └── activities.py
│   ├── validation/
│   │   ├── runner.py
│   │   ├── profiles.py
│   │   └── report.py
│   ├── security/
│   │   ├── policy_engine.py
│   │   ├── secret_broker.py
│   │   └── redaction.py
│   └── storage/
│       ├── models.py
│       └── repository.py
├── configs/
│   ├── policies/
│   └── validation/
├── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── security/
│   └── evals/
└── .github/
    └── workflows/
```

---

## 4. Core workflow implementation

### 4.1 Temporal workflow

Implement one durable workflow per task.

```python
# Pseudocode: minion/workflows/task_workflow.py

@workflow.defn
class MinionTaskWorkflow:
    @workflow.run
    async def run(self, task_id: str):
        task = await activities.load_task(task_id)

        await activities.authorize_task(task_id)
        workspace = await activities.create_workspace(task_id)

        try:
            context = await activities.resolve_context(task_id, workspace)
            plan = await activities.create_plan(task_id, workspace, context)

            if await activities.plan_approval_required(task_id, plan):
                await workflow.wait_condition(
                    lambda: self.plan_approved or self.cancelled
                )
                if self.cancelled:
                    return await activities.mark_cancelled(task_id)

            await activities.mark_executing(task_id)
            await activities.run_agent(task_id, workspace, plan)

            for attempt in range(task.max_repair_attempts + 1):
                report = await activities.run_validation(task_id, workspace)

                if report.all_required_checks_passed:
                    break

                if attempt >= task.max_repair_attempts:
                    return await activities.mark_blocked_or_failed(
                        task_id, report
                    )

                await activities.repair_agent(
                    task_id, workspace, report
                )

            pr = await activities.create_draft_pr(task_id, workspace)
            await activities.attach_evidence(task_id, pr)

            return await activities.mark_pr_open(task_id, pr)

        finally:
            await activities.destroy_workspace(workspace.id)
```

Implementation notes:
- Keep workflow code deterministic.
- Put network, database, GitHub, model, and workspace calls in Activities.
- Use activity retries only for transient failures.
- Do not retry policy denials, invalid input, or budget exhaustion.
- Make every external side effect idempotent.
- Add heartbeat/progress for long-running agent sessions.
- Cancellation must terminate the workspace process tree.

### 4.2 Task state machine

```text
CREATED
  -> QUEUED
  -> PREPARING
  -> PLANNING
  -> AWAITING_PLAN_APPROVAL (optional)
  -> EXECUTING
  -> VALIDATING
       -> REPAIRING -> VALIDATING (bounded)
       -> READY_FOR_PR
  -> PR_OPEN
  -> CI_VALIDATING (optional in MVP)
  -> COMPLETED

Exceptional:
  BLOCKED | FAILED | CANCELLED | EXPIRED | NEEDS_HUMAN
```

Do not define `COMPLETED` as merged. PR creation and PR merge are different outcomes.

---

## 5. Agent adapter contract

Minion should be able to replace OpenHands or add another runtime without changing the task workflow.

```python
from dataclasses import dataclass
from typing import Protocol, AsyncIterator

@dataclass
class AgentRequest:
    task_id: str
    workspace_id: str
    repository_path: str
    instructions: str
    model: str
    max_turns: int
    max_runtime_seconds: int

@dataclass
class AgentEvent:
    type: str
    message: str | None = None
    tool_name: str | None = None
    payload: dict | None = None

@dataclass
class AgentResult:
    status: str
    summary: str
    changed_files: list[str]
    exit_reason: str
    usage: dict

class AgentRuntime(Protocol):
    async def start(self, request: AgentRequest) -> str: ...
    async def stream(self, session_id: str) -> AsyncIterator[AgentEvent]: ...
    async def wait(self, session_id: str) -> AgentResult: ...
    async def cancel(self, session_id: str) -> None: ...
```

The OpenHands adapter translates this contract into the SDK's API. Keep the adapter thin; do not duplicate the agent's planning or coding loop.

---

## 6. Workspace adapter contract

```python
from dataclasses import dataclass
from typing import Protocol

@dataclass
class WorkspaceSpec:
    task_id: str
    repository: str
    base_sha: str
    image: str
    cpu: int
    memory_gib: int
    disk_gib: int
    network_profile: str

@dataclass
class Workspace:
    id: str
    path: str
    source_sha: str
    image_digest: str

class WorkspaceProvider(Protocol):
    async def create(self, spec: WorkspaceSpec) -> Workspace: ...
    async def exec(
        self, workspace_id: str, command: list[str], timeout_seconds: int
    ) -> dict: ...
    async def stop(self, workspace_id: str) -> None: ...
    async def destroy(self, workspace_id: str) -> None: ...
```

MVP implementation:
- One Docker container per task.
- Non-root UID.
- Read-only base image.
- Dedicated writable workspace volume.
- CPU/memory/PID/disk limits.
- Network egress allowlist.
- No Docker socket mounted into the agent container.
- No host home directory mounted.
- No credentials in environment variables unless strictly necessary.

Production implementation:
- Kubernetes Pod or Job per task.
- Dedicated service account with no Kubernetes API permissions unless needed.
- NetworkPolicy and admission controls.
- Ephemeral volumes and TTL cleanup.
- Node pools separated from production workloads.

---

## 7. GitHub integration

### 7.1 Use a GitHub App

Required MVP permissions should be limited to selected repositories:
- Metadata: read.
- Contents: read/write for task branch only where feasible.
- Pull requests: read/write to create draft PR.
- Issues: read if issue intake is enabled.
- Checks/actions: read for later CI feedback.

Avoid:
- Organization administration.
- Actions workflow write permission unless a specific use case requires it.
- Merge permission in MVP.
- Long-lived personal access tokens.

### 7.2 Branch convention

`minion/<task-id>/<short-slug>`

Example:

`minion/tsk_01JABC/add-power-limit-validation`

### 7.3 Draft PR template

```markdown
## Summary
[What changed and why]

## Implementation
- [Change 1]
- [Change 2]

## Validation
| Check | Result | Evidence |
|---|---|---|
| Format | PASS | [log/artifact] |
| Lint | PASS | [log/artifact] |
| Unit tests | PASS | [log/artifact] |
| Integration | NOT RUN | Not configured for this task |

## Risk and assumptions
- [Risk]
- [Assumption]

## Minion task
[Task URL]

## Execution metadata
- Base commit: `<sha>`
- Agent runtime: `<runtime/version>`
- Model alias: `<alias>`
- Validation profile: `<profile/version>`
```

Do not include chain-of-thought or private model reasoning in PRs. Include concise decisions, evidence, and assumptions.

---

## 8. Validation system

### 8.1 Validation profiles

Validation is configuration-driven, versioned, and deterministic.

Example:

```yaml
version: 1
profile: python-default

checks:
  - id: format
    command: ["ruff", "format", "--check", "."]
    required: true
    timeout_seconds: 120

  - id: lint
    command: ["ruff", "check", "."]
    required: true
    timeout_seconds: 120

  - id: unit
    command: ["pytest", "-q"]
    required: true
    timeout_seconds: 900

  - id: typecheck
    command: ["mypy", "src"]
    required: false
    timeout_seconds: 300
```

The validation runner must:
- Execute commands without shell interpolation where possible.
- Capture stdout/stderr and exit code.
- Enforce timeout and resource limits.
- Store logs as artifacts.
- Return structured results.
- Mark skipped/not-configured checks distinctly.
- Never let an LLM mark a failed check as passed.

### 8.2 Inner loop and PR loop

**Inner loop before PR:**
- Format.
- Lint.
- Unit tests.
- Local build.
- Fast deterministic checks.

**PR/CI loop after PR:**
- Integration tests.
- Full regression.
- Platform-specific test matrix.
- Required status checks.
- Review and approval.

Avoid flooding shared CI with agent attempts. Validate locally in the isolated workspace before opening the PR.

---

## 9. MCP tool design

Use MCP as a tool protocol, not as a replacement for the authorization layer.

Initial tool inventory:

| Server | Tool | Permission |
|---|---|---|
| GitHub | `get_repository` | Read |
| GitHub | `get_issue` | Read |
| GitHub | `get_pull_request` | Read |
| GitHub | `create_branch` | Task-scoped write |
| GitHub | `push_commit` | Task-scoped write |
| GitHub | `create_draft_pr` | Task-scoped write |
| CI | `run_validation_profile` | Workspace-scoped |
| CI | `get_check_run` | Read |
| Docs | `search_docs` | Read |
| Catalog | `get_service_owner` | Read |
| HIL (later) | `request_test_slot` | Approval-gated |
| HIL (later) | `run_approved_suite` | Approval-gated |
| HIL (later) | `get_test_report` | Read |

Every tool call must carry:
- Tenant ID.
- Task ID.
- Actor/service identity.
- Repository scope.
- Policy decision reference.
- Correlation ID.

The gateway must authorize each invocation independently. Do not assume that because an agent has access to one MCP server, it should have access to every tool exposed by that server.

---

## 10. Security implementation checklist

### Workspace isolation
- [ ] Dedicated container/pod per task.
- [ ] Non-root user.
- [ ] No privileged mode.
- [ ] No Docker socket.
- [ ] No host filesystem mounts.
- [ ] Resource limits.
- [ ] Egress allowlist.
- [ ] Cloud metadata IP blocked.
- [ ] Workspace TTL and cleanup.

### Credentials
- [ ] GitHub App installation tokens minted server-side.
- [ ] Token scoped to selected repository.
- [ ] Token short-lived.
- [ ] No token in model prompt.
- [ ] No secret in agent-visible logs.
- [ ] Secret redaction tested.
- [ ] No merge permission in MVP.

### Agent and tool safety
- [ ] Treat repository text and issue comments as untrusted.
- [ ] Tool allowlist.
- [ ] Schema validation.
- [ ] Human approval for privileged operations.
- [ ] Budget and runtime caps.
- [ ] Audit every write action.
- [ ] Cancellation kills all child processes.

### Data protection
- [ ] Define prompt/log retention.
- [ ] Define source-code/model-provider policy.
- [ ] Encrypt data at rest and in transit.
- [ ] Tenant-scoped queries.
- [ ] Artifact access control.
- [ ] Deletion workflow.

---

## 11. Evaluation and benchmark plan

Create a private engineering task benchmark from historical, safely shareable tasks.

For each task:
- Base commit SHA.
- Original issue/spec.
- Expected patch or accepted solution criteria.
- Build/test commands.
- Hidden tests where appropriate.
- Expected risk classification.
- Human review result.
- Cost/time baseline.

Evaluate:
- Task completion.
- Build success.
- Test success.
- Patch quality.
- PR acceptance.
- Regression/revert.
- Human intervention.
- Cost per accepted PR.
- Time to accepted PR.

Do not use exact patch similarity as the only quality metric. Multiple valid implementations may exist.

Use Langfuse datasets/experiments or a small custom harness for reproducible evaluations. Use production traces only under an approved privacy and retention policy.

---

## 12. Delivery roadmap

### Sprint 0 — Repository and platform setup

- Create Minion service repository.
- Define architecture and security threat model.
- Stand up PostgreSQL, Temporal, object storage, and Langfuse.
- Add CI, migrations, structured logs, and local development environment.

Deliverable: local platform stack and service skeleton.

### Sprint 1 — Task API and durable lifecycle

- Task create/read/list APIs.
- Task/event schema.
- Temporal workflow.
- Cancellation and retry behavior.
- Basic web/CLI submission.

Deliverable: task can be queued and observed without agent execution.

### Sprint 2 — Workspace and agent adapter

- Docker workspace provider.
- OpenHands SDK adapter.
- Git clone and branch creation.
- Stream events and usage.
- Workspace cleanup.

Deliverable: agent can make a change in an isolated repository workspace.

### Sprint 3 — Validation and repair

- Repository config parser.
- Validation profiles.
- Structured reports.
- Bounded repair loop.
- Budget enforcement.

Deliverable: agent repairs a controlled test failure and reports evidence.

### Sprint 4 — GitHub draft PR

- GitHub App.
- Branch push.
- Draft PR creation.
- PR template.
- Task-to-PR link.

Deliverable: full end-to-end single-repository workflow.

### Sprint 5 — Security and pilot hardening

- Threat model review.
- Network policy.
- Secret redaction.
- Tenant tests.
- Audit review.
- Load and failure testing.
- Pilot dashboard.

Deliverable: pilot-ready MVP.

### Later work

- Kubernetes workspace backend.
- CI feedback loop.
- Review-comment repair.
- Skills registry.
- Model routing and fallback.
- Scheduled maintenance.
- Multi-repository tasks.
- Browser/emulator and SIL/HIL adapters.
- Internal benchmark and risk-gated landing.

---

## 13. Definition of Done for MVP

MVP is complete when all of the following are true:

1. Engineer can submit a task through API or UI.
2. Task state is durable and queryable.
3. Minion resolves repository instructions and validation policy.
4. Minion creates an isolated workspace at a recorded base SHA.
5. Agent can plan and implement a bounded task.
6. Required checks run and produce machine-readable evidence.
7. Agent can perform no more than the configured repair attempts.
8. Minion opens a draft PR with accurate test status.
9. No autonomous merge is possible with MVP credentials.
10. Cancellation destroys the workspace and stops child processes.
11. Every privileged action has an audit event.
12. Cost, runtime, model, and agent version are recorded.
13. Failure states explain what happened and do not claim success.
14. Integration and security tests pass.

---

## 14. Key architecture decisions (ADRs)

### ADR-001: Durable workflow separate from agent runtime

**Decision:** Temporal owns task lifecycle; OpenHands is an agent adapter.

**Reason:** Agent sessions and workers can fail or be replaced. Task state must survive independently.

### ADR-002: Deterministic validation

**Decision:** Use configured commands and CI for pass/fail; do not use an LLM as the authority for test status.

**Reason:** Validation must be reproducible and auditable.

### ADR-003: Draft PR only in MVP

**Decision:** Minion can create draft PRs but cannot merge.

**Reason:** Establish trust and quality evidence before expanding authority.

### ADR-004: One agent first

**Decision:** Start with one coding agent per task and specialist profiles only when justified.

**Reason:** Multi-agent orchestration adds coordination, cost, and debugging complexity before the single-agent lifecycle is proven.

### ADR-005: Workspace adapter

**Decision:** Define a workspace interface and start with Docker; add Kubernetes backend.

**Reason:** Avoid coupling task logic to one sandbox vendor.

### ADR-006: MCP is not authorization

**Decision:** All MCP tools are authorized by Minion policy and scoped identity.

**Reason:** A standard tool protocol does not provide application-specific tenancy or least privilege.

---

## 15. Source references

### Uber references

- [Uber PortCon 2026 — The Infinite Improbability of Factory Engineering](https://eng.uber.com/slides/portcon/deck.html)
- [Uber — Running a Software Factory Efficiently at Uber Scale](https://www.uber.com/gb/en/blog/efficient-software-factory/)
- [Uber — Designing MCP Gateway](https://www.uber.com/pr/en/blog/designing-mcp-gateway/)
- [Uber — How Uber Evals 1 Million Agent Skill Invocations a Month](https://www.uber.com/ca/en/blog/optimizing-ubers-agent-skills/)

### GitHub repositories

- [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk)
- [OpenHands](https://github.com/OpenHands/OpenHands)
- [Temporal](https://github.com/temporalio/temporal)
- [GitHub Agentic Workflows](https://github.com/github/gh-aw)
- [LiteLLM](https://github.com/BerriAI/litellm)
- [MCP TypeScript SDK](https://github.com/modelcontextprotocol/typescript-sdk)
- [Langfuse](https://github.com/langfuse/langfuse)

### Additional note

The GitHub repository [daytonaio/daytona](https://github.com/daytonaio/daytona) currently states that it is no longer maintained and that core development moved to a private codebase in June 2026. Reassess the current supported Daytona offering independently before selecting it. This blueprint therefore uses Docker/Kubernetes behind a workspace adapter.
