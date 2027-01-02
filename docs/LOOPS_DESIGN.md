# Design: loops

**Date:** 2026-12-30 · **Status:** The inner, pr, review, approval and merge loops and `loops` in `factory.yaml` are built (inner with Docker only); the rest proposed
**Related:** [Approval loop](APPROVAL_LOOP_DESIGN.md) · [Merge loop](MERGE_LOOP_DESIGN.md) · [CI and inner loop](CI_AND_INNER_LOOP_DESIGN.md) · [Uber notes, part III](uber_factory_engineering_portcon_2026_full_notes.md)

Open Minion follows Uber's loops and their names. Each check runs in the earliest loop that can answer it.

**All the loops are required.** Every change goes through each of them, run by a `LoopEngine`. Where Minion cannot or may not do a loop's work yet, a person does it, and the loop records the result.

## 1. The loops

| Loop | When | What it does | Open Minion today |
|---|---|---|---|
| **inner** | Before the push | Cheap checks, then auto-fix | Not built |
| **pr** | After the push | CI, then auto-fix, also after the PR is open | CI and auto-fix within a run. Nothing after the PR is open |
| **review** | On the pull request | Findings, one round of fixes | Built |
| **approval** | Before merge | Decide whether the change is safe | Built: a person decides, Minion records it. See [Approval loop](APPROVAL_LOOP_DESIGN.md) |
| **merge** | The main branch | Keep main healthy | Built: batch merge queue (opt-in), watch, find the culprit, draft revert. See [Merge loop](MERGE_LOOP_DESIGN.md) |
| **beta**, **experiment**, and later ones | After merge, over days or weeks | Check the change in use | Not built |

### Who does the work

| Loop | First version | Later |
|---|---|---|
| inner, pr, review | Minion | |
| approval | A person approves on GitHub; the loop records who, and which commit | Risk-gated approval |
| merge | A person merges, or Minion through the opt-in queue; the loop keeps main healthy and prepares reverts | Auto-fix of a failed batch ([design](MERGE_LOOP_DESIGN.md)) |
| beta, experiment | A person records the outcome | Once there is a deployed service |

**Minion still only opens draft PRs and never approves.** It merges only through the opt-in [merge queue](MERGE_LOOP_DESIGN.md): PRs that a person approved and queued.

## 2. Code

```text
minion/durable/workflows/
  task.py          # prepares the task and hands it to LoopEngine
  address.py
  loops/
    engine.py      # LoopEngine
    base.py        # what a loop is
    auto_fix.py    # the fix-and-check step, built once
    inner.py
    pr.py
    review.py
    approval.py
    merge.py
    beta.py
    experiment.py
```

Loops are workflow code, so they stay under `durable/`.

### What a loop is

```python
class Loop(Protocol):
    name: str  # as in factory.yaml, the audit log and `minion stats`

    async def run(self, run: Steps, task: TaskInput, prepared: Prepared) -> LoopResult: ...


class LoopResult(BaseModel):
    outcome: Literal["passed", "failed", "blocked", "skipped"]
    auto_fix_rounds: int = 0  # rounds used
    detail: str = ""
```

`auto_fix.py` is what the loops share: check, and while it fails and rounds remain, give the agent the log, commit and check again. Each loop supplies only its check.

The rules that hold in every loop live there too: stay inside the cost and time limits, do not auto-fix infrastructure failures, do not delete tests, do not overwrite a person's commits.

### `LoopEngine`

```python
class LoopEngine:
    """Runs the loops in order. Workflow code: no I/O, clock or randomness of its own."""

    DELIVERY = (InnerLoop(), PullRequestLoop(), ReviewLoop(), ApprovalLoop())
    AFTER_MERGE = (MergeLoop(), BetaLoop(), ExperimentLoop())

    async def run(self, run: Steps, task, prepared, loops) -> LoopResult:
        for loop in loops:
            await run._audit("LOOP_STARTED", loop=loop.name)
            result = await loop.run(run, task, prepared)
            await run._audit("LOOP_ENDED", loop=loop.name, **result.model_dump())
            if result.outcome == "blocked":
                break
        return result
```

The engine owns what every loop needs: the order, the audit log and statistics, the cost and time limits, and stopping. A loop owns only its check. The inner loop never blocks: after its last round it reports `failed` and the change is pushed, because the pr loop decides.

### Two kinds of loop

- **Delivery loops** (inner, pr, review, approval) run inside a task's workflow, in the order `LoopEngine` lists. Waiting for a person uses a Temporal signal.
- **Loops after merge** (merge, beta, experiment) outlive the task. The merge loop is one workflow per repository ([design](MERGE_LOOP_DESIGN.md)); beta and experiment are one per merged change.

