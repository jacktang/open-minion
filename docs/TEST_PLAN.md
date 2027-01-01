# Test plan: the demo repository, one loop at a time

Manual tests on [`jacktang/open-minion-demo`](https://github.com/jacktang/open-minion-demo), with a real model, real GitHub and real Docker. The automated tests use stand-ins for all three, so **none of the expectations below has been observed yet**. They come from the code. Where reality differs, record it.

## Who merges: you

**Minion never approves or merges a pull request.** No loop does. A task ends with a draft PR and `state: COMPLETED`, and the PR waits for you.

| Loop | Watches | Acts | You |
|---|---|---|---|
| Approval | The open PR | Records approvals, and comments on the green lane if set | Mark it ready, approve, merge |
| Merge | `main`, after a merge | Records its health. On a break, comments and drafts a revert | Approve and merge the revert |

The merge loop is named for what happens after a merge. `already watched` means it is watching `main`, not that it will merge an open PR.

## 0. Setup

### 0.1 Machine and keys

Follow [README, "Run the demo"](../README.md), steps 1 to 5, with these choices:

- **Use a GitHub App, not a token.** You cannot approve a PR that your own token opened, so the approval tests need the app. Permissions: Contents, Pull requests and Actions read and write; Issues read.
- `.env` in the `open-minion` folder:

```bash
DEEPSEEK_API_KEY=...
MINION_GITHUB_APP_ID=...
MINION_GITHUB_APP_KEY=/path/to/app.private-key.pem
MINION_APPROVAL_POLL_SECONDS=30     # default 300; shorter for testing
MINION_MAIN_POLL_SECONDS=30         # default 120
```

- No `MINION_GITHUB_TOKEN` in `.env`, and `unset GITHUB_TOKEN` in the worker's terminal. A token takes precedence over the app.
- The `gh` CLI, signed in as you (`brew install gh && gh auth login`). The tests use it to act as the person.
- Restart the worker after any change to `.env`.

```bash
export DEMO=jacktang/open-minion-demo     # in every terminal you test from
```

### 0.2 Protect `main`

The API reports `main` of the demo as **not protected** today.

```bash
gh api -X PUT repos/$DEMO/branches/main/protection --input - <<'JSON'
{"required_status_checks": null, "enforce_admins": false, "restrictions": null,
 "required_pull_request_reviews": {"required_approving_review_count": 1,
                                   "dismiss_stale_reviews": true}}
JSON
```

You cannot approve your own pull requests, so merge the ones **you** open for testing with `gh pr merge N --merge --admin`. Minion's pull requests you approve and merge normally.

No status checks are required here, because CI runs only on `main` and `minion/**`. A required check would never report on your own branches.

Always merge with **a merge commit** in these tests.

### 0.3 Check before you start

```bash
gh api repos/$DEMO/branches/main --jq .protected                       # true
gh run list -R $DEMO --branch main --limit 1                           # success
docker image inspect open-minion-demo-verify --format ok               # ok
uv run minion list                                                     # no task still running
```

### Cost

Tests that call the model are marked 💰. The budget is $5 for a task and $10 for an issue. All others cost nothing.

## 1. One run through the inner, PR and review loops 💰

One task covers the normal path of all three. Keep its ID for section 4.

```bash
uv run minion run https://github.com/$DEMO/issues/5 --plan     # prints TASK_ID
export T=TASK_ID
uv run minion status $T       # state: AWAITING_APPROVAL
uv run minion plan $T         # read the plan
uv run minion approve $T
uv run minion status $T       # repeat until state: COMPLETED
```

States on the way: `PREPARING`, `BASELINE`, `PLANNING`, `AWAITING_APPROVAL`, `APPROVED`, `EXECUTING`, `CHECKING`, `VERIFYING`, `REVIEWING`, `PUBLISHING`, `COMPLETED`. `AUTO_FIXING` appears when a check fails or a finding is fixed.

Expected at the end (durations will differ):

```text
state: COMPLETED
reason: draft pull request opened
pr_url: https://github.com/jacktang/open-minion-demo/pull/N
cost_usd: ...                                  (above 0)
approval: waiting (sha)
green lane: no, no paths are enrolled
elapsed: 14m 05s
progress:
  prepare        done     12s
  baseline       done     3m 10s
    CI                             build PASS, format PASS, sim PASS, unit PASS  https://github.com/...
  plan           done     40s
  plan approval  done     1m 00s
  code           done     1m 12s
  inner loop     passed   1m 02s
    checks                20s      inner:format PASS, inner:unit PASS  local Docker, image open-minion-demo-verify
  pr loop        passed   5m 04s
    CI                    5m 00s   build PASS, format PASS, sim PASS, unit PASS  https://github.com/...
  review loop    passed   35s
    review                30s
  publish        done     8s
  approval loop  waiting  20m 00s
    waiting               20m 00s
```

While it runs, the current phase shows `running` and what it is doing, such as `VERIFYING`, and the phases ahead show `pending`. A loop that auto-fixed adds `N auto-fix rounds`, and the numbers after `attempt` grow.

### 1.1 Inner loop

```bash
uv run minion logs $T | grep -E "LOOP_|PUSHED|CHECKING|AUTO_FIXING"
```

| Expect | Why it matters |
|---|---|
| `LOOP_STARTED ... loop=inner` comes before the first push of the change | Nothing unchecked reaches CI |
| `LOOP_ENDED ... loop=inner outcome=passed` | |
| `inner:format` and `inner:unit` results under `inner loop` in `status` | It ran in Docker, not in CI |
| If it auto-fixed: `auto_fix_rounds=1` or `2`, and the PR notes say `Inner loop: passed after ...` | |

A still-failing inner loop ends `outcome=failed` and pushes anyway: CI decides. Whether the model makes a mistake to fix is chance, so auto-fix cannot be forced here.

### 1.2 PR loop

```bash
gh pr view N -R $DEMO                 # draft, with Checks, Cost and perhaps Notes
gh pr diff N -R $DEMO
gh run list -R $DEMO --branch minion/$T
```

| Expect |
|---|
| The PR is a **draft** from branch `minion/TASK_ID` |
| Its Checks table has `format`, `unit`, `build`, `sim`, all `PASS`, with a link to the run |
| `logs` shows `LOOP_ENDED ... loop=pr outcome=passed` |
| Nothing under `.github/` or `.minion/` changed |
| The change meets the ticket: median of five readings, with host tests for the conversion |

### 1.3 Review loop

```bash
uv run minion findings $T
uv run minion logs $T | grep -E "loop=review|REVIEWING"
```

| Expect |
|---|
| `LOOP_ENDED ... loop=review outcome=passed` |
| The PR notes say `Review: N findings, none to fix automatically` or `Review: N findings fixed, M open` |
| Each `findings` line reads `round 1  severity outcome path:line  title (source)` |
| Every finding is also an inline comment on the PR |
| A fixed finding has outcome `fixed`, and CI ran again on the fix |

No findings is a valid result. Section 3 makes one happen.

### 1.4 Cost

```bash
uv run minion bill --issue 5
```

Expect rows for the plan and code agents, and `review` in loop `review`, then `total cost_usd: ...`. The total matches `cost_usd` in `status` and the Cost table in the PR.

## 2. Blocked and stopped runs (free, or nearly)

### 2.1 The inner loop cannot run

Quit Docker Desktop, then:

```bash
uv run minion run https://github.com/$DEMO/issues/6
uv run minion status TASK_ID
```

Expect `state: BLOCKED`, `reason: the inner loop cannot run: the Docker daemon is not running`, `cost_usd: 0.0000`, and no branch left behind. `status` also says `ended: this task will not resume; ...` with the command to start a new one, and shows `prepare  blocked`. The worker logs one `blocked (...)` line and no traceback. Start Docker again.

### 2.2 Reject a plan 💰 (planning only)

```bash
uv run minion run https://github.com/$DEMO/issues/6 --plan
uv run minion reject TASK_ID --reason "testing reject"
uv run minion status TASK_ID
gh api repos/$DEMO/branches --jq '.[].name'
```

Expect `state: REJECTED`, `reason: testing reject`, and no `minion/TASK_ID` branch.

### 2.3 Cancel 💰

Start issue #6 without `--plan`, wait for `state: EXECUTING`, then `uv run minion cancel TASK_ID`. Expect `state: CANCELLED`, `reason: cancelled by user`, and the branch removed.

### 2.4 Issue budget

Needs section 1, so that issue #5 has a cost. On a branch of the demo, set `budget.issue_usd: 0.001` in `.minion/factory.yaml`, then:

```bash
gh pr create --fill && gh pr merge --merge --admin
cd ../open-minion && uv run minion run https://github.com/$DEMO/issues/5
```

Expect `state: BLOCKED`, `reason: issue budget reached: $... of $0.001 already spent`, and no model call. **Restore `issue_usd: 10`** the same way.

### 2.5 A loop's time budget 💰 (optional)

The same way, set `loops.pr.max_minutes: 1` and run issue #6. CI takes longer than a minute, so expect `state: BLOCKED`, `reason: the pr loop's time budget ran out`. **Restore 45.**

## 3. Review loop, forced (optional) 💰

A rule the change is sure to break shows the findings and the fix. On a branch of the demo, add to `.minion/review/firmware.md`:

```markdown
- Every header file under `firmware/` starts with a comment line `// Owner: firmware team`.
  A header without it is a medium severity finding.
```

Merge it with `--admin`, then run issue #5 again. The ticket needs a new header.

Expect a finding with source `team-rules` and severity `medium`, then `AUTO_FIXING`, a second push that passes CI, outcome `fixed`, and `Review: 1 findings fixed, ...` in the PR notes. The agent may add the line on its first try, and the model chooses the severity, so this can take a second run. Remove the rule afterwards.

## 4. Approval loop

Use the PR from section 1. It needs no model. After each step, wait about 30 seconds and run:

```bash
uv run minion status $T
```

| # | Do | Expect in `status` |
|---|---|---|
| 4.1 | Nothing | `approval: waiting (sha)`. It stays so, and the PR stays open, until you act |
| 4.2 | `gh pr review N -R $DEMO --approve` | `approval: approved by YOU (sha)` |
| 4.3 | Push a commit to the branch (below) | `approval: waiting (NEW sha)`: the old approval no longer counts |
| 4.4 | `gh pr review N -R $DEMO --request-changes -b "test"` | `approval: changes requested (sha)` |
| 4.5 | Approve again | `approval: approved by YOU (sha)` |
| 4.6 | `gh pr ready N -R $DEMO && gh pr merge N -R $DEMO --merge` | `approval: merged by YOU (sha)` |

For 4.3, in the `open-minion-demo` folder:

```bash
git fetch && git switch minion/$T
echo >> README.md && git commit -am "test: a person's commit" && git push
git switch main
```

Then check:

```bash
uv run minion logs $T | grep -E "APPROVAL|loop=approval"
uv run minion stats
```

Expect one `APPROVAL status=...` line for each change, `LOOP_ENDED ... loop=approval outcome=passed detail=approved by YOU`, and in `stats` `approval: 1/1 decided PRs merged with an approval` and `median hours to approval`. Minion itself never approved or merged.

**4.7 Rejected** 💰. On another task's PR, `gh pr close N -R $DEMO`. Expect `approval: rejected (sha)`.

### 4.8 Green lane 💰

1. Through a PR to the demo, add to `.minion/factory.yaml`:

```yaml
loops:
  approval:
    green_lane:
      paths: [README.md]
```

Add the `approval:` block inside the existing `loops:`. Do not add a second `loops:` key.

2. Create an issue and run it:

```bash
gh issue create -R $DEMO -t "Document the serial line" \
  -b "Add a short section to README.md that describes the serial output. Change only README.md."
```

The label needs a review with no high or medium finding left open. Expect on its PR a comment `**Green lane** (sha): low risk. A person still decides.`, and `green lane: yes` in `status`.

3. Push a commit to that branch that also edits `firmware/alarm.h` (add a comment line). Expect a new comment `**Needs a person** (sha):` listing `files outside the enrolled paths` and `review did not cover this commit, or left a finding open`, and `green lane: no, ...`.

Close the PR, and remove the `green_lane` block.

## 5. Merge loop

No model. Start with `main` green.

```bash
uv run minion watch $DEMO        # "... is already watched" is fine: a merge in section 4 started it
uv run minion status $DEMO
```

Expect, within a minute:

```text
jacktang/open-minion-demo main: healthy
verified: abc1234  head: abc1234
as of ... UTC
```

`verified` and `head` are the newest commit of `main`. An open PR does not change them: nothing here happens until you merge.

### 5.1 A merge that breaks `main`

In the `open-minion-demo` folder:

```bash
git switch main && git pull
git switch -c test/break-alarm
sed -i.bak 's/deciC > 300/deciC > 320/' firmware/alarm.h && rm firmware/alarm.h.bak
git commit -am "Raise the alarm threshold" && git push -u origin HEAD
gh pr create --fill && gh pr merge --merge --admin
git switch main && git pull
```

The unit test expects an alarm at 30.1 °C, so CI on `main` fails. Watch `uv run minion status $DEMO` and the Actions tab:

| When | Expect |
|---|---|
| CI running | `healthy`, `head` moved, `verified` unchanged |
| First failure | `checking`: Minion reruns the failed jobs once |
| Second failure | `broken`, with `failing: unit ...` (probably `sim` too), `culprit: #N sha Raise the alarm threshold`, `revert: URL` |
| On PR #N | `**This change broke main** (sha): ... It passed before this change.` and a link to the revert |
| New PR | Draft `Revert #N: Raise the alarm threshold`, from `minion/revert-N-sha`, not merged. CI passes on it |

The two CI runs take a while, because of `build` and `sim`.

**5.2 A new task on a broken `main`** (free). `uv run minion run https://github.com/$DEMO/issues/6` ends `BLOCKED`, `checks already fail on the base commit: URL`.

**5.3 Heal.** Approve and merge the revert:

```bash
gh pr ready M -R $DEMO && gh pr review M -R $DEMO --approve && gh pr merge M -R $DEMO --merge
```

Expect `main: healthy` with no `failing`, `culprit` or `revert` lines. `uv run minion stats` shows `main: 1 breaks in ... merges (... per 100), 1 reverted` and `hours main was broken`.

### 5.4 Finding the culprit among several merges

Disabling the workflow leaves merges unchecked, as cancelled or skipped runs would.

```bash
gh workflow disable minion-verify.yml -R $DEMO
```

Make and merge two PRs, as in 5.1, in this order:

1. **Harmless:** add a line to `README.md`.
2. **Breaking:** the `sed` change above.

`status` stays `healthy` and `verified` does not move. Then:

```bash
gh workflow enable minion-verify.yml -R $DEMO
```

3. Merge a third, harmless PR.

| Expect |
|---|
| The third commit fails, is rerun, and `status` shows `broken`, with `note: finding the change: 3 suspects` (then 2) |
| Branches `minion/bisect/<sha>` appear one at a time, each with its own CI run |
| `culprit:` is the **second** PR, and only it gets the comment and the revert |
| No `minion/bisect/` branch is left: `gh api repos/$DEMO/branches --jq '.[].name'` |

This takes two or three CI runs after the failure, so allow for the simulator's time. Merge the revert, as in 5.3.

Do not use `[skip ci]` instead of disabling the workflow: the bisect branches would be skipped too.

**5.5 Stop.** `uv run minion watch $DEMO --stop` prints `stopped watching ...`.

## 6. Extras 💰

| Test | Do | Expect |
|---|---|---|
| Comments | Comment on an open Minion PR, then `uv run minion address TASK_ID` | A new task ID, a new commit on the same PR that acts on the comment, and a reply |
| Investigate | `uv run minion run ISSUE_URL --investigate`, then `uv run minion plan TASK_ID` | `COMPLETED`, `investigation report saved`, no PR |
| Harder tickets | Issues #6 to #9 | Record how far each gets: PR, or blocked and why |

## Not covered

- The rerun that forgives a flaky test, a merge queue, and `verified_branch`. The first and last have automated tests; the merge queue has none.
- A direct push to `main`, which the protection is there to prevent.
- `--local`, which the demo cannot use.
- Loops that are not built: beta and experiment, and the merge loop's agent fix.

## Clean up

```bash
uv run minion watch $DEMO --stop
git -C ../open-minion-demo switch main && git -C ../open-minion-demo pull
gh pr list -R $DEMO                                   # close test PRs: gh pr close N --delete-branch
gh api -X DELETE repos/$DEMO/branches/main/protection  # only if you do not want to keep it
```

Check that `main` is green, and that `factory.yaml` and the review rules are back to normal.

## Results

| Section | Date | Pass or fail | Task, PR, cost, notes |
|---|---|---|---|
| 0 Setup | | | |
| 1.1 Inner loop | | | |
| 1.2 PR loop | | | |
| 1.3 Review loop | | | |
| 1.4 Cost | | | |
| 2 Blocked and stopped | | | |
| 3 Review, forced | | | |
| 4 Approval loop | | | |
| 4.8 Green lane | | | |
| 5.1 to 5.3 Break and revert | | | |
| 5.4 Bisect | | | |
| 6 Extras | | | |
