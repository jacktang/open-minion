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

1. **Replaceable parts** — Keep the factory workflow separate from the agent library, sandbox and model provider.
2. **Isolated execution** — Run repository code only in disposable environments, never on the worker.
3. **Deterministic validation** — Use tests, linters, type checks, and policy checks as quality gates.
4. **Human-in-the-loop** — Require approval for privileged or high-impact operations.
5. **Observable by default** — Capture execution traces, costs, failures, and workflow events.
6. **Lightweight architecture** — Add infrastructure only for a clear need; the MVP runs a CLI, one worker and Temporal.
7. **Auditable delivery** — Maintain a traceable history of tasks, attempts, decisions, and GitHub operations.



---

## MVP

One team, one Python repository, driven from the command line:

```text
minion run https://github.com/OWNER/REPO/issues/123 --plan
minion plan TASK_ID
minion approve TASK_ID
minion status TASK_ID
```

*These commands describe the planned interface. They are not implemented yet.*

- Plans first, with optional approval.
- Edits code with file tools only; the worker never runs repository code.
- Verifies each pushed commit with a GitHub Actions workflow that holds no secrets.
- Makes at most two repair attempts.
- Opens a **draft** pull request with the check results. It never merges.

A web UI and multi-repository support come later.

## Stack

| Concern | Choice |
|---|---|
| Language | Python |
| Agent | Pydantic AI and Pydantic AI Harness |
| Verification | GitHub Actions (E2B sandbox later) |
| Durable workflow | Temporal |
| Task records | DuckDB 2.0 |
| Observability | Logfire |
| Delivery | GitHub |

## Documentation

- [Product requirements](docs/minion-prd.md)
- [Design](docs/DESIGN.md)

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

[MIT](LICENSE)

---

**Open Minion — Factory Agent**

*Build a software factory, not just another coding agent.*