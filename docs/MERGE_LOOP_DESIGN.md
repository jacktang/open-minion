# Design: the merge loop

**Date:** 2027-01-02 · **Status:** Revised against Uber's slide 20 ([#41](https://github.com/jacktang/open-minion/issues/41)). §2, §3 and reverting are built, not yet tried on GitHub. Auto-fix (§4), full checks (§5) and the merge gate (§6) are proposed
**Related:** [Loops](LOOPS_DESIGN.md) · [Approval loop](APPROVAL_LOOP_DESIGN.md) · [Uber notes, slides 16 and 20](uber_factory_engineering_portcon_2026_full_notes.md)

The merge loop keeps the main branch healthy while many changes land: it knows the last good commit, finds the change that broke main, and **repairs it**.

**Designed for** a team of about 10 people and about 20 merges a day, with repositories in a GitHub organization. **The default branch is protected and takes changes only through pull requests. People merge.** Minion never merges, and never adds a PR to a merge queue.

## 1. Against Uber's design

| Uber, slide 20 | Before this revision | Now |
|---|---|---|
| `main` and verified `main` are distinct | Built | Kept (§2) |
| Deploy only from verified `main` | Optional `verified_branch` | Kept. Deployment reads that branch |
| Quick checks run early | Inner and PR loops | Also split on `main`: quick on every push (§5) |
| Full checks run on `main` in batches | Left for later | §5 |
| Auto-Fix is reused from self-healing CI | Left for later. Revert only | §4, built first |
| Traffic is shaped at peak; very large PRs wait | A comment asking, left for later | A check that holds them (§6) |

## 2. One workflow per repository, and verified main

```text
MainWorkflow   merge, ID minion-main/<repo>, runs as long as the repository is watched
```

- It watches **every pull request merged into the default branch**, whoever wrote it.
- Started by `minion watch <owner/repo>`, or by the approval loop at the first merge it sees.
- One poll per repository, every 2 minutes. Its config is `factory.yaml` at the head of main.

**Verified** is the newest commit whose required checks passed.

| Checks of the newest finished commit | Main is | Next |
|---|---|---|
| Pass | **healthy** | Verified moves to it |
| Fail once | **checking** | Rerun the failed jobs, to rule out a flaky test |
| Fail again | **broken** | Find the change (§3), then repair it (§4) |
| Infrastructure failed, cancelled, or no run | unchanged | Wait. Say "not checked" after `max_minutes` |

With `verified_branch` set, Minion moves that branch to the verified commit, fast-forward only.

## 3. Finding the change

The suspects are the PRs merged between verified and the first known failure.

- **One suspect:** that is the change.
- **Several:** bisect on `minion/bisect/<sha>` branches, deleted afterwards. About 4 runs for 16 suspects.
- **Nothing verified yet:** report that main is failing, and accuse no one.

The culprit PR gets a comment. A direct push by someone with bypass rights is named, with its author. While main is broken, later changes are not accused again for the same failing step.

## 4. Repair: auto-fix, then revert

The fix **reuses the delivery loops**, as Uber reuses its self-healing CI. It is a child workflow, `RepairWorkflow`, on a branch `minion/fix-<pr>-<sha7>` from the head of main.

| Step | What happens |
|---|---|
| 1. Request | The failing step, the end of its log, and the culprit's diff, all marked as untrusted data |
| 2. **inner** and **pr** loops | The code agent fixes; `auto_fix` repeats until CI is green, within `auto_fix_rounds` |
| 3. **review** loop | A second agent checks the fix |
| 4. Draft PR | `Fix main: #N title`. The **approval** loop records the person's decision |
| 5. Fall back | No green fix within `repair.max_minutes` or the budget: open the draft revert instead |

Rules, from slide 16:

- **Only a confirmed code failure is fixed:** it failed twice and a culprit is known. Cancelled and infrastructure failures never reach the agent.
- A fix counts only when CI is green.
- **The fix may not delete a test file or skip a test.** Other test changes are listed at the top of the PR.
- No commit is rewritten or removed.
- **One repair per breakage.** It is cancelled if main turns healthy without it, for example because a person merged a fix.
- A culprit that changed `.github/` or `.minion/` gets a comment only: agents cannot edit those.

No plan approval: nobody is asked before the attempt, and nothing lands without a person. Each repair has the budget of one task, `budget.task_usd`, on the ledger under the culprit PR.

## 5. Quick checks and full checks

| | Quick | Full |
|---|---|---|
| Runs | Every push to main | In batches, on the head of main |
| Started by | The workflow's `push` trigger | Minion, with `workflow_dispatch` |
| Example on the demo | `format`, `unit`, `build` | `sim` |

- One full run at a time. When it ends, the next covers **everything merged since**, no sooner than `full.every_minutes` after the last.
- **With `full` set, verified means quick and full both passed.**
- A full failure is bisected like a quick one, by dispatching the workflow on `minion/bisect/<sha>`, then repaired by §4.

## 6. The merge gate: shaping traffic

Minion does not press merge, but it can hold a PR back. It posts a commit status, `minion/merge`, on every open PR into main. Branch protection makes that status required.

| Case | Status |
|---|---|
| Main is broken | **Held**, except the repair PR and PRs labelled `minion:fix-main` |
| Peak hours, and the PR changes more than `gate.peak.large_lines` | **Held** until the peak ends |
| Otherwise | Passes |

