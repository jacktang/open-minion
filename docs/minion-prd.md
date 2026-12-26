# Minion — Product Requirements Document (PRD)

**Version:** 0.1  
**Date:** 2026-12-26  
**Status:** Draft  
**Audience:** Product, engineering, platform, security, QA, and engineering leadership

> This PRD defines a proposed product inspired by public information about Uber's internal Minion and Software Factory. It is not Uber's confidential PRD or a statement of undocumented Uber behavior.

---

## 1. Executive summary

Minion is a background software-engineering product that accepts a task from an engineer and returns a reviewable engineering deliverable. It uses a coding agent inside an isolated workspace, applies repository-specific context and policy, runs deterministic validation, performs bounded repair, and opens a draft pull request with evidence.

The product aims to reduce engineering toil and increase delivery capacity without weakening code quality, security, or release governance.

The first release focuses on a narrow, measurable workflow:

**Issue/task → plan → isolated implementation → validation → bounded repair → draft PR.**

It does not autonomously merge or deploy.

## 2. Problem statement

Engineering teams increasingly use coding agents interactively, but interactive sessions leave important operational gaps:

- Work is tied to an engineer's local machine and availability.
- Background execution is difficult to manage and audit.
- Repository context and team conventions are inconsistently supplied.
- Agents may claim success without reproducible test evidence.
- CI feedback is often disconnected from the agent's execution loop.
- Tool credentials and repository write access are difficult to govern consistently.
- Model cost is measured without tying it to accepted engineering outcomes.
- Teams duplicate agent prompts, scripts, and skills.
- Long-running work can be lost when a session or worker fails.

A managed factory agent should make delegated engineering tasks durable, isolated, policy-controlled, measurable, and reviewable.

## 3. Product vision

Make software engineering delegation a normal, reliable workflow:

- Engineers focus on task intent, constraints, and review.
- Minion manages execution mechanics.
- Existing build/test/CI systems provide deterministic evidence.
- Team-owned configuration captures engineering standards.
- The platform provides common runtime, security, model access, and observability.
- Human engineers retain ownership of architectural and release decisions.

## 4. Goals

### Business goals

1. Reduce time spent on routine engineering tasks.
2. Increase the number of accepted engineering changes per engineer.
3. Improve consistency of validation and PR quality.
4. Make AI engineering spend attributable to outcomes.
5. Establish reusable agent infrastructure for multiple teams.

### User goals

- Delegate a task without keeping a terminal session open.
- Know what the agent plans to change before it changes code when required.
- See progress, logs, test results, and blockers.
- Review a coherent PR rather than a raw patch.
- Stop or cancel a task safely.
- Understand the cost and outcome of each task.

### Platform goals

- Run many independent tasks concurrently.
- Resume long-running tasks after transient failures.
- Enforce tenant, repository, tool, network, and budget policies.
- Support replaceable models and coding-agent runtimes.
- Integrate with GitHub and existing CI.

## 5. Non-goals

- Replacing engineers or code owners.
- Autonomous merge/release in MVP.
- General-purpose chat assistant.
- Full autonomous product management or design.
- Building a new LLM.
- Replacing existing CI, build systems, test frameworks, or code review.
- Direct access to production systems.
- Autonomous changes to safety-critical device behavior.
- Running arbitrary untrusted code on shared infrastructure.

## 6. Target users

| User | Job to be done | Pain point |
|---|---|---|
| Individual contributor | Delegate bounded code task | Interactive agent requires continuous supervision |
| Tech lead | Ensure architecture and quality | Inconsistent context and validation |
| QA engineer | Verify behavior | Test evidence is scattered |
| Platform engineer | Operate agents at scale | Runtime, credentials, cost, and observability fragmentation |
| Engineering manager | Measure impact | Token usage does not explain engineering value |
| Security engineer | Control access | Agent tools and credentials can be over-permissioned |

## 7. Use cases

### MVP use cases

1. Fix a reproducible bug in one repository.
2. Add or update unit tests.
3. Perform a bounded refactor.
4. Update dependencies and repair resulting failures.
5. Implement a small/medium feature from an explicit specification.
6. Investigate an issue and return a report without modifying code.

### Later use cases

- Multi-repository feature implementation.
- Cross-repository migrations.
- Browser and emulator validation.
- Scheduled maintenance.
- CI failure diagnosis and repair.
- Review-comment remediation.
- SIL/HIL test orchestration for embedded/firmware repositories.
- Production incident investigation with read-only telemetry access.

## 8. Product scope and release plan

### Release 0 — Technical foundation

- Agent runtime adapter.
- Local Docker workspace.
- GitHub App integration.
- Basic task API.
- Task event model.
- One validation profile.
- Audit and tracing.