## 3. `factory.yaml`

Version 2 is not built yet, so it can still take this shape at no cost. It replaces `ci` and `inner_loop` in the [earlier design](CI_AND_INNER_LOOP_DESIGN.md#2-factoryyaml):

```yaml
version: 2

loops:
  inner:                      # required
    auto_fix_rounds: 2
    image: open-minion-verify
    steps:
      unit: pytest -q -p no:cacheprovider

  pr:                         # required: the result that counts
    provider: github-actions  # github-actions | cloudflare-builds | jenkins
    steps: [format, lint, unit]
    auto_fix_rounds: 2        # was limits.max_repairs

  review:
    fix: [high, medium]
    rules_dir: .minion/review

  approval: {by: person}      # the only value for now
  merge: {on_break: revert}   # with `queue`, Minion merges: see the merge loop design
  beta: {by: person}
  experiment: {by: person}

agents:
  review: {model: flash, skills: []}   # who reviews; the loop says when

budget:                       # model cost
  task_usd: 5
  issue_usd: 10

limits:
  max_minutes: 90             # the whole task; each loop also has max_minutes
```

The rule: `agents` says **who** does the work and `loops` says **when and how often**. So `fix` and `rules_dir` move from `agents.review` to `loops.review`, and `enabled` is dropped, since the loop is required. **`inner` and `pr` must be in the file**; the others take their defaults when left out.

| Missing | Result |
|---|---|
| `loops.inner`, or it has no `steps` | The file is rejected and the task is blocked |
| Neither `image` nor `template` for the worker's runner | Blocked at setup | The test agent is a step, not a loop, and stays as it is.

Only version 2 is read. Version 1 was removed before beta.

## 4. Adding a loop later

1. A module in `loops/` that satisfies `Loop`.
2. Its settings under `loops.<name>`.
3. One entry in `LoopEngine`, in `DELIVERY` or `AFTER_MERGE`.
4. A guard with Temporal's `workflow.patched`, so that tasks already running keep their old order. Without it, adding a loop breaks them on replay.

This is deliberately a fixed list in code, with no plugin system: the order matters for safety, and a repository must not be able to change which checks can be skipped.

## 5. Order of work

| # | Step | Changes behaviour |
|---|---|---|
| 1 | **Built.** `LoopEngine`, with today's loops moved into `loops/` and `auto_fix.py` | No, apart from `LOOP_STARTED` and `LOOP_ENDED` in the audit log |
| 2 | **Built.** `factory.yaml` version 2 with `loops`; review is required in version 2 | Yes |
| 3 | Jenkins as a `pr` provider | Adds a provider |
| 4 | **Built with Docker**; E2B is not. `inner` loop | Yes |
| 5 | `pr` loop auto-fixes a check that fails after the PR is open | Yes |
| 6 | `approval` and `merge` (**built**), done by a person and recorded | Yes |
| 7 | `beta` and `experiment`, done by a person and recorded | Yes |

Step 1 is checked by the existing tests. Histories recorded before the move also replayed on the new code; they were removed afterwards, as no tasks were running.

As built:

- The engine runs `inner`, `pr` and `review` in the task, then `approval` in its own workflow. The other loops are added with their steps.
- The test agent's step runs inside the pr loop, and the inner loop ends as `skipped` when it cannot check anything.
- The inner loop covers the coding agent's first change. Later fixes (after CI fails, after review, added tests, `minion address`) are pushed directly.
- The base commit is checked only once a check fails, which saves a run. If it fails too, nothing is auto-fixed and the inner loop ends as `skipped`.
- Each loop has its own `max_minutes`. The inner loop then pushes what it has, the pr loop blocks, and the review loop leaves its findings for a person.
- Review always runs; there is no switch to turn it off.
- `loops` takes `inner`, `pr`, `review`, `approval` and `merge`. `beta` and `experiment` are rejected until built.
- `template` is added with E2B. The runner is Docker, so there is no `MINION_RUNNER` yet.
- `--local` stays until Jenkins replaces it.

## 6. Open points

- **Repositories must add inner steps.** The demo repository has none. Its simulator step may not run without network, so its inner loop would be format and unit checks.
- **The inner loop needs a sandbox.** Since it is required, a worker without `MINION_RUNNER` cannot run tasks once step 4 is done.
- **Review now costs a model call on every task**, and it has not yet run on a real model.
- **Beta and experiment have nothing to watch yet.** The demo is firmware in a simulator, with no deployment.
