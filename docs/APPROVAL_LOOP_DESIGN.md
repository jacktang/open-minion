# Design: the approval loop

**Date:** 2027-01-01 · **Status:** Proposed, not built
**Related:** [Loops](LOOPS_DESIGN.md) · [Uber notes, slide 19](uber_factory_engineering_portcon_2026_full_notes.md) · [Roadmap, stage 5](ROADMAP.md)

The approval loop records the decision on a Minion pull request: who approved it, for which commit, and what happened next. **A person decides.** Minion does not approve, merge or mark a PR ready, and the loop makes no model calls.

It also labels each commit **green lane** (low risk, after Uber's name) or **needs a person**. The label changes nothing yet. It collects the evidence needed before any automatic approval is considered.

## 1. Where it runs

The loop waits for days, so it cannot run inside the task. A task holds the ID `minion/<repo>/<issue>` until it ends, and `minion address` needs that ID.

```text
TaskWorkflow       inner → pr → review → open draft PR → starts ↓, then ends
ApprovalWorkflow   approval, ID minion-approval/<repo>/<pr>, until merged, closed or expired
AddressWorkflow    unchanged, can run while approval waits
```

- It is a child workflow that outlives its parent (`ParentClosePolicy.ABANDON`).
- It is still a `Loop` run by the `LoopEngine`, in a new list after `DELIVERY`. This changes [Loops §2](LOOPS_DESIGN.md), which puts approval inside the task.
- It needs no checkout, only the GitHub API.
- The worker polls GitHub, because GitHub cannot reach a worker on a laptop. Every 5 minutes for the first day, then every 30. It continues as a new run before the history grows large.

The task still ends `COMPLETED` when the PR opens. Approval is shown beside it, not as a new task state.

## 2. What counts as approval

All of these must hold:

1. A GitHub review with state `APPROVED`.
2. By a person with write access. Bots and Minion's own identity never count.
3. On the PR's current head commit. A new commit, from anyone, makes it stale.
4. No person with write access has a later `CHANGES_REQUESTED` that still stands.

For each approval the loop records the reviewer, the commit, the time, and the CI result on that commit.

### Who can approve

GitHub does not let an author approve their own PR. With `MINION_GITHUB_TOKEN` set to your personal token, you are the author.

| Worker identity | Effect |
|---|---|
| **GitHub App** (supported today) | The author is the app, so you can approve |
| Personal token | Someone else must approve. A solo developer's merge is recorded as "merged without approval" |

The App is the recommended setup, and the README would gain its setup steps. The loop does not accept approval from the CLI, which cannot prove who is typing.

## 3. Outcomes

| What happens | `LoopResult` | Recorded as |
|---|---|---|
| Merged, head commit approved | `passed` | Approved by, and merged by |
| Merged without a valid approval | `skipped` | Merged without approval, and by whom |
| Closed without merging | `failed` | Rejected, and by whom |
| Neither within `max_days` | `skipped` | Expired |

An approval alone does not end the loop, because it can still be withdrawn or go stale. `blocked` is never used.

The loop only observes. To enforce approval, protect the main branch on GitHub: require one approval, and dismiss stale approvals.

## 4. Green lane

A commit is in the **green lane** only if every rule holds. The rules are code, with no model judgement.

| Rule | Source |
|---|---|
| Every changed file matches `green_lane.paths` | `factory.yaml` |
| Added plus removed lines are at most `green_lane.max_lines` | `factory.yaml` |
| No flagged file changed (tests, build or agent settings) | `scm/paths.py`, as today |
| CI passed on this commit | CI provider |
| The review loop passed on this commit, with no open high or medium finding | Task record |

So a commit pushed after review (by a person, or `minion address`) is never in the green lane until review covers it. Flagged files override `paths`: listing `tests/**` has no effect.

The label and the reasons go in one PR comment per commit. With no `paths`, the default, everything needs a person and no comment is posted.

Uber also requires a clean security scan and a risk score. Open Minion has neither, which is one reason the label approves nothing.

## 5. Configuration

```yaml
loops:
  approval:                 # optional; these are the defaults, apart from `paths`
    by: person              # the only value
    max_days: 14
    green_lane:
      paths: []             # e.g. ["docs/**", "*.md"]; empty: nothing is in the green lane
      max_lines: 50
```

The rules are read from the default branch when the loop starts. Agents cannot edit `.minion/`.

## 6. Commands

```bash
minion status TASK_ID    # adds: approval: waiting | approved by alice (1a2b3c4) | merged ...
minion stats             # adds: approval rate, time to approval, label against decision
```

`minion cancel` does not stop an approval loop; closing the PR does.

## 7. Before automatic approval

Out of scope here, and a separate decision. The evidence to ask for, from [Roadmap stage 5](ROADMAP.md): at least 100 labelled PRs, none labelled green lane that a person rejected or had to revert. This design records rejections. It does not detect reverts; the merge loop would.

## 8. Order of work

| # | Step |
|---|---|
| 1 | `ApprovalWorkflow` and the loop: reviews, merge and close, `status` |
| 2 | Green lane label, its comment, and `stats` |
| 3 | README: GitHub App and branch protection |

Tests use the fake GitHub, with short poll intervals: approval, stale approval, changes requested, merge without approval, close, expiry, and each green lane rule.

## 9. Decisions needed

1. **Identity.** Set up a GitHub App, or live with "merged without approval" on a personal token? Proposed: App.
2. **Green lane label now or later?** Proposed: now, as step 2, because the evidence takes a long time to collect.
3. **Changes requested.** Should the loop start `minion address` by itself? Proposed: not yet. It would spend money without anyone asking.
