# Next stage: prove it and close the loops

**Date:** 2026-12-29 · **Status:** Proposed
**Related:** [Roadmap](ROADMAP.md) · [Uber notes](uber_factory_engineering_portcon_2026_full_notes.md) · [Uber architecture reference](uber_factory_engineering_architecture_reference.md)

## 1. Summary

Open Minion has most of the parts of Uber's factory config and a first version of its main capabilities. It has almost no evidence that they work: two live runs, both before the review and test roles existed.

So the next stage adds little that is new. It makes what exists fit together, measures it on real issues, and closes the two loops where Uber gets the most for the least: checks before the push, and repair after the pull request is open.

## 2. Current state against Uber

"Built" means the code and its tests exist. It does not mean it has worked on a real repository.

### Factory config (owned by the team, kept with the code)

| Uber | Open Minion | State |
|---|---|---|
| Instructions file | `AGENTS.md` | Built |
| Review rules | `.minion/review/`, team `review/` | Built |
| Team skills | Built-in, team and project skills | Built. Two built-in skills do not fit yet (§3) |
| Validation config | `verify` in `factory.yaml` | Built for GitHub Actions and local Docker |
| Token budget | `limits.max_cost_usd` per task | Per task only, no team budget |

### Platform capabilities

| Uber | Open Minion | State |
|---|---|---|
| Minion: plan, build, verify | Planner, coder, CI, draft PR | Built |
| Durable workflows | Temporal | Built |
| Inner loop: check and fix before the push | None. Every check needs a push. `--local` replaces CI, it does not run before it | **Missing** |
| Self-healing CI | Repairs within one run, and skips infrastructure failures | Partial: nothing repairs a check that fails after the PR is open |
| Fixer never deletes tests | Changed test and build files are flagged in the PR | Partial: flagged, not refused |
| AI review | Read-only reviewer, severity and source, changed lines, 8 minutes | Built, never run with a real model |
| Auto-fix | One round, then a second review | Built |
| Test agent | Adds tests, may write test files only | Built, never run with a real model |
| Maintenance, on-call, scheduled loops | None | Not started |
| Tenancy and validation policies | One team folder or repo | Not started |
| Self-improvement: paper cuts, rule updates, benchmark | None | Not started |

### Platform infrastructure

| Uber | Open Minion | State |
|---|---|---|
| Model gateway and budgets | `models` in `factory.yaml`, host allowlist, per-task cost limit | Partial |
| Agent guardrails | File tools only, protected paths, draft PRs, never merges | Built |
| Simulator grid | ESP32 in the demo repository's CI | Demo only |
| Devpods, sandbox | None, the agent cannot run code | Not started |
| MCP gateway, context graph, knowledge bases, marketplace, browsers | None | Not planned yet |
| Risk-gated landing, self-repairing main | None | Stage 5 of the roadmap |

### Measures

`minion stats` reports task states, merge rate, cost per merged PR, findings fixed and reactions. It does not report reverts, human commits, time to merge, or why runs stopped by category, all of which the roadmap asks for.

## 3. A problem to fix first: two built-in skills

`minion:code-review` and `minion:plan-mode` are written for an interactive coding assistant. Minion's agents have file tools only and no person to talk to.

| The skill asks the agent to | In Minion |
|---|---|
| Run `git diff`, `git show`, `gh pr diff` | No shell. The reviewer is given the diff in its prompt |
| Launch explore agents in parallel | No sub-agents |
| Write `PLAN.md` | The planner cannot write; it returns summary, files, risks and tests |
| Ask the user, wait for approval, then implement | The workflow handles approval. The planner never implements |

Two further points:

- The new `code-review` skill no longer defines high, medium and low. `review.fix` decides what is repaired by those words.
- A skill is loaded only if the agent chooses to, going by its `description`. "Use when the user asks to review" may never match, because no user asks.

**Proposed:** keep the judgement parts (what to look for, the planning doctrine and design questions), remove the steps an agent cannot do, restore the severity definitions, and describe each skill by the job ("Reviewing a diff"). Also consider putting a role's own built-in skill straight into its instructions, so it always applies.

## 4. The plan

In this order. Each item is one pull request, except 3, which is work you run.

| # | Item | Done when |
|---|---|---|
| 1 | **Fit the built-in skills** (§3) | No built-in skill asks for something its agent cannot do |
| 2 | **First real runs.** Enable review and test in the demo repository and run one issue on `deepseek-flash`. One run with a team repository | A draft PR with findings; the log shows each skill loaded; problems are filed |
| 3 | **Pilot.** 20 or more issues on open-minion-demo | The table in §5 is filled in |
| 4 | **Complete the measures.** Stop reason by category, human commits, time to merge, reverts | `minion stats` reports all five measures of the roadmap |
| 5 | **Check before the push.** Run `verify.local` steps before pushing, repair, then confirm once in CI. Optional per repository | Fewer CI runs per task than the pilot's baseline |
| 6 | **Repair after the PR opens.** A command that reads a failed check on a Minion PR and repairs it | A broken check on an open PR is repaired or reported, without overwriting a person's commits |
| 7 | **Guard the tests.** A repair may not delete tests | Such a repair is refused |

Items 1 and 2 come first because every later number depends on them. Items 4 to 7 can be built while the pilot runs, but turn 5 on only after the baseline is recorded. Item 4 is needed to read the pilot's result.

Item 5 runs agent-written code on the worker's machine, inside the same Docker container without network that `--local` uses. That is a decision to make before building it.

## 5. Exit criteria

From stages 1 and 2 of the roadmap, which have not been measured yet:

- At least 50% of draft PRs merged and not reverted within 14 days.
- Cost per merged PR is known.
- At least half of review findings are acted on, and under 20% are marked not useful.
- No critical security finding.

The 14-day rule means the result comes at least two weeks after the last pilot PR is merged.

## 6. Not in this stage

The web UI, Cloudflare Workers Builds, team budgets, maintenance and on-call agents, a sandbox and self-improvement loops. Pick the next of these from the pilot's stop reasons.

## 7. Decisions

**Made on 2026-12-29**

- The test and pilot repository is [open-minion-demo](https://github.com/jacktang/open-minion-demo).
- DeepSeek `deepseek-flash` is the model while developing, for cost ([Design §2.1](DESIGN.md#21-model-while-developing)).

**What the demo repository means for the plan**

- Review and test are turned off in its `factory.yaml`; item 2 turns them on.
- It has one open issue. The pilot needs at least 20, which someone has to write.
- It is a very small firmware project. 20 distinct, realistic issues may be hard, and the merge rate will say little about larger or non-firmware code. A second repository would be needed before making that claim.
- It has no `verify.local` steps, so item 5 needs them added. The simulator step may not run in a container without network, which would leave only format and unit checks before the push.

**Still needed**

1. Who writes the pilot issues, and what mix (bug, feature, cleanup)?
2. Should checks before the push (item 5) be on by default?
3. Workers Builds has its own [plan](CLOUDFLARE_BUILDS_PLAN.md). Should it wait for the pilot's first results?
