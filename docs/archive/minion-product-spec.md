> **Archived 2026-12-26. Superseded by [PRD](../minion-prd.md) and [DESIGN](../DESIGN.md).** Kept for reference; its stack and scope are out of date.

# Minion — Product Specification

**Document type:** Product / System Specification  
**Version:** 0.1 (proposal)  
**Date:** 2026-12-26  
**Status:** Draft for architecture review  
**Product codename:** Minion  
**Positioning:** Background software-engineering agent and execution platform

> **Scope and provenance**
>
> This document specifies a proposed Minion-like product inspired by publicly described aspects of Uber's internal Minion and Software Factory. It is not Uber's internal product specification, and it does not claim access to Uber's private implementation. Publicly described facts are cited in [References](#14-references); architecture, APIs, schemas, requirements, and implementation decisions below are proposed design choices.

---

## 1. Product definition

Minion is a managed background software-engineering agent. An engineer delegates a well-scoped engineering task; Minion plans the work, creates an isolated workspace, modifies code, runs validation, repairs eligible failures, and returns a draft pull request with traceable evidence.

Minion is **not** merely a chat UI or a code-generation API. It is the task execution and lifecycle layer of a Software Factory.

### 1.1 Product promise

**One engineering task in; one reviewable, validated engineering deliverable out.**

The deliverable may be:
- A draft pull request containing code changes.
- A pull request plus test/build evidence.
- A structured investigation or root-cause report when code changes are not appropriate.
- A blocked result with a precise explanation and required human decision.

### 1.2 Product principles

1. **Task-centric, not chat-centric:** a task has an owner, scope, lifecycle, budget, artifacts, and outcome.
2. **Evidence before claims:** the agent must report actual commands, exit codes, test results, and commit/PR references.
3. **Isolated by default:** every execution uses a dedicated ephemeral workspace and least-privilege credentials.
4. **Deterministic checks stay deterministic:** builds, tests, linters, static analysis, and deployment gates are ordinary tools/pipelines, not LLM judgments.
5. **Human approval for consequential actions:** merge, release, production access, and safety-critical changes require explicit policy authorization.
6. **Durable execution:** tasks survive process restarts, worker crashes, and transient dependency failures.
7. **Provider and agent neutrality:** model and agent implementations are replaceable behind adapters.
8. **Outcome economics:** optimize cost per accepted/merged deliverable, not token volume alone.
9. **Team-owned context:** repository instructions, skills, validation policy, and review rules are versioned with the project.
10. **Auditable by design:** every state transition and privileged action is recorded.

---

## 2. Goals and non-goals

### 2.1 Goals

- Accept tasks from a web UI, API, GitHub Issues, and later Slack/CLI.
- Support background execution with optional plan approval.
- Execute code changes in isolated workspaces.
- Support multiple repositories in one task, with explicit per-repository plans.
- Use repository-local instructions and versioned skills.
- Run configured validation before opening a PR.
- Feed failures and review comments back into bounded repair loops.
- Create draft PRs with a summary, test evidence, risk notes, and task link.
- Track model usage, runtime, workspace resources, and cost per outcome.
- Provide policy controls for tools, network, secrets, write access, and approval.
- Support self-hosted deployment on Kubernetes or equivalent infrastructure.

### 2.2 Non-goals for MVP

- Fully autonomous merge to protected branches.
- Autonomous production deployment or device firmware release.
- Replacing GitHub Actions or existing CI.
- Building a new foundation model or coding agent from scratch.
- General-purpose multi-agent collaboration for every task.
- Automatically changing its own security policy or validation rules.
- Guaranteeing correctness solely from LLM output.
- Supporting arbitrary untrusted repositories without sandboxing.

---

## 3. Users and personas

| Persona | Need | Primary interaction |
|---|---|---|
| Software engineer | Delegate a bounded task and review the result | UI / GitHub Issue / CLI |
| Tech lead | Control architecture, validation, and risk | Policy and PR review |
| Engineering manager | Understand throughput, quality, and cost | Factory dashboard |
| Platform engineer | Operate runtimes, models, tools, and quotas | Admin console / APIs |
| Security engineer | Enforce least privilege and auditability | Policy, audit, security reports |
| QA / validation engineer | Define reproducible checks and inspect evidence | Validation configuration |
| Repository owner | Provide project instructions and skills | Versioned repo config |

---

## 4. Core user journeys

