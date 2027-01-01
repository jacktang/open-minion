# Design: the merge loop

**Date:** 2027-01-01 · **Status:** Proposed, not built
**Related:** [Loops](LOOPS_DESIGN.md) · [Approval loop](APPROVAL_LOOP_DESIGN.md) · [Uber notes, slide 20](uber_factory_engineering_portcon_2026_full_notes.md)

The merge loop answers one question: **is the main branch still healthy with this change in it?** A person merges. The loop watches the checks on the merged commit, says so on the PR if the change broke them, and records the result. It makes no model calls and changes no code.

## 1. Where it runs

```text
ApprovalWorkflow   sees the PR merged → starts ↓, then ends
MergeWorkflow      merge, ID minion-merge/<repo>/<pr>, until the checks answer
```

A child workflow that outlives its parent, as approval does. The loop is the first in `LoopEngine.AFTER_MERGE`. It starts for any merge, approved or not.

It covers **Minion's pull requests only**, and only those the approval loop saw merged. A merge after that loop expired is not watched.

## 2. What it checks

The commit GitHub reports as the merge (`merge_commit_sha`, for merge, squash and rebase), on the default branch, with the same CI provider as the pr loop.

| What the loop finds | `LoopResult` | Recorded as |
|---|---|---|
| Required steps pass | `passed` | healthy |
| They fail, and passed on main just before this PR | `failed` | **broke main** |
| They fail, and failed before it too | `skipped` | already broken |
| They fail, with no result from before | `failed` | failing, cause unknown |
| No run appears, or none finishes in `max_minutes` | `skipped` | not checked |
| The run was cancelled | `skipped` | not checked |
| CI infrastructure failed | `skipped` | not checked |

`blocked` is never used. "Before this PR" is the first parent of the merge commit, or for a rebase merge, the commit before the PR's first.

**A failure is rerun once** before it counts (GitHub Actions only), so that one flaky test does not accuse a change. A pass on the rerun is recorded as `healthy (flaky)`.

### What the repository needs

CI must run on the default branch. Where it does not, every change is "not checked".

| Repository | Today | Change needed |
|---|---|---|
| `open-minion-demo` | Runs on `main` | Stop cancelling runs on `main`: `cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}`. Otherwise the next merge cancels this one's check |
| `open-minion` | Runs on `minion/**` only | Add `main` to the branches, with the same concurrency setting |

A person makes these changes; agents cannot edit `.github/`.

## 3. When it breaks

One comment on the merged PR:

```text
**This change broke main** (1a2b3c4): `unit` failed. It passed on 9f8e7d6, just before.
<link to the run>
To undo it, use the Revert button above.
```

The loop does not revert, fix or reopen anything. The comment notifies the PR's participants.

**Later, as a separate decision:** a draft PR that reverts or fixes the change, for a person to merge. Uber reuses Auto-Fix here. It would spend money without anyone asking, and the first job is to learn how often main breaks.

## 4. Reverts

The approval design leaves revert detection to this loop, as evidence on the green lane. A revert can come days later, so nothing waits for it: `minion stats` looks for it when run, by searching the default branch for `This reverts commit <sha>`. A revert written by hand without that line is missed.

## 5. Configuration

```yaml
loops:
  merge:                 # optional; these are the defaults
    by: person           # the only value
    max_minutes: 60      # then: not checked
    workflow:            # default: loops.pr.workflow
    steps:               # default: loops.pr.steps
```

`workflow` and `steps` are for a repository whose checks on main differ from those on a branch. Without them, a main workflow with other step names would look like a failure.

## 6. Commands

```bash
minion status TASK_ID    # adds: main: healthy | broke main (run link) | not checked
minion stats             # adds: merged changes that broke main, and reverts, also among green lane ones
```

## 7. Not included

Uber's slide is mostly about load: shaping merge traffic, batching full checks, and a "verified main" that deployment uses. Open Minion has one repository, few merges and nothing deployed. Those, and a merge queue, wait for a measured problem.

Cloudflare builds on `main` deploy to production and are shaped differently. Watching them needs a test against a real account, so the first version covers GitHub Actions.

## 8. Order of work

| # | Step |
|---|---|
| 1 | `MergeWorkflow` and the loop: checks, before and after, `status` |
| 2 | Rerun, the comment, and `stats` with reverts |
| 3 | The workflow changes in both repositories, and README |

## 9. Decisions needed

1. **Rerun once?** Proposed: yes. It costs CI minutes only when something failed.
2. **When main breaks, only report?** Proposed: yes, for now. The alternative is a draft revert PR, which needs no model.
3. **Only Minion's changes?** Proposed: yes. Watching every push to main is a different job, closer to Uber's Self-Repairing Main.
