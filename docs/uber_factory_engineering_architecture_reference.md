# Uber Factory Engineering — Architecture Reference
## Factory Config, Platform Capabilities and Platform Infrastructure

**Primary source:** [Uber PortCon 2026 — The Infinite Improbability of Factory Engineering at Uber](https://eng.uber.com/slides/portcon/deck.html), especially the software factory building-blocks slide (slide 8 in the 29-slide deck; slide number may appear as 9 in some presentation navigation/context).

This document isolates the architecture taxonomy and the implementation lessons relevant to designing a Factory Agent platform.

---

## 1. Factory Config

**Ownership:** teams and repositories.  
**Placement:** kept with the code and version-controlled.

| Component | Role | Typical content / responsibility |
|---|---|---|
| Instructions File (`AGENTS.md`) | Gives agents repository-specific operating context | Project structure, conventions, commands, constraints, workflow guidance |
| Review Rules | Defines team-specific review expectations | Correctness rules, domain invariants, forbidden patterns, severity guidance |
| Team Skills | Encodes repeatable team workflows and domain knowledge | Task playbooks, domain procedures, specialized checks and reusable prompts/tools |
| Validation Config | Defines how the repository validates changes | Lint, tests, typecheck, coverage, build and custom validation commands |

The preceding slide also mentions team context, team memory, meetings/chats, feature specifications and project token budgets as team-provided context or configuration.

**Design principle:** factory configuration should be code-adjacent, reviewable, auditable and independently changeable by the owning team.

## 2. Platform Capabilities

**Ownership:** centrally managed factory platform.  
**Role:** functional services and workflows consumed by product engineering teams.

| Component | Role | Important characteristics |
|---|---|---|
| Minion | Factory agent | Plans, builds and verifies engineering changes |
| Workflows | Long-running orchestration | Durable multi-step workflows that span tools and external waits |
| Tenancy | Isolation and organization | Models teams, projects and features |
| Validation Policies | Central policy layer | Applies platform-level validation requirements |
| AI Review | Automated code review | Produces structured findings, severity and source attribution |
| Auto-Fix | Automated repair | Repairs eligible failures under policy and verification |
| Scheduled Loops | Recurring automation | Runs maintenance and other scheduled workflows |
| Self-Improvement Loops | Factory optimization | Converts paper cuts, review history and evaluation into improvements |

The deck also describes related platform-managed functions:
- Self-Healing CI
- Workflow Orchestration
- Model Selection
- Risk-Gated Landing
- Change Orchestration (exploring)

**Design principle:** expose complete engineering capabilities, not merely a collection of raw agent tools.

## 3. Platform Infrastructure

**Ownership:** shared platform engineering.  
**Role:** reusable technical foundations used by multiple capabilities.

| Component | Role | Notes from the deck |
|---|---|---|
| Model Gateway | Model access and routing | Enforces budgets; managed factory can use UberBench for best-value model selection |
| MCP Gateway | Tool access | Unified access to tools |
| Agent Runtimes | Agent execution | Runs and manages agent processes |
| Devpods | Development environments | Cloud development environments |
| Emulator & Simulator Grid | Test and simulation capacity | Supports platform/device-specific validation |
| Web Browsers | Browser interaction | Enables web-based workflows |
| Context Graph | Connected engineering context | Context relationships for factory tasks |
| Knowledge Bases | Persistent knowledge retrieval | Engineering knowledge available to agents |
| Skills Marketplace | Skill discovery and distribution | Distinct from team-authored skills stored/configured in repositories |
| UberBench | Model/agent evaluation | Repository-specific coding benchmark informs model selection |
| Cost Governance | Usage and budget control | Budgets, usage tracking and cost accountability |
| Agent Guardrails | Safety and policy enforcement | Constrains agent operations |
| Agent Identity | Agent identity and access | Marked “in progress” |
| Self-Repairing Main | Main-branch health automation | Marked “in progress” |
| Risk-Gated Landing | Risk-based merge approval | Marked “rolling out” |

## 4. Ownership boundary

| Question | Factory Config | Platform Capabilities | Platform Infrastructure |
|---|---|---|---|
| Who owns it? | Product/team engineers | Factory product/platform | Platform infrastructure teams |
| What changes most often? | Team rules, context, workflows | Workflow behavior and policies | Shared service capabilities |
| Where does it live? | Repository / team config | Factory service/API/UI | Shared services |
| What does it define? | What the team wants and permits | What the factory can do | How the platform executes it |
| Example | “Run these tests and enforce this domain rule” | “Review this PR and repair eligible CI failures” | “Provide model access, sandbox, tools and identity” |

## 5. Important distinctions

### Team Skills vs Skills Marketplace
- **Team Skills** are the team's actual reusable instructions/workflows.
- **Skills Marketplace** is the platform mechanism to discover, distribute and manage skills.

### Validation Config vs Validation Policies
- **Validation Config** defines repository-specific commands and checks.
- **Validation Policies** are centrally managed rules about which validation requirements apply.

### Minion vs Agent Runtime
- **Minion** is a factory capability/agent product.
- **Agent Runtimes** are infrastructure used to execute agents.

### UberBench vs Model Gateway
- **UberBench** evaluates models against relevant repository tasks.
- **Model Gateway** routes model requests and enforces model/budget policy.
- In the managed-factory mode, benchmark results can inform model selection.

---

## 6. Related engineering loops

| Loop | Main responsibility | Typical inputs | Outputs |
|---|---|---|---|
| Inner loop | Fast checks before push | Agent changes, local validation config | Fast pass/fail and local repair |
| PR loop | Integrated verification | Pushed PR | CI result, possible Auto-Fix |
| Review loop | Code-quality and correctness review | Changed lines, global/team skills | Findings with severity and source |
| Approval loop | Risk decision | Review, CI, security, blast radius, team policy | Human or eligible automated approval |
| Merge loop | Keep main healthy | Approved PRs and queue pressure | Verified main |
| Post-merge loop | Validate production behavior | Deployed change | E2E, beta/dogfood, experiments and rollout signals |

## 7. Self-improvement loops

| Loop | How it works | Output |
|---|---|---|
| Paper cuts | Automatically capture friction, store, triage, fix and replay | Tool/workflow improvements |
| Review rules | Mine review history and incidents; generate and adversarially test rule changes; replay historical incidents; open human-reviewed PR | Better rules, linters and skills |
| UberBench | Convert merged PRs into repository-specific tasks; hide tests and history; gate and grade | Repository-aware model rankings |

## 8. Suggested mapping to an independent Factory Agent

The following is a design mapping, not a claim about Uber's internal implementation.

| Uber concept | Suggested Factory Agent module |
|---|---|
| Factory Config | Git-native `factory.yaml`, `AGENTS.md`, skills and validation manifests |
| Minion | Task planner/executor agent |
| Workflows | Durable workflow engine with checkpoints, retries, cancellation and event history |
| Tenancy | Organization/team/project/feature namespace and policy isolation |
| Validation Policies | Policy engine and validation profiles |
| AI Review | Read-only review harness with structured findings |
| Auto-Fix | Constrained repair worker plus independent verifier |
| Scheduled Loops | Scheduler and recurring workflow definitions |
| Self-Improvement | Paper-cut intake, rule-evolution pipeline and benchmark runner |
| Model Gateway | Provider/model abstraction, routing, budgets and audit |
| MCP Gateway | Tool registry, permissions, quotas and usage accounting |
| Agent Runtimes | Runtime adapter for local and cloud execution |
| Devpods | Ephemeral isolated workspaces (for example, E2B or local sandbox backends) |
| Simulator Grid | Pluggable hardware/software simulator adapters |
| Context Graph | Lightweight indexed relationships among repos, services, owners, issues and artifacts |
| Knowledge Bases | Searchable docs, runbooks and engineering memory |
| Skills Marketplace | Versioned skill registry, discovery and distribution |
| UberBench | Repository-specific benchmark and model-selection data |
| Cost Governance | Per-team/project/run budgets, usage ledger and approval workflow |
| Agent Guardrails | Permission scopes, command policy, network policy and human gates |
| Agent Identity | Workload identity and scoped credentials |
| Risk-Gated Landing | Risk scoring, policy eligibility and commit-bound approval |
| Self-Repairing Main | Queue shaping, batched verification and repair workflow |

## 9. Implementation principles distilled from the deck

1. **Git-native team config:** teams should own and review their instructions, skills and validation definitions.
2. **Durable orchestration:** engineering workflows last longer than a single model call and must handle retries, waits and cancellation.
3. **Reusable infrastructure:** agents should consume shared gateways, runtimes, knowledge and evaluation rather than reimplementing them.
4. **Fast feedback first:** shift cheap, high-signal checks into the inner loop.
5. **Constrained repair:** repair only eligible failures; never delete tests or overwrite author commits; independently verify the result.
6. **Read-only review harness:** restrict shell/write access, scope code access, bound runtime and normalize findings.
7. **Risk-gated autonomy:** bind approvals to an exact commit and retain human-only paths.
8. **Repository-specific evaluation:** benchmark against real historical work while blocking test and Git-history leakage.
9. **Self-observing factory:** collect paper cuts and replay them as regression cases.
10. **Balanced metrics:** optimize cycle time and throughput without sacrificing quality, reliability, security or cost accountability.

---

## Source caveat

This reference is based on the content visible in Uber's PortCon 2026 slide deck. The deck provides architecture categories, examples, selected metrics and rollout labels, but not complete API schemas, deployment diagrams or implementation specifications.