- Opt-in, with a `gate` block. It needs the GitHub App permission **Commit statuses: write**.
- A new PR waits up to one poll for its status.
- **If the worker or the watch stops, new PRs stay held.** An admin can bypass the rule. `minion watch --stop` first sets every open status to pass.
- With a merge queue, the status must also be posted on the queue's commits.

**The queue itself** stays GitHub's. It tests each change on top of the ones ahead, which prevents two good changes from breaking main together. It needs an organization-owned repository. The loop already reads `merge_group` results; this has not been tried.

## 7. Configuration

Everything is under `loops.merge` in `factory.yaml`, and all of it is optional. One block for each job of the loop:

| Block | Job | Left out |
|---|---|---|
| `quick` | Check every push to main (§2) | Uses the pr loop's workflow and steps |
| `full` | Check main in batches (§5) | No full checks |
| `repair` | What to do about a broken main (§4) | Auto-fix, then revert |
| `gate` | Hold PRs (§6) | Nothing is held |

### 7.1 All keys

```yaml
loops:
  merge:
    by: person                      # who merges; the only value
    verified_branch: ""             # e.g. verified; empty: record the commit only

    quick:                          # every push to main
      workflow: minion-verify.yml   # default: loops.pr.workflow
      steps: [format, unit, build]  # default: loops.pr.steps
      max_minutes: 60               # no result by then: "not checked"

    full:                           # in batches, on the head of main
      workflow: minion-full.yml     # must accept workflow_dispatch
      steps: [sim]
      every_minutes: 60             # least time between two runs
      max_minutes: 90

    repair:
      on_break: fix                 # comment | revert | fix (revert if the fix fails)
      auto_fix_rounds: 2            # more tries after the agent's first fix
      max_minutes: 30               # then revert

    gate:                           # a required status on PRs; `{}` holds while main is broken
      peak:                         # optional: also hold very large PRs at these times
        days: [mon, tue, wed, thu, fri]
        hours: ["09:00-12:00"]
        timezone: Asia/Shanghai     # default: UTC
        large_lines: 500            # changed lines, added and removed
```

`max_minutes` and `auto_fix_rounds` mean what they mean in the other loops.

### 7.2 What it does not repeat

A repair goes through `loops.inner`, `loops.pr` and `loops.review` as they are, with the agents in `agents`. Only `repair.auto_fix_rounds` and `repair.max_minutes` replace the pr loop's. Its cost limit is `budget.task_usd`.

### 7.3 For the demo

The simulator is the slow step, so it moves to full checks:

```yaml
loops:
  merge:
    quick:
      steps: [format, unit, build]
    full:
      workflow: minion-full.yml     # new: builds, then runs the simulator
      steps: [sim]
      every_minutes: 30
    repair:
      on_break: fix
    gate: {}
```

PRs still run all of `loops.pr.steps`, the simulator included. With no `merge` block at all, the demo keeps working: every step runs on each push to main, and a break is fixed or reverted.

### 7.4 Rejected when the file is read

- An unknown key.
- `full` without `workflow` and `steps`, or with the same workflow as `quick`.
- `verified_branch` naming the default branch or a `minion/` branch.
- A `peak` without `hours` and `large_lines`, or an unknown `timezone`.

As for every loop, the merge loop reads the file from the head of main, so a change takes effect once merged.

## 8. Commands and numbers

```bash
minion watch owner/repo      # start watching; --stop to end
minion status owner/repo     # health, verified commit, culprit, the repair and its progress
minion stats                 # breaks per 100 merges, time main was broken, fixed and reverted
```

## 9. What a repository needs

- CI on pushes to main, not cancelled by the next push: `cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}`.
- CI on `minion/**`, as today, for bisecting and for repairs.
- For full checks, a workflow with `workflow_dispatch`.
- For the gate, `minion/merge` as a required status.
- `merge_group`, if it uses the queue.

A person makes these changes; agents cannot edit `.github/`.

## 10. Order of work

| # | Step | Result | State |
|---|---|---|---|
| 1 | Watch, rerun, verified main, bisect, comment, `status` | Main's health is known | Built |
| 2 | Revert PR, `verified_branch`, `stats`, `merge_group` results | Breaks can be undone | Built |
| 3 | **Auto-fix** (§4) | Breaks are repaired forward | Next |
| 4 | Full checks in batches (§5) | Slow checks stop blocking every merge | |
| 5 | Merge gate (§6) | Traffic is shaped at peak | |
| 6 | Try the merge queue | Breaks are prevented | Needs an organization repository |

The first version is for GitHub Actions.

## 11. Decisions to make

Proposed answers, for review:

1. **Fix first, then revert.** Reverting first heals main sooner and costs nothing, but undoes work that a small fix would keep. `repair.on_break: revert` remains for teams that want that.
2. **`fix` is the default**, including for PRs that people wrote. It spends model money without being asked, within the task budget.
3. **Minion still does not merge repairs.** Main stays broken until a person merges.
4. **The gate is opt-in**, because a stopped worker then blocks merging.

## 12. As built (steps 1 and 2)

- The config is read from the head of the default branch at each look.
- The keys are still flat: `workflow`, `steps`, `max_minutes`, `verified_branch` and `on_break` (`comment` or `revert`, default `revert`). §7 replaces them, with no compatibility code, as the project is pre-beta.
- A cancelled run is "not checked", including one that hit the job's time limit.
- A run that succeeds without a required step counts as not checked.
- Reverts are seen only while the repository is watched, from the newest 100 commits.
- Looking further back than 50 commits for a culprit is not done.
