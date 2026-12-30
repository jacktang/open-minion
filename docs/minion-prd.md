# Open Minion: Product Requirements (MVP)

**Version:** 0.2 · **Date:** 2026-12-26 · **Status:** Draft
**Design:** [DESIGN.md](DESIGN.md)

> Inspired by public information about Uber's Minion. This is not an Uber document and does not describe Uber's private implementation.

## 1. Problem

Interactive coding agents tie work to one person's machine and attention. Results are hard to reproduce, success is claimed without evidence, and cost is not linked to accepted changes.

## 2. Product

A developer submits a GitHub Issue from the command line. Open Minion plans the change, edits the code, verifies it in GitHub Actions, makes a bounded number of auto-fixes, and opens a draft pull request with the evidence.

**Users:** one team working in one Python repository.

## 3. MVP use cases

1. Fix a reproducible bug.
2. Add or update tests.
3. Make a bounded refactor.
4. Implement a small feature from a clear issue.
5. Investigate an issue and report without changing code.

## 4. Out of scope

Web UI, REST API, Slack, multiple repositories or tenants, dependency additions and upgrades, review-comment fixes, results from other CI workflows, running code while the agent works, autonomous merge or deploy.

## 5. Requirements

All are MVP requirements.

| ID | Requirement | Accepted when |
|---|---|---|
| R1 | Start a task from the CLI with a GitHub Issue URL | A task ID is returned; a second active task for the issue is refused |
| R2 | Pin the source revision and settings | Base SHA and configuration are recorded |
| R3 | Plan before changing code | The plan can be read from the CLI |
| R4 | Optional plan approval | With `--plan`, no code changes happen before approval |
| R5 | Isolate execution | The worker runs no repository code; the verify job has a read-only token and no secrets |
| R6 | Verify independently | A GitHub Actions run on the pushed commit decides pass or fail |
| R7 | Protect the checks | `.github/` and `.minion/` edits are rejected; test and build file edits are flagged |
| R8 | Auto-fix within limits | At most two auto-fix rounds by default |
| R9 | Enforce budget and time limits | The task stops as `BLOCKED` with the reason |
| R10 | Survive restarts | A task continues after the worker restarts |
| R11 | Cancel safely | No workflow run remains active |
| R12 | Deliver a draft PR | It lists the summary, checks run and not run, risks, flagged files and task ID |
| R13 | Never merge | The app cannot merge or push outside `minion/**` |
| R14 | Inspect a task from the CLI | State, events, checks and cost are visible |
| R15 | Keep an audit trail | State changes, approvals and GitHub writes record actor and time |
| R16 | Report failures honestly | No failed or skipped check is shown as passed |

## 6. Success measures

- **Primary:** share of draft PRs merged and not reverted within 14 days. Proposed pilot target: at least 50% merged.
- Cost per merged, unreverted PR.
- Median time from submission to draft PR.
- Share of merged PRs that needed human commits.

**Launch gates:** no autonomous merges; every PR states which checks ran; no critical security findings; CI secrets cannot be read by agent-written code without approval.

## 7. Later

E2B or another sandbox where the agent can run code, web UI and API, review and CI feedback loops, more repositories, dependency updates, Slack intake.

## 8. Open questions

1. Which repository is the pilot?
2. Is a 50% merge rate the right bar?
3. May the repository's source be sent to the model provider?

## References

- [Uber: Running a Software Factory Efficiently at Uber Scale](https://www.uber.com/gb/en/blog/efficient-software-factory/)
- [Uber: Designing MCP Gateway](https://www.uber.com/pr/en/blog/designing-mcp-gateway/)
- [Uber PortCon 2026 slides](https://eng.uber.com/slides/portcon/deck.html)