### 4.1 Background task with automatic execution

1. Engineer creates a task and selects repository + base branch.
2. Minion validates the request and resolves repository policy.
3. Minion creates a durable workflow and isolated workspace.
4. Agent inspects repository context and proposes a plan.
5. Policy determines whether the plan needs approval.
6. Agent implements the task.
7. Minion runs inner-loop validation.
8. Agent receives actionable failures and performs bounded repairs.
9. Minion creates a draft PR only when configured pre-PR gates pass.
10. PR CI and review feedback are collected.
11. Minion may make bounded follow-up changes when allowed.
12. Engineer reviews, requests changes, approves, and merges using normal repository controls.

### 4.2 Plan-first task

1. Engineer submits a task with `execution_mode=plan_then_execute`.
2. Minion inspects the repository but does not modify files.
3. Minion returns plan, affected modules, risks, estimated validation, and budget.
4. Engineer approves, edits, or rejects the plan.
5. Approved plan continues through the normal workflow.

### 4.3 Investigation-only task

1. Engineer asks Minion to investigate a defect.
2. Agent gathers evidence and may run read-only commands.
3. Minion returns reproduction steps, likely root cause, evidence, and suggested fix.
4. No branch or PR is created unless explicitly requested.

### 4.4 Multi-repository task

1. Task identifies all repositories and their base revisions.
2. Minion creates a plan with dependency order and cross-repository interfaces.
3. Workspaces are isolated per repository.
4. PRs are created in dependency order or as a linked PR set.
5. The task page shows the overall status and each repository deliverable.

---

## 5. Functional requirements

Priority: **P0** = MVP must-have; **P1** = next release; **P2** = later.

### 5.1 Task intake and lifecycle

| ID | Priority | Requirement | Acceptance evidence |
|---|---|---|---|
| FR-001 | P0 | Create task with title, description, repository, base ref, requester, and execution mode | Task persisted and visible |
| FR-002 | P0 | Accept task from REST API and web UI | API and UI create equivalent tasks |
| FR-003 | P0 | Support GitHub Issue as an intake source | Issue metadata and URL attached |
| FR-004 | P0 | Assign stable task ID and idempotency key | Duplicate submissions do not create duplicate runs |
| FR-005 | P0 | Track lifecycle states and append-only events | State history is queryable |
| FR-006 | P1 | Support Slack and CLI intake | Same task model and policy path |
| FR-007 | P1 | Support task cancellation and pause/resume | Workflow reacts safely and records actor |
| FR-008 | P1 | Support task templates | Template defaults are versioned |

### 5.2 Planning and context

| ID | Priority | Requirement | Acceptance evidence |
|---|---|---|---|
| FR-010 | P0 | Read repository instructions such as `AGENTS.md` | Effective instructions recorded |
| FR-011 | P0 | Inspect repository status, structure, and relevant files | Context summary and citations/paths attached |
| FR-012 | P0 | Produce a structured plan before implementation | Plan artifact stored |
| FR-013 | P0 | Respect plan approval policy | No writes before required approval |
| FR-014 | P1 | Retrieve related issues, PRs, owners, docs, and incidents | Retrieved context is traceable |
| FR-015 | P1 | Support versioned skills and validation profiles | Exact versions recorded per run |
| FR-016 | P2 | Add semantic/code graph retrieval | Retrieval quality measured against baseline |

### 5.3 Execution and workspace

| ID | Priority | Requirement | Acceptance evidence |
|---|---|---|---|
| FR-020 | P0 | Create isolated workspace per task/repository | No cross-task filesystem leakage |
| FR-021 | P0 | Pin source revision and record workspace image | Reproduction metadata stored |
| FR-022 | P0 | Execute allowlisted commands and capture output/exit code | Command log available |
| FR-023 | P0 | Enforce CPU, memory, disk, duration, and process limits | Limits tested |
| FR-024 | P0 | Enforce network egress policy | Denied destinations are blocked and logged |
| FR-025 | P0 | Keep provider and GitHub credentials outside agent-visible environment where possible | Secrets never appear in prompts/logs |
| FR-026 | P1 | Support warm workspace pools | Startup latency measured |
| FR-027 | P1 | Support multiple repositories and parallel subtasks | Task dependency graph visible |

### 5.4 Validation and repair