**Exit criteria:** a task can be submitted, executed in isolation, validated, and returned as a draft PR in a development environment.

### Release 1 — MVP

- Web task intake.
- GitHub Issue intake.
- Plan-first mode.
- Repository `AGENTS.md` and `.minion/config.yaml`.
- Durable orchestration.
- Workspace quotas and cleanup.
- Build/lint/unit-test validation.
- Two bounded repair attempts by default.
- Draft PR creation.
- Task detail page with logs, plan, evidence, and usage.
- Per-task budget.
- No merge permission.

**Exit criteria:** pilot teams complete agreed task classes with measurable quality and cost.

### Release 2 — Team platform

- Team and project tenancy.
- Versioned skills.
- Policy administration.
- Model routing.
- CI status ingestion.
- Review-comment feedback.
- Usage dashboards.
- Multi-repository task support.
- Warm workspaces.

### Release 3 — Factory expansion

- Scheduled maintenance.
- Specialized agents or agent profiles.
- Benchmark harness.
- Context graph.
- Browser/emulator validation.
- Controlled SIL/HIL adapters.
- Risk-gated landing experiments, subject to separate approval.

## 9. Functional requirements and acceptance criteria

| ID | Requirement | Acceptance criteria |
|---|---|---|
| PRD-001 | Create a task | User can submit title, description, repo, base ref, mode |
| PRD-002 | Plan task | Agent returns structured plan with files/modules, risks, checks |
| PRD-003 | Approve plan | User can approve/reject; execution respects decision |
| PRD-004 | Isolate execution | Every task receives a dedicated workspace |
| PRD-005 | Load repo context | Agent reads applicable instructions and records version/hash |
| PRD-006 | Execute changes | Agent can edit, build, test, and inspect results |
| PRD-007 | Validate | Configured deterministic checks run and produce machine-readable results |
| PRD-008 | Repair | Agent can retry failed checks within configured limits |
| PRD-009 | Stop safely | Cancellation stops workflow and cleans workspace |
| PRD-010 | Open draft PR | PR includes summary, tests, risks, and task URL |
| PRD-011 | Audit | Every privileged action and approval is recorded |
| PRD-012 | Budget | Task stops or asks for approval when budget is exhausted |
| PRD-013 | Observability | User can inspect task state, logs, artifacts, cost |
| PRD-014 | No autonomous merge | MVP service account lacks merge permission |
| PRD-015 | Failure reporting | Task explains failure, blocker, or missing permission without claiming success |

### PR quality requirements

A PR created by Minion must include:
- Problem statement.
- Implementation summary.
- Files/components changed.
- Tests executed and actual outcomes.
- Checks not executed and reasons.
- Known risks and assumptions.
- Link to originating task.
- Agent/model/runtime metadata in a non-sensitive form.

## 10. UX requirements

### Main screens

1. **Task creation**
   - Task title and description.
   - Repository and base branch.
   - Execution mode: investigate, plan-first, execute.
   - Optional budget and task template.

2. **Task detail**
   - Current lifecycle state.
   - Plan and approval action.
   - Activity timeline.
   - Agent progress summary.
   - Validation results.
   - Artifacts and PR link.
   - Cost and runtime.
   - Cancel / resume actions.

3. **Team configuration**
   - Repository registration.
   - Validation profiles.
   - Skills.
   - Tool permissions.
   - Budget defaults.
   - Approval policies.

4. **Factory dashboard**
   - Task volume and completion.
   - PR creation and merge outcomes.
   - Failure categories.
   - Cost per task / merged PR.
   - Queue and workspace utilization.
   - Human intervention rate.

### UX principles

- Always show the actual state; never simulate progress.
- Separate agent narrative from machine-verified evidence.
- Show a clear distinction between `task completed`, `PR created`, and `PR merged`.
- Make cancellation and human escalation obvious.
- Do not hide skipped tests or failed checks.
- Show which policy blocked an action.

## 11. Workflow requirements

The task lifecycle is:

`CREATED → QUEUED → PREPARING → PLANNING → [APPROVAL] → EXECUTING → VALIDATING ↔ REPAIRING → READY_FOR_PR → PR_OPEN → CI_VALIDATING → COMPLETED`

Terminal or exceptional states:
- `FAILED`
- `CANCELLED`
- `BLOCKED`
- `EXPIRED`
- `NEEDS_HUMAN`

The workflow must:
- Persist state outside the agent process.
- Be idempotent under webhook and worker retries.
- Support timeouts and cancellation.
- Bound repair attempts.
- Preserve logs and artifacts.
- Distinguish transient failures from permanent/policy failures.

## 12. Security, privacy, and compliance requirements

