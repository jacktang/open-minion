# Open Minion: Roadmap from MVP to Product

**Date:** 2026-12-27 · **Status:** Draft for discussion
**Related:** [PRD](minion-prd.md) · [Design](DESIGN.md) · [Uber architecture reference](uber_factory_engineering_architecture_reference.md)

## 1. Goal

A product that a second and third team can adopt without the author's help: give it an issue, get back a pull request with evidence, and trust it enough to merge most of them.

Stages have **exit criteria, not dates**. A stage starts when the one before it has passed. All target numbers are proposals to adjust.

## 2. Where we are

| Done | Evidence |
|---|---|
| CLI, Temporal workflow, plan approval, limits, draft PRs | In the repository, with lifecycle tests |
| GitHub Actions as the verifier | Used by both live runs |
| ESP32 simulator in the loop (Velxio) | [open-minion-demo](https://github.com/jacktang/open-minion-demo) |
| Live runs with a real model | Draft PRs: [`minion --version`](https://github.com/jacktang/open-minion/pull/5), [alarm hysteresis](https://github.com/jacktang/open-minion-demo/pull/2) (all four steps passed) |
| Web UI design (not built) | Design canvas with sample data |

Two runs on small issues show that the path works. They say nothing about how often it works.

## 3. Measured in every stage

Stage 1 sets the baseline. Every later stage keeps reporting the same numbers, so each new feature can be judged against it.

| Measure | Guards against |
|---|---|
| Draft PRs merged and not reverted within 14 days | Volume without quality |
| Merged PRs that needed human commits | Hidden manual work |
| Cost per merged PR, including failed runs | Spend that buys nothing |
| Time from issue to merged PR | Faster drafts that wait longer for review |
| Why runs stopped, by category | Fixing the wrong problem |

A stage does not pass if its own target is met but the merge rate falls below the stage 1 baseline. Compare like with like: a new repository or task type starts its own baseline.

## 4. Stages

Open Minion stays one factory agent and gains roles over time ([Design §8.3](DESIGN.md#83-agent-roles)): code (MVP), review and test (stage 2), maintenance (stage 4), and on-call (after stage 4, once there is a service in production to watch). The order after review can change with what the pilot's failures show.

| Stage | Name | Question it answers | Users |
|---|---|---|---|
| 0 | MVP | Can it work at all? | Author |
| 1 | Pilot | Are the PRs good enough to merge? | One team |
| 2 | Review and builds | Can a reviewer trust a PR faster? | One team |
| 3 | Web product | Can people use it without a terminal? | One team, more people |
| 4 | Teams | Can other teams adopt it on their own? | 3 or more teams |
| 5 | Autonomy | What can safely land without a person? | Enrolled paths only |

### Stage 1: Pilot

Measure before adding features.

- Run 20 or more real issues on one repository.
- Record for each: merged or not, human commits needed, repairs, cost, time, and why it stopped.
- Fix what the runs expose. Known so far: a rejected `git push` (403) should stop as `BLOCKED` with the missing permission named.
- Check the security requirements in [Design §10](DESIGN.md#10-security) on the pilot repository.

**Exit:** at least 50% of draft PRs merged and not reverted within 14 days; cost per merged PR is known; no critical security finding.

### Stage 2: Review loop and Cloudflare Workers Builds

**Review loop**

- Review agent: read-only, findings on changed lines with severity and source ([Design §8.3](DESIGN.md#84-review-agent-later-proposed)).
- Team review rules in `.minion/review/`.
- Auto-fix for high and medium findings, then a second review.
- Answer review comments that people leave on the PR.
- Team skills in `.minion/skills/`.

**Test role**

- Add missing tests for a diff and try inputs that break it. It changes tests only.
- GitHub Actions still decides pass or fail.

**Cloudflare Workers Builds**, for repositories that deploy to Workers ([docs](https://developers.cloudflare.com/workers/ci-cd/builds/)):

- GitHub Actions stays the verifier. Workers Builds is an added required check on the same commit.
- Read its check run on the commit, and put the preview URL in the PR.
- On failure, fetch the build log through the [Builds API](https://developers.cloudflare.com/api/resources/workers_builds) and pass the end of it to Auto-fix, within the same repair limit.
- **Settle first:** preview builds run on every non-production branch, so also on `minion/**`, before any review. The build has its variables and secrets, and an API token that can deploy. The [branch settings](https://developers.cloudflare.com/workers/ci-cd/builds/build-branches/) describe only an on/off switch, not a branch filter. Until a test shows agent-written code cannot read or misuse these, use a separate test account with no production access, or keep preview builds off and build from our own Actions workflow.

**Exit:** at least half of agent findings are acted on; fewer merged PRs need human commits than in stage 1; few findings are marked not useful (under 20%); on a Workers repository, a failed build is repaired or reported with its log, and no build secret is reachable from a `minion/**` branch.

### Stage 3: Web product

- An API in front of Temporal and the task records, with sign-in.
- Move records from DuckDB to PostgreSQL, so more than one process can write.
- The designed screens: sessions, the stages of a task, evidence, and view-only configuration.
- Hosted worker and Temporal, so nothing runs on a laptop.
- Start a task from a GitHub issue label or comment.
- Save simulator logs as evidence attached to the task.

**Exit:** a person who did not build it completes a task from the browser; a worker restart loses no task.

### Stage 4: Teams

- Several repositories and teams, with roles and separate budgets.
- A GitHub App install as the only repository setup.
- A sandbox where the agent can run code, with no credentials inside.
- Self-healing CI: repair a failed check on a Minion PR after it is opened.
- Maintenance role: scheduled cleanups and upgrades, each as a draft PR.
- Choice of model per agent, and a benchmark built from each team's merged PRs.
- Audit log, data retention, and a choice of model providers.

**Exit:** a new team gets its first merged PR within one day without help; per-team cost is reported.

### Stage 5: Autonomy

This changes the MVP rule that Minion never merges, so it needs an explicit decision.

1. **Label only.** Mark each PR "low risk" or "needs a person" using fixed rules read from `main`. People still approve.
2. **Compare.** Check how often people agreed with the label.
3. **Approve.** A second identity approves low-risk PRs on enrolled paths, for one commit only, and rechecks just before.

**Exit for step 3:** at least 100 labelled PRs, none labelled low risk that a person rejected or had to revert.

### Later: on-call role

It starts from an alert instead of an issue, reads logs and recent changes, and suggests a cause. It changes nothing at first; a fix goes through the code role. It needs a service in production, its own read-only credentials and a security review. Judge it on time to mitigate, not on merged PRs.

## 5. What we will not build yet

Model gateway, MCP gateway, context graph, knowledge bases, skills marketplace and self-repairing main. Each solves a problem of many teams and high volume. Add one when a measured problem calls for it.

## 6. Main risks

| Risk | Response |
|---|---|
| The merge rate stays low | Stay in stage 1: better instructions, narrower task types |
| Feedback from GitHub Actions is too slow for repairs | Bring the sandbox forward from stage 4 |
| Agent-written code runs on runners before review | Keep secrets away from `minion/**` workflows; sandbox before untrusted repositories |
| Velxio is AGPLv3 with a commercial licence | Settle the licence before any company or hosted use |
| Review comments are noisy and people ignore them | Track "not useful" from the first day of stage 2 |

## 7. Decisions needed

1. Which repository and which kinds of issue are in the pilot?
2. Is the product self-hosted, hosted, or both? This shapes stage 3.
3. Is firmware the product's focus, or one example? If it is the focus, more boards and real-hardware testing move up.
4. Is 50% merged the right bar for leaving stage 1?