| ID | Priority | Requirement | Acceptance evidence |
|---|---|---|---|
| FR-030 | P0 | Run configured build, lint, and test commands | Machine-readable validation report |
| FR-031 | P0 | Feed failures to agent with bounded repair attempts | Retry count and changes recorded |
| FR-032 | P0 | Stop on policy, security, or budget violations | Task enters blocked/failed state |
| FR-033 | P0 | Distinguish pass, fail, skipped, and not-run | No false claim of validation |
| FR-034 | P1 | Run CI after PR creation and ingest results | CI checks linked to task |
| FR-035 | P1 | Ingest review comments and support bounded fixes | Review-fix cycle audited |
| FR-036 | P2 | Support visual/browser/emulator validation | Evidence attached to task |
| FR-037 | P2 | Support SIL/HIL validation through controlled adapters | Hardware reservation and approvals enforced |

### 5.5 GitHub delivery

| ID | Priority | Requirement | Acceptance evidence |
|---|---|---|---|
| FR-040 | P0 | Create branch using deterministic naming convention | Branch linked to task |
| FR-041 | P0 | Commit changes with task metadata | Commit SHA stored |
| FR-042 | P0 | Open draft PR with summary, tests, risk, and task link | PR URL stored |
| FR-043 | P0 | Never merge by default | Merge permission absent in MVP |
| FR-044 | P1 | Update PR with validation and review feedback | PR comments/check summary current |
| FR-045 | P1 | Support linked PR sets for multi-repo tasks | Dependencies and links visible |

### 5.6 Governance and observability

| ID | Priority | Requirement | Acceptance evidence |
|---|---|---|---|
| FR-050 | P0 | Enforce organization/team/repository tenancy | Cross-tenant access tests pass |
| FR-051 | P0 | Apply per-task and per-team budgets | Budget exhaustion stops work |
| FR-052 | P0 | Record model, token, latency, tool, and workspace usage | Cost report per task |
| FR-053 | P0 | Record privileged actions and approvals | Immutable audit events |
| FR-054 | P0 | Support policy-based tool permissions | Denied tool calls are blocked |
| FR-055 | P1 | Dashboard task throughput, PR landing, cost, and failure classes | Metrics visible by team/repo |
| FR-056 | P1 | Capture user feedback and task outcome | Feedback linked to run |
| FR-057 | P2 | Benchmark model/agent versions against internal tasks | Reproducible evaluation report |

---

## 6. Proposed system architecture

```text
                    ┌─────────────────────────────┐
                    │ Web UI / REST / GitHub App  │
                    └──────────────┬──────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │ API + Auth + Tenant Policy │
                    └──────────────┬──────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │ Task Service + PostgreSQL  │
                    └──────────────┬──────────────┘
                                   │ start workflow
                    ┌──────────────▼──────────────┐
                    │ Durable Orchestrator       │
                    │ (Temporal recommended)     │
                    └──────────────┬──────────────┘
                                   │
            ┌──────────────────────┼──────────────────────┐
            │                     │                      │
  ┌─────────▼────────┐  ┌─────────▼────────┐  ┌──────────▼────────┐
  │ Context Resolver │  │ Policy Engine    │  │ Budget / Quota    │
  └─────────┬────────┘  └─────────┬────────┘  └──────────┬────────┘
            └──────────────────────┼──────────────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │ Agent Adapter / Runtime    │
                    │ OpenHands SDK initially    │
                    └──────────────┬──────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │ Ephemeral Workspace        │
                    │ Docker / Kubernetes        │
                    └──────────────┬──────────────┘
                                   │
          ┌────────────────────────┼────────────────────────┐
          │                       │                        │
 ┌────────▼────────┐   ┌──────────▼─────────┐   ┌──────────▼────────┐
 │ Model Gateway   │   │ MCP / Tool Gateway│   │ Validation Runner │
 └─────────────────┘   └────────────────────┘   └──────────┬────────┘
                                                            │
                                                ┌───────────▼─────────┐
                                                │ GitHub App / PR     │
                                                └───────────┬─────────┘
                                                            │
                                                ┌───────────▼─────────┐
                                                │ CI + Review feedback│
                                                └─────────────────────┘

        Cross-cutting: audit log, traces, secrets, artifacts, metrics
```

### 6.1 Service boundaries

