# Design: the merge loop

**Date:** 2027-01-02 · **Status:** The batch queue (§2, §3) and watching main (§5) are built, not yet tried on GitHub. Auto-fix (§4) is proposed
**Related:** [Loops](LOOPS_DESIGN.md) · [Approval loop](APPROVAL_LOOP_DESIGN.md) · [Uber notes, slide 20](uber_factory_engineering_portcon_2026_full_notes.md) · [#41](https://github.com/jacktang/open-minion/issues/41)

The merge loop watches the merge queue. It takes up to `batch_size` PRs, merges them together on a test branch and **runs CI once for all of them**. If CI passes, they all land. If it fails, Minion tries to fix it, and then people review it.

**Designed for** a team of about 10 people and about 20 merges a day. The default branch is protected and takes changes only through pull requests.

## The point: full CI is the slow part

**Many PRs, one full CI.** Everything else in the loop takes little time beside it.

| | Runs | What it checks | How often |
|---|---|---|---|
| Quick checks | Inner and PR loops, and again in the merge loop | Format, unit tests, build | Every push, and when a PR joins the queue |
| **Full CI** | **Merge loop** | Everything, including the slow tests | **Once per batch** |

With a 30 minute full CI and a batch of 5, the PRs cost 30 minutes of CI instead of 150. So full CI must not also run on each PR, or again after each merge (§3).

## 1. Why Minion runs the queue

| | GitHub's merge queue | Minion's queue |
|---|---|---|
| CI runs for 5 queued PRs | 5, one for each PR on top of those ahead | **1** |
| Group size setting | Only how many land at once | How many are tested together |
| Repositories | Organization-owned | Any, including the demo |
| A failure | The PR is dropped and the rest rebuilt | Auto-fix, then back to people |

Source: [GitHub, managing a merge queue](https://docs.github.com/pt/enterprise-server@3.21/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue), the Enterprise Server edition. A repository that prefers GitHub's queue leaves `queue` out (§6).

**This changes a rule: Minion merges.** It merges only PRs that a person approved **and** put in the queue. It never approves, and it queues nothing itself.

## 2. The queue

A person puts a PR in the queue by adding the label **`minion:queue`**. It is eligible when:

- it targets the default branch and is not a draft,
- a person with write access approved its current commit, and nobody with write access is requesting changes,
- its branch is in this repository. Fork PRs are left to people, as testing one would run its code with the repository's own CI.

Order is first labelled, first served. This covers every PR, whoever wrote it.

## 3. A batch

| Step | What happens |
|---|---|
| 0. Quick checks | When a PR joins the queue, run them on `minion/queue/<pr>`: the head of main with that PR merged in. A second failure is auto-fixed (§4); a conflict goes back to people. Either way it cannot fail a batch |
| 1. Collect | Start when `batch_size` PRs have passed, or the oldest has waited `max_wait_minutes` |
| 2. Build | Branch `minion/batch/<id>` from the head of main; merge each PR into it, in queue order. A PR that conflicts with main leaves the queue, with a comment. One that conflicts with a PR ahead of it waits for the next batch |
| 3. Full CI | **It runs once**, on that branch. A failed run is rerun once, to rule out a flaky test |
| 4a. Passed | Merge the PRs in the same order, through GitHub, each pinned to the commit that was tested |
| 4b. Failed | Auto-fix, then people (§4) |
| 5. Tidy | Delete the branch and start the next batch |

- One batch at a time.
- **If anything changes, the batch is rebuilt:** main moves, or a PR gets a commit, loses its approval or leaves the queue.
- Main ends with the same files as the tested branch, so that commit is **verified without another run**. The commits between the first and last merge of a batch are not tested on their own.
- Full CI is its own workflow, triggered on `minion/batch/**` and not on PRs or main.
- Merging through GitHub keeps branch protection in force: no bypass and no direct push. "Require branches to be up to date" must be off.
- The queue pauses while main is broken.

## 4. A failure: auto-fix, then people

A failure is rerun once. If it fails again, the code agent tries to fix it, up to the stage's `auto_fix_rounds`. This reuses the inner loop and `auto_fix`, as the pr loop does. **A fix never lands without a person's approval.**

| | Quick checks (one PR) | Full CI (a batch) |
|---|---|---|
| The fix is pushed to | The PR's own branch | The batch branch |
| Once green | The new commit needs a new approval. The label stays, so the PR then goes on | Minion opens a draft PR from the batch branch, holding all the batch's PRs and the fix |
| What the person does | Reviews the fix commit and approves | Reviews that PR, approves it and adds `minion:queue`. It goes through the queue like any other |
| Still failing | Back to people | Back to people |

- When the batch fix PR lands, GitHub marks the batched PRs as merged. Until then they carry `minion:batch-fix`.
- The queue does not wait for the fix: the next batch starts. The fix PR is tested again in a later batch, as main has moved.
- **Back to people** means: nothing is merged, each PR gets a comment with the failing steps and the run, and `minion:queue` becomes `minion:batch-failed`.
- A push by the author cancels the fix.
- The fix may not delete a test file or skip a test, touch `.github/` or `.minion/`, or rewrite a commit. Cancelled and infrastructure failures are never fixed.
- Each fix has the budget of one task, `budget.task_usd`, on the ledger under the PR or the batch.
- `auto_fix_rounds: 0` goes straight to people.

## 5. Watching main (built)

The queue does not cover merges made by hand, or a check that only fails after landing. `MainWorkflow`, one for each repository (ID `minion-main/<repo>`), therefore also watches the head of main. The queue runs in the same workflow.

A commit that a batch landed is already verified. For any other, such as a hand merge:

| Checks of the newest finished commit | Main is | Next |
|---|---|---|
| Pass | **healthy** | It becomes **verified**. With `verified_branch` set, that branch moves to it, for deployment |
| Fail once | **checking** | Rerun the failed jobs |
| Fail again | **broken** | Find the PR, bisecting on `minion/bisect/<sha>` if there are several, comment there and open a draft revert |
| Cancelled, infrastructure failed, or no run | unchanged | Wait. Say "not checked" after `max_minutes` |

It is started by `minion watch <owner/repo>`, or by the approval loop at the first merge it sees.

## 6. Configuration

The merge loop runs both kinds of check, so both are set under `loops.merge`:

```yaml
loops:
  merge:                               # optional
    quick:                             # on each queued PR, and on pushes to main
      workflow: minion-verify.yml      # default: loops.pr.workflow
      steps: [format, unit, build]     # default: loops.pr.steps
      auto_fix_rounds: 2
      max_minutes: 30
    full:                              # once for each batch
      workflow: minion-full.yml
      steps: [format, unit, build, sim]
      auto_fix_rounds: 2
      max_minutes: 180
    queue:                             # left out: people merge, and the loop only watches main
      batch_size: 5                    # PRs in one full CI
      max_wait_minutes: 30             # then test fewer
    verified_branch: "verified"        # default: "", which records the commit only
    on_break: revert                   # comment | revert
```

- The `queue` block is the switch that lets Minion merge. It requires `full`, and `full` without it is rejected.
- `max_minutes` is the limit for the whole stage, reruns and auto-fix included, as in the other loops. After it, a queued PR or a batch goes back to people, and a commit on main is "not checked". With 180 minutes and two fix rounds, each full CI run has to take about 45 minutes or less.
- `auto_fix_rounds` applies to the queue. A break found on main is handled by `on_break`.
- `verified_branch` must not be protected against the app, or name the default branch or a `minion/` branch.
- `batch_size` is at least 1.
- `by: person` is removed: the `queue` block says who merges.
- The file is read from the head of main.

A hand merge gets only the quick checks on main. The next batch is built on top of it, so full CI covers it then.

## 7. Commands and numbers

```bash
minion watch owner/repo      # start the queue and the watch; --stop to end
minion status owner/repo     # health, verified commit, the batch and its CI run, who is waiting
minion stats                 # batches, failed batches, PRs per CI run, time in the queue
```

## 8. What a repository needs

- Branch protection that requires pull requests and approvals.
- **A quick workflow** on `minion/**` (excluding `minion/batch/**`) and main, and **a full workflow** on `minion/batch/**` only. A person writes them; agents cannot edit `.github/`.
- The GitHub App, which already has the permissions needed: Contents and Pull requests, read and write.
- The labels `minion:queue`, `minion:batch-fix` and `minion:batch-failed`.

On the demo, the split is: `loops.pr.steps: [format, unit, build]`, and `merge.full.steps: [format, unit, build, sim]` in a new `minion-full.yml`. The cost: a simulator failure shows up at the batch, not on the PR.

## 9. Order of work

| # | Step | State |
|---|---|---|
| 1 | Watch main, verified main, bisect, revert | Built |
| 2 | Queue: quick checks, collect, build, full CI once, merge or return to people | Built |
| 3 | Auto-fix for both stages (§4) | Next |
| 4 | `status` and `stats` for the queue | Built for the queue; auto-fix with step 3 |

**Not planned for now:** auto-fix of a break found on main, holding large PRs at peak, and GitHub's `merge_group` for batches. Uber's slide 20 has the first two; they can follow once batching works.

## 10. Decisions to confirm

1. **Minion merges queued, approved PRs.** The alternative is to test the batch and leave the merge button to a person, who must then merge them all before main moves.
2. **A label is the queue.** It works on every repository.
3. **A failed batch is fixed or returned as a whole.** No automatic splitting.
4. **A fixed batch comes back as one PR** for a person to approve. The alternative, approving each PR again, cannot show a fix that belongs to several of them.

## 11. As built

**The queue**

- A failure of quick checks or full CI goes straight back to people. `auto_fix_rounds` is rejected in the config until §4 is built, and `minion:batch-fix` is not used.
- Each test branch is built on `minion-staging/…` and then published in one push, so CI runs once for it.
- The queue moves one step at each look (2 minutes by default), so a batch adds a few minutes to the CI time.
- Just after one merge of a batch, GitHub can refuse the next. It is retried; if the base or the PR's head has changed, the PR stays queued and is tested again. Any other refusal returns it.
- A PR that GitHub will not let Minion test, such as a workflow change without the `workflows` permission, is returned with GitHub's reason.
- The queue pauses while main is `checking` too, not only `broken`.
- Before each merge of a batch, Minion reads the PR, its reviews, its label and the head of main again. Anything changed: the rest stay queued and are tested again. A change in the instant between that read and the merge is not seen.
- The queue merges with merge commits. It pauses if the repository does not allow them. "Require linear history" must be off.

**Watching main**

- A cancelled run is "not checked", including one that hit the job's time limit.
- A run that succeeds without a required step counts as not checked.
- Reverts are seen only while the repository is watched, from the newest 100 commits.
- Looking further back than 50 commits for a culprit is not done.
- `merge_group` results are read, which has not been tried with a real queue.