- GitHub App with selected-repository installation and minimal permissions.
- No organization-wide write access by default.
- No merge permission in MVP.
- No long-lived user PAT inside workspaces.
- Secret broker; credentials not exposed in prompts or logs.
- Isolated workspaces with network egress controls.
- Prompt injection treated as untrusted data.
- Repository scripts and dependencies treated as executable untrusted code.
- Audit trail for every privileged action.
- Data retention and deletion controls.
- Tenant isolation.
- Configurable model provider and data residency.
- Human approval for production, release, and hardware-affecting actions.

## 13. Reliability and performance requirements

- API returns task ID quickly; execution is asynchronous.
- Accepted tasks are durable.
- Worker restarts do not lose task state.
- Duplicate webhook deliveries are idempotent.
- Workspace cleanup runs after success, failure, cancellation, and expiry.
- Backpressure prevents queue overload.
- Task and workspace limits are configurable by team.
- A task has a hard maximum runtime and spend budget.
- Artifacts are content-addressed or checksum-verified.

## 14. Metrics and launch criteria

### North-star

Accepted engineering deliverables per unit of engineering cost, with quality guardrails.

### Pilot metrics

- Task completion rate.
- Draft PR creation rate.
- PR acceptance / merge rate.
- Median time to draft PR.
- Human intervention rate.
- Validation pass rate.
- Repair success rate.
- Cost per completed task.
- Cost per merged PR.
- Regression/revert rate.
- CI minutes per task.
- Security and policy violations.

### Suggested pilot launch gates

These are proposed targets to calibrate with pilot teams, not external benchmarks:

- 100% of task runs have traceable task IDs and audit events.
- 100% of workspaces are isolated and cleaned up.
- 100% of PRs report tests actually run and checks skipped.
- 0 autonomous merges in MVP.
- At least 80% of accepted tasks reach a clear terminal state (completed, blocked, or failed) without manual platform intervention.
- No critical security findings in the pre-production review.
- Pilot task classes show no material increase in regression/revert rate versus the team's baseline.

## 15. Dependencies

- GitHub App registration and repository permissions.
- Coding-agent runtime and model-provider access.
- Container/Kubernetes infrastructure.
- Durable workflow engine.
- PostgreSQL and object storage.
- Secret manager.
- Existing build/test commands and CI workflows.
- Security review and workspace threat model.
- Pilot repositories and task dataset.

## 16. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Agent produces plausible but incorrect code | Regressions | Deterministic tests, review, narrow task scope |
| Prompt injection via repo/issues | Secret exfiltration or unsafe actions | Treat content as untrusted; sandbox and tool policy |
| CI queue overload | Slower engineering delivery | Pre-PR inner-loop validation, concurrency limits |
| Cost runaway | Poor economics | Hard budgets, model routing, task caps |
| Workspace escape | Infrastructure compromise | Strong isolation, non-root, network policy |
| Incorrect task completion status | Loss of trust | State derived from evidence, not agent claims |
| Model/provider outage | Task failures | Retry policy, provider fallback where safe |
| Poor repo instructions | Repeated failure | Config validation, trace-driven improvements |
| Too many agents too early | Complexity | Start with one agent/runtime and clear workflow |

## 17. Open questions

1. Which repositories and languages are in the pilot?
2. Which task category has the highest value and lowest risk?
3. Is Kubernetes available, or should MVP use Docker workers?
4. Which coding agent and model providers are approved?
5. What are the maximum per-task runtime and spend?
6. Which validation commands are authoritative?
7. Who owns repository instructions and skills?
8. Is GitHub.com or GHES the target?
9. What source-code and prompt data may be sent to external model providers?
10. What is the required retention period for prompts, logs, and artifacts?

## 18. References

- [Uber PortCon 2026: The Infinite Improbability of Factory Engineering](https://eng.uber.com/slides/portcon/deck.html)
- [Uber: Running a Software Factory Efficiently at Uber Scale](https://www.uber.com/gb/en/blog/efficient-software-factory/)
- [Uber: Designing MCP Gateway](https://www.uber.com/pr/en/blog/designing-mcp-gateway/)
- [Uber: How Uber Evals 1 Million Agent Skill Invocations a Month](https://www.uber.com/ca/en/blog/optimizing-ubers-agent-skills/)
- [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk)
- [Temporal](https://github.com/temporalio/temporal)
- [GitHub Agentic Workflows](https://github.com/github/gh-aw)
- [LiteLLM](https://github.com/BerriAI/litellm)
- [MCP TypeScript SDK](https://github.com/modelcontextprotocol/typescript-sdk)
- [Langfuse](https://github.com/langfuse/langfuse)