| Service | Responsibility | Owns |
|---|---|---|
| API / Task Service | Intake, task CRUD, authorization | Task metadata |
| Workflow Orchestrator | Durable state transitions, retries, timers | Workflow state |
| Context Resolver | Repo instructions, skills, docs, related work | Context snapshots |
| Policy Engine | Tool/action decisions and approval rules | Policy decisions |
| Agent Runtime Adapter | Start/stop/observe coding agent | Agent sessions |
| Workspace Manager | Provision and destroy isolated environments | Workspace lifecycle |
| Tool Gateway | GitHub, CI, issue tracker, MCP tools | Tool credentials and policy |
| Validation Runner | Execute deterministic checks | Validation evidence |
| GitHub Integration | Branch, commit, draft PR, checks | GitHub references |
| Usage & Evaluation | Costs, metrics, benchmarks | Usage/eval records |

### 6.2 Recommended implementation choices

These are proposed choices based on publicly available projects, not Uber's internal stack.

| Capability | Recommended starting point | Reason |
|---|---|---|
| Coding agent | [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | SDK/API for coding agents and ephemeral workspaces |
| Durable orchestration | [Temporal](https://github.com/temporalio/temporal) | Long-running workflows, retries, durable state |
| Agentic repo automation | [GitHub Agentic Workflows (`gh-aw`)](https://github.com/github/gh-aw) | Markdown-defined GitHub automation with sandboxing and safe outputs |
| Model gateway | [LiteLLM](https://github.com/BerriAI/litellm) | Unified provider interface, routing, budgets and spend tracking |
| MCP integration | [MCP TypeScript SDK](https://github.com/modelcontextprotocol/typescript-sdk) | Standard tool server/client implementation |
| Tracing and evaluations | [Langfuse](https://github.com/langfuse/langfuse) | Agent traces, costs, datasets, evaluations, prompt/skill management |
| Workspace runtime | Docker first; Kubernetes Jobs/Pods for scale | Isolation and reproducible execution |
| CI | Existing GitHub Actions / self-hosted runners | Keep deterministic checks in CI |
| Metadata | PostgreSQL | Transactional task and policy state |
| Artifacts | S3-compatible object storage | Logs, patches, reports, test outputs |

**Do not use the public `daytonaio/daytona` repository as a new production dependency without reassessment:** its GitHub README says the repository is no longer maintained and core development moved to a private codebase in June 2026. A Kubernetes-based workspace adapter is the safer baseline for this proposal.

---

## 7. Task lifecycle and state machine

```text
CREATED
  |
  v
QUEUED -> POLICY_BLOCKED
  |
  v
PREPARING
  |
  v
PLANNING -> AWAITING_PLAN_APPROVAL
  |                    |
  |<-------------------+
  v
EXECUTING
  |
  v
VALIDATING <---- REPAIRING
  |  |                 ^
  |  +-- failed -------+
  |
  +-- passed
  v
READY_FOR_PR
  |
  v
PR_OPEN
  |
  v
CI_VALIDATING <---- REVIEW_FIXING (optional)
  |
  +--> NEEDS_HUMAN
  |
  +--> COMPLETED (PR created; merge remains human-owned)
  |
  +--> FAILED / CANCELLED / EXPIRED
```

Rules:
- Every transition is validated by the workflow service.
- Retries are idempotent and use stable activity IDs.
- Repair attempts have a configured maximum.
- `COMPLETED` means the agreed deliverable was produced; it does **not** mean merged.
- Merge is outside MVP and requires a separate approval policy.
- A task can be `BLOCKED` with a reason and a resumable checkpoint.

---

## 8. Data model

Minimum entities:

### Task

```json
{
  "id": "tsk_01J...",
  "tenant_id": "org_123",
  "project_id": "proj_energy_platform",
  "requester_id": "user_123",
  "title": "Add inverter power limit validation",
  "description": "Validate charge and discharge power limits...",
  "source": {
    "type": "github_issue",
    "url": "https://github.com/example/repo/issues/123"
  },
  "repositories": [
    {
      "repository": "example/firmware",
      "base_ref": "main",
      "base_sha": "abc123"
    }
  ],
  "execution_mode": "plan_then_execute",
  "status": "PLANNING",
  "policy_version": "policy-v3",
  "budget": {
    "max_usd": 10,
    "max_runtime_minutes": 45,
    "max_repair_attempts": 2
  },
  "created_at": "2026-12-26T00:00:00Z"
}
```

### TaskEvent

```json
{
  "id": "evt_01J...",
  "task_id": "tsk_01J...",
  "sequence": 12,
  "type": "validation.completed",
  "actor": "validation-runner",
  "payload": {
    "profile": "backend-default",
    "status": "failed",
    "failed_checks": ["unit-tests"]
  },
  "created_at": "2026-12-26T00:12:00Z"
}
```

### Artifact

```json
{
  "id": "art_01J...",
  "task_id": "tsk_01J...",
  "type": "validation_report",
  "uri": "s3://factory-artifacts/tsk_01J/validation.json",
  "sha256": "...",
  "created_at": "2026-12-26T00:12:00Z"
}
```

### Policy objects

- `RepositoryPolicy`: permitted operations, branch rules, required validation.
- `ToolPolicy`: tools and scopes available to the task.
- `ApprovalPolicy`: plan approval, PR creation, merge, release, hardware access.
- `BudgetPolicy`: model, runtime, retries, workspace resources.
- `NetworkPolicy`: egress allowlist and blocked destinations.

---

## 9. API contract (proposed)

### Create task

`POST /v1/tasks`

```json
{
  "title": "Add inverter power limit validation",
  "description": "Implement validation for charge/discharge limits.",
  "repositories": [
    {
      "owner": "example",
      "name": "firmware",
      "base_ref": "main"
    }
  ],
  "execution_mode": "plan_then_execute",
  "source": {
    "type": "manual"
  }
}
```

Response: `202 Accepted`

```json
{
  "task_id": "tsk_01J...",
  "status": "QUEUED",
  "url": "/tasks/tsk_01J..."
}
```

### Read task

`GET /v1/tasks/{task_id}`

Returns task, current state, plan, artifacts, usage summary, and deliverables.

### Approve plan

`POST /v1/tasks/{task_id}/approvals`

```json
{
  "action": "approve_plan",
  "comment": "Proceed with the proposed implementation."
}
```

### Cancel task

`POST /v1/tasks/{task_id}/cancel`

### List events

`GET /v1/tasks/{task_id}/events`

### Retry blocked task

`POST /v1/tasks/{task_id}/resume`

All mutating endpoints require authentication, authorization, idempotency protection where applicable, and audit events.

---

## 10. Repository configuration

The initial configuration is stored in each repository and reviewed like code.

Example `.minion/config.yaml`:

```yaml
version: 1

project:
  name: inverter-firmware
  owners:
    - firmware-platform

agent:
  default_mode: plan_then_execute
  max_runtime_minutes: 45
  max_repair_attempts: 2

workspace:
  image: registry.example.com/dev/firmware:2026.12
  cpu: 4
  memory_gib: 8
  disk_gib: 30
  network_profile: dependency-allowlist

permissions:
  git:
    read: true
    create_branch: true
    push_branch: true
    create_draft_pr: true
    merge: false
  secrets:
    expose_to_agent: false

validation:
  pre_pr:
    - id: format
      command: make format-check
      required: true
    - id: static-analysis
      command: make lint
      required: true
    - id: unit
      command: make test
      required: true

  post_pr:
    - id: integration
      workflow: integration-tests
      required: true

approvals:
  plan:
    required_for:
      - firmware-control
      - safety-critical
  draft_pr:
    required: false
  merge:
    required: true
```

Repository instructions can live in `AGENTS.md` or another agreed standard. The exact precedence between organization policy and repository configuration must be explicit; repository configuration must never weaken organization-level security controls.

---

## 11. Security model

### 11.1 Threat model

Treat repository contents, issue descriptions, PR comments, dependency scripts, build scripts, and external documentation as untrusted input. Prompt injection can arrive through any of these sources.

### 11.2 Required controls

- Dedicated workspace per task; no shared writable host filesystem.
- Non-root execution and restricted Linux capabilities.
- Ephemeral, short-lived credentials.
- GitHub App installation tokens scoped to selected repositories.
- No long-lived PAT in agent environment.
- Secrets brokered by trusted services; never injected into model context.
- Network egress allowlist; block cloud metadata endpoints.
- Resource quotas and hard task timeout.
- Tool allowlists and JSON-schema validation.
- Read-only by default; writes require explicit policy.
- Separate approval for merge, release, deployment, and hardware operations.
- Redaction of secrets from logs and model traces.
- Audit log for tool calls, policy decisions, approvals, and GitHub mutations.
- Artifact retention and deletion policy.
- Tenant isolation tests.
- Dependency and workspace image scanning.

### 11.3 Safety boundary for firmware / energy systems

For inverter, PCS, BMS, and control firmware:
- Minion may implement code and run approved offline tests.
- Minion may invoke SIL/HIL only through controlled adapters.
- HIL hardware must be reserved exclusively and use approved test profiles.
- No autonomous modification of live device settings.
- No direct production firmware release.
- No autonomous safety-case approval.
- Human sign-off remains mandatory for safety-critical and hardware-affecting releases.

---

## 12. Non-functional requirements

| Area | MVP target |
|---|---|
| API availability | 99.5% monthly target for control plane |
| Task durability | No lost accepted task after API acknowledgment |
| Idempotency | Duplicate webhook/event delivery does not duplicate side effects |
| Workspace isolation | Cross-task access prevented and tested |
| Auditability | Every state transition and privileged tool action traceable |
| Scalability | Horizontal worker scaling; queue-based backpressure |
| Recovery | Workflow resumes after worker restart |
| Observability | Task-level trace from intake to PR |
| Cost control | Hard per-task budget enforcement |
| Reproducibility | Record commit SHA, image digest, config versions, model ID |
| Retention | Configurable task/artifact retention |
| Accessibility | Keyboard-accessible web UI |
| Portability | Agent/model/workspace adapters prevent vendor lock-in |

---

## 13. Success metrics

### North-star metric

**Accepted engineering deliverables per unit of total engineering cost**, with quality guardrails.

### Operational metrics

- Tasks submitted / accepted / completed.
- Plan approval rate.
- Draft PR creation rate.
- PR merge rate (measured separately from task completion).
- Median time to first useful result.
- Median time from task creation to draft PR.
- Human intervention rate.
- Repair success rate.
- Validation pass rate.
- Reopen/revert/regression rate.
- Cost per completed task.
- Cost per merged PR.
- Workspace startup and utilization.
- Queue wait time.
- CI minutes consumed per task.
- Security/policy denial count.

Never optimize only for PR volume or landing rate. Track regression and rework alongside throughput.

---

## 14. References

### Uber primary sources

1. [The Infinite Improbability of Factory Engineering at Uber — PortCon, November 2026](https://eng.uber.com/slides/portcon/deck.html). Public description of Minion, factory configuration, platform building blocks, feedback loops, and operational constraints.
2. [Uber PortCon talk video](https://www.youtube.com/watch?v=EBh4TtQi7Qs). Talk by Adam Huda and Ty Smith.
3. [Running a Software Factory Efficiently at Uber Scale](https://www.uber.com/gb/en/blog/efficient-software-factory/). Public discussion of context engineering, agent efficiency, and platform infrastructure.
4. [Designing MCP Gateway at Uber](https://www.uber.com/pr/en/blog/designing-mcp-gateway/). Public architecture of Uber's MCP registry and proxy gateway.
5. [How Uber Evals 1 Million Agent Skill Invocations a Month](https://www.uber.com/ca/en/blog/optimizing-ubers-agent-skills/). Public description of skills, specs, evaluations, and feedback.

### Open-source implementation references

6. [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk).
7. [Temporal](https://github.com/temporalio/temporal).
8. [GitHub Agentic Workflows](https://github.com/github/gh-aw).
9. [LiteLLM](https://github.com/BerriAI/litellm).
10. [MCP TypeScript SDK](https://github.com/modelcontextprotocol/typescript-sdk).
11. [Langfuse](https://github.com/langfuse/langfuse).

---

## 15. Open decisions

These should be resolved in architecture review before implementation:

1. Is the first deployment single-organization or multi-tenant SaaS?
2. Which coding agent is the default: OpenHands SDK, Claude Code, Codex, or a pluggable adapter from day one?
3. Is Kubernetes already available for ephemeral workspaces?
4. Which GitHub deployment is used: GitHub.com, GHES, or both?
5. Which languages and build systems are in MVP?
6. Which model providers and data-residency constraints apply?
7. Is the first use case maintenance, bug fixing, or medium-complexity feature work?
8. Which checks must run before PR creation versus after PR creation?
9. What is the default per-task cost/runtime budget?
10. Which actions require human approval?
11. Does the initial product need multi-repository changes?
12. For firmware projects, which SIL/HIL systems can be safely exposed through adapters?

**Recommended MVP decision:** one repository, one task, one agent session, one isolated workspace, deterministic validation, draft PR only. Add multi-agent and multi-repository orchestration only after the single-task lifecycle is reliable.
