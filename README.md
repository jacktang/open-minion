# Open Minion — Factory Agent

**An open-source, AI-native software factory for turning engineering tasks into verified, reviewable pull requests.**

Open Minion is a lightweight **Factory Agent** platform that orchestrates AI coding agents, isolated development environments, automated validation, and GitHub delivery.

Instead of treating an AI agent as a standalone coding assistant, Open Minion treats software development as an end-to-end engineering workflow:

**Task → Plan → Code → Test → Review → Pull Request**

The goal is to make AI-driven software development repeatable, observable, controllable, and auditable.

> **Project status:** Early-stage / under development. Architecture and implementation are evolving. Not yet recommended for production use.

---

## Why Open Minion?

AI coding agents are becoming increasingly capable, but using them reliably in engineering teams introduces several challenges:

- **Execution isolation:** Agents need controlled environments to inspect, modify, and test code.
- **Workflow orchestration:** A coding task involves multiple steps, retries, validation, and state transitions.
- **Quality assurance:** Generated code must pass deterministic checks before delivery.
- **Human oversight:** Sensitive operations and important decisions should require approval.
- **Observability:** Teams need visibility into agent runs, tool calls, execution time, and costs.
- **Reproducibility:** Engineering work should be traceable from the original task to the final code changes.

Open Minion provides the factory infrastructure around coding agents, rather than building another coding agent from scratch.

## Core principles

1. **Agent-agnostic orchestration** — Separate the factory workflow from the underlying coding agent and model provider.
2. **Isolated execution** — Run code inside disposable, isolated sandboxes.
3. **Deterministic validation** — Use tests, linters, type checks, and policy checks as quality gates.
4. **Human-in-the-loop** — Require approval for privileged or high-impact operations.
5. **Observable by default** — Capture execution traces, costs, failures, and workflow events.
6. **Lightweight architecture** — Avoid unnecessary infrastructure and distributed-system complexity in the MVP.
7. **Auditable delivery** — Maintain a traceable history of tasks, attempts, decisions, and GitHub operations.



---

## Key capabilities

### 1. Task-driven development

Convert an engineering request into a managed development task.

- Create and track tasks.
- Associate tasks with GitHub repositories.
- Maintain task status and execution history.
- Support retries and bounded repair attempts.
- Preserve task context across execution stages.

### 2. Factory Agent orchestration

Coordinate AI agents through structured workflows.

- Agent execution and tool management.
- Task planning and implementation.
- Context and artifact management.
- Execution limits and retry policies.
- Structured outputs and validation results.

### 3. Isolated development environments

Use E2B to provide isolated environments for coding agents.

- Create disposable sandbox sessions.
- Clone and inspect repositories.
- Modify source code.
- Execute builds and tests.
- Collect patches and execution artifacts.
- Terminate or clean up sandboxes after completion.

Supported deployment profiles are intended to include:

- E2B Cloud.
- E2B Embed / self-hosted deployment where supported.
- Local development environments.

### 4. Automated quality gates

Code generation alone is not sufficient.

Open Minion is designed to validate generated changes using deterministic engineering checks:

- Unit and integration tests.
- Linting and formatting.
- Static analysis.
- Type checking.
- Build verification.
- Configurable project-specific validation.

Failed checks can trigger a bounded repair cycle. Validation results remain associated with the task.

### 5. GitHub delivery

Connect agent execution to the existing software development workflow.

- Create feature branches.
- Commit generated changes.
- Publish patches.
- Create draft pull requests.
- Attach validation results and execution summaries.

**Autonomous merging is not enabled by default.** Pull requests remain subject to normal engineering review and repository protection rules.

### 6. Observability and cost tracking

Use Logfire and OpenTelemetry to make agent execution observable.

Capture:

- Agent and model execution traces.
- Tool calls and failures.
- Sandbox lifecycle events.
- Task duration and retries.
- Token usage and estimated costs.
- Validation outcomes.

Keep high-volume telemetry outside the operational database.



---

## Design philosophy

Open Minion is not intended to become another heavyweight workflow platform.

The initial goal is to combine a small number of focused technologies:

- PydanticAI for agent capabilities.
- Pydantic AI Harness for structured execution.
- E2B for isolated environments.
- DuckDB for lightweight operational persistence.
- Logfire for observability.
- GitHub for engineering collaboration and delivery.

The factory should remain understandable, extensible, and easy to run.

---

## Contributing

Contributions, architecture discussions, bug reports, and feature proposals are welcome.

Before submitting a pull request:

1. Discuss significant architectural changes through an issue.
2. Add or update tests for behavioral changes.
3. Ensure code passes the project's configured quality checks.
4. Document changes to public interfaces and configuration.
5. Avoid introducing mandatory infrastructure without a clear requirement.

Contribution guidelines will be added as the project matures.

---

## License

[MIT]

---

**Open Minion — Factory Agent**

*Build a software factory, not just another coding agent.*