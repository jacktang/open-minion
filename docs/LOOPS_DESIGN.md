# Design: loops

**Date:** 2026-12-30 · **Status:** Proposed, not built
**Related:** [CI and inner loop](CI_AND_INNER_LOOP_DESIGN.md) · [Uber notes, part III](uber_factory_engineering_portcon_2026_full_notes.md)

Open Minion follows Uber's loops and their names. Each check runs in the earliest loop that can answer it.

## 1. The loops

| Loop | When | What it does | Open Minion today |
|---|---|---|---|
| **inner** | Before the push | Cheap checks, then repair | Not built |
| **pr** | After the push | CI, then repair, also after the PR is open | CI and repair within a run. Nothing after the PR is open |
| **review** | On the pull request | Findings, one round of fixes | Built |
| **approval** | Before merge | Decide whether the change is safe | Plan approval, and a person reviews the draft PR |
| **merge** | The main branch | Keep main healthy | Not built |
| **beta**, **experiment**, and later ones | After merge, over days or weeks | Check the change in use | Not built |

**Minion still only opens draft PRs and never merges.** The approval and merge loops have a place in this design, but building them means changing that rule, which needs its own decision.

## 2. Code

```text
minion/durable/workflows/
  task.py          # the order of the loops, in one place
  address.py
  loops/
    base.py        # what a loop is
    repair.py      # the fix-and-check step, built once
    inner.py
    pr.py
    review.py
    approval.py    # when built
```

Loops are workflow code, so they stay under `durable/`. A module is added when its loop is built, not before.

### What a loop is

```python
class Loop(Protocol):
    name: str  # as in factory.yaml, the audit log and `minion stats`

    def enabled(self, config: RepoConfig) -> bool: ...

    async def run(self, run: Steps, task: TaskInput, prepared: Prepared) -> LoopResult: ...


class LoopResult(BaseModel):
    outcome: Literal["passed", "failed", "skipped", "blocked"]
    rounds: int = 0  # repairs used
    detail: str = ""
```

`repair.py` is what the loops share: check, and while it fails and rounds remain, give the agent the log, commit and check again. Each loop supplies only its check.

The rules that hold in every loop live there too: stay inside the cost and time limits, do not repair infrastructure failures, do not delete tests, do not overwrite a person's commits.

### Two kinds of loop

- **Delivery loops** (inner, pr, review, approval) run inside a task's workflow, in the order `task.py` lists. Waiting for a person uses a Temporal signal.
- **Loops after merge** (merge, beta, experiment) outlive the task. Each is its own workflow, started when a PR is merged, so a task does not stay open for weeks.

## 3. `factory.yaml`

Version 2 is not built yet, so it can still take this shape at no cost. It replaces `ci` and `inner_loop` in the [earlier design](CI_AND_INNER_LOOP_DESIGN.md#2-factoryyaml):

```yaml
version: 2

loops:
  inner:                      # optional
    max_rounds: 2
    image: open-minion-verify
    steps:
      unit: pytest -q -p no:cacheprovider

  pr:                         # required: the result that counts
    provider: github-actions  # github-actions | cloudflare-builds | jenkins
    required_steps: [format, lint, unit]
    max_rounds: 2             # was limits.max_repairs

  review:                     # optional
    enabled: true
    fix: [high, medium]
    rules_dir: .minion/review

agents:
  review: {model: flash, skills: []}   # who reviews; the loop says when

limits:                       # for the whole task, across all loops
  max_cost_usd: 5
  max_minutes: 45
```

The rule: `agents` says **who** does the work and `loops` says **when and how often**. So `enabled`, `fix` and `rules_dir` move from `agents.review` to `loops.review`. The test agent is a step, not a loop, and stays as it is.

Version 1 files are still read and converted.

## 4. Adding a loop later

1. A module in `loops/` that satisfies `Loop`.
2. Its settings under `loops.<name>`, off by default.
3. One line in `task.py`, or a new workflow if it runs after merge.
4. A guard with Temporal's `workflow.patched`, so that tasks already running keep their old order. Without it, adding a loop breaks them on replay.

This is deliberately a fixed list in code, with no plugin system: the order matters for safety, and a repository must not be able to change which checks can be skipped.

## 5. Order of work

| # | Step | Changes behaviour |
|---|---|---|
| 1 | Move today's loops into `loops/`, with `repair.py` | No |
| 2 | `factory.yaml` version 2 with `loops` | Config only |
| 3 | Jenkins as a `pr` provider | Adds a provider |
| 4 | `inner` loop with Docker, then E2B | Yes |
| 5 | `pr` loop repairs a check that fails after the PR is open | Yes |
| 6 | approval, merge and after-merge loops | Not planned until the pilot's results, and the merge rule, are decided |

Step 1 is checked by the existing tests and by replaying histories recorded before the move.

## 6. Decisions needed

1. `loops:` as above, or keep `ci` and `inner_loop` at the top level?
2. Should loops after merge wait until there is a service that Minion's changes are deployed to? There is nothing to beta test or experiment on today.
