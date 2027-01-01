# Design: the merge loop

**Date:** 2027-01-01 · **Status:** Steps 1 to 3 built, not yet tried on GitHub. Step 4 is not built
**Related:** [Loops](LOOPS_DESIGN.md) · [Approval loop](APPROVAL_LOOP_DESIGN.md) · [Uber notes, slide 20](uber_factory_engineering_portcon_2026_full_notes.md)

The merge loop keeps the main branch healthy while many changes land: it knows the last good commit, finds the change that broke main, and prepares the repair.

**Designed for** a team of about 10 people and about 20 merges a day, with repositories in a GitHub organization. **The default branch is protected and takes changes only through pull requests. People merge.** Minion never merges, and never adds a PR to a merge queue.

## 1. One workflow per repository

```text
MainWorkflow   merge, ID minion-main/<repo>, runs as long as the repository is watched
```

Health belongs to the branch, not to one PR. With 20 merges a day, CI runs overlap, get cancelled or cover several changes, and one watcher per PR could not tell which change is at fault.

- It watches **every pull request merged into the default branch**, whether Minion or a person wrote it.
- Started by `minion watch <owner/repo>`, or by the approval loop at the first merge it sees.
- One worker poll per repository, every 2 minutes, continuing as a new run as history grows.
- Its config is `factory.yaml` at the head of main.
- It is `MainWorkflow`, outside `LoopEngine`: a loop there works on one task, and this one works on a branch.

## 2. Verified main

**Verified** is the newest commit whose required steps passed. Commits after it are **unverified**.

| Checks of the newest finished commit | Main is | Next |
|---|---|---|
| Pass | **healthy** | Verified moves to it. Earlier commits without a result are covered |
| Fail once | **checking** | Rerun the failed jobs, to rule out a flaky test |
| Fail again | **broken** | Find the change (§3) |
| Infrastructure failed, cancelled, or no run | unchanged | Wait for a later commit. Say "not checked" after `max_minutes` |

With `verified_branch` set, Minion moves that branch to the verified commit, fast-forward only, so that deployment can use it. This is Uber's "deploy only from verified main". Without it, the commit is only recorded.

## 3. Finding the change

The suspects are the PRs merged between verified and the first known failure. A PR is one suspect, even when a rebase merge adds several commits: the loop checks only the last commit of each.

- **One suspect:** that is the change.
- **Several**, because runs were cancelled or covered a batch: bisect. Push a branch `minion/bisect/<sha>` at the middle PR's merge commit, which runs the existing `minion/**` CI, and delete it afterwards. About 4 runs for 16 suspects.
- **Nothing verified yet:** report that main is failing, and accuse no one.

The result is a comment on the culprit PR, and `minion status <owner/repo>` shows it. While main is broken, later changes are not accused again for the same failing step.

If someone with bypass rights pushes straight to main, that commit is a suspect too. The loop names it and its author, and opens no revert.

## 4. Queue

Testing each change on top of the ones ahead of it is what stops two good changes breaking main together. GitHub's merge queue does this, so Open Minion does not build one.

- The repository turns the queue on, requires the checks in branch protection, and adds `merge_group` to the workflow's triggers.
- People press **Merge when ready**. GitHub merges.
- The loop accepts check results from `merge_group` runs as well as `push` runs.
- A PR that the queue removes gets no special handling at first.

Merge queues need an [organization-owned repository](https://docs.github.com/en/enterprise-cloud@latest/pull-requests/how-tos/merge-and-close-pull-requests/merging-a-pull-request-with-a-merge-queue): public, or private on Enterprise Cloud. Elsewhere the loop works without one, with more breaks for §5 to repair.

## 5. Repair

| Step | What happens | Model cost |
|---|---|---|
| Revert | A draft PR that reverts the culprit PR, approved and merged by people like any other | none |
| Fix (opt-in) | The code agent tries to fix forward, in a draft PR, within the task and issue budgets | yes |

Only one repair PR is open per breakage. If the revert does not apply cleanly, or the culprit changed `.github/` or `.minion/`, the loop only comments.

## 6. Scale

| Uber | Here |
|---|---|
| Batch slow checks | `full` names a second workflow, run on the head of main at most once per `every_minutes`. Its failures are bisected the same way, if it also runs on `minion/**` |
| Hold very large PRs at peak | Advice only, since Minion does not control merging: a comment on Minion PRs over `large_lines` changed lines, asking to merge them off peak |

## 7. Configuration

```yaml
loops:
  merge:                      # optional; these are the defaults
    by: person                # the only value
    max_minutes: 60
    workflow:                 # default: loops.pr.workflow
    steps:                    # default: loops.pr.steps
    verified_branch:          # e.g. verified; empty: record only
    on_break: revert          # comment | revert
```

## 8. Commands and numbers

```bash
minion watch owner/repo      # start watching; --stop to end
minion status owner/repo     # healthy or broken, verified commit, culprit, repair PR
minion stats                 # breaks per 100 merges, time main was broken, reverts
```

Breaks and reverts are also counted for green lane changes, which is the evidence the [approval loop](APPROVAL_LOOP_DESIGN.md) asks for. Reverts are found by `This reverts commit <sha>`.

## 9. What a repository needs

- CI on pushes to main, not cancelled by the next push: `cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}`.
- CI on `minion/**`, as today, for bisecting.
- `merge_group`, if it uses the queue.

`open-minion` runs no CI on main today, and the demo cancels it. A person changes both; agents cannot edit `.github/`.

## 10. Order of work

| # | Step | Result |
|---|---|---|
| 1 | `MainWorkflow`: watch, rerun, verified main, bisect, comment, `status` | Main's health is known |
| 2 | Revert PR, `verified_branch`, `stats` | Breaks are repaired, deployment has a safe ref |
| 3 | `merge_group` support | Breaks are prevented. Needs an organization repository to test |
| 4 | Agent fix, `full`, `large_lines` | Scale |

The first version is for GitHub Actions. Cloudflare builds on main deploy to production and need testing against a real account.

## 11. Decisions

Settled as proposed:

1. Minion pushes `minion/bisect/…` branches and, when set, `verified_branch`. Never the default branch.
2. Revert PRs open without being asked, as drafts.
3. The merge queue has yet to be tried, on a repository in an organization.

## 12. As built

- The config is read from the head of the default branch at each look.
- `on_break` takes `comment` or `revert`. `fix`, `full` and `large_lines` (step 4) are rejected until built.
- A cancelled run is "not checked", including one that hit the job's time limit.
- A run that succeeds without a required step counts as not checked, since the step name is probably wrong.
- Reverts are seen only while the repository is watched, from the newest 100 commits.
- Looking further back than 50 commits for a culprit is not done.
