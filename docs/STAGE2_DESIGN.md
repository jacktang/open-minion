# Stage 2 Design: Review Loop, Test Role and CI/CD Providers

**Date:** 2026-12-27 · **Status:** Slices 1–7 built and tested with a scripted model; slice 8 waits for the section 7.2 test
**Related:** [Roadmap](ROADMAP.md#stage-2-review-loop-and-cloudflare-workers-builds) · [MVP design](DESIGN.md)

## 1. Goal and scope

A reviewer gets a PR where the obvious problems are already fixed, and the rest are marked on the lines they concern.

| In | Out |
|---|---|
| Review agent with team review rules | Marking PRs ready, approving or merging |
| Auto-fix of high and medium findings | Reviewing PRs that people wrote |
| Addressing people's comments on a Minion PR | Webhooks or automatic reaction to comments |
| Test role | Web UI, sandbox |
| Team skills | Maintenance and on-call roles |
| A choice of CI/CD provider: GitHub Actions or Cloudflare Workers Builds | Minion deploying to production |

The roadmap starts stage 2 after the pilot passes. The pilot's failures may change the order in section 10.

## 2. Flow

```mermaid
flowchart TD
    A[Code agent] --> B[Verify]
    B -->|failed| A
    B -->|passed| T[Test role adds tests]
    T --> C[Verify]
    C -->|failed| F[Code agent fixes source]
    F --> C
    C -->|passed| R[Review agent]
    R -->|high or medium, first time| G[Code agent fixes findings]
    G --> H[Verify, then review again]
    H --> P[Open draft PR and post findings]
    R -->|otherwise| P
```

Everything happens in the existing workflow, before the PR is opened. New states: `TESTING`, `REVIEWING`.

**Limits.**

- Failed checks: `max_repairs` (2) in total for the task, as today.
- Findings: one fix round. This is separate from `max_repairs`, which differs from [MVP design §8.4](DESIGN.md#84-review-agent-later-proposed); otherwise failed checks would often leave no round for review.
- Cost and time: the same task limits cover every role. Pilot data should set whether $5 and 45 minutes still fit.

**The review never blocks a PR.** If the review agent fails or runs out of time, the PR opens and says "not reviewed". If a findings fix cannot pass checks, Minion adds a new commit restoring the last passing files, verifies it, and opens the PR with the findings still open. No history is rewritten.

## 3. Review agent

| | |
|---|---|
| Name | `minion_reviewer` |
| Tools | Read and search only |
| Sees | The issue, the diff, `AGENTS.md`, the checkout |
| Does not see | The plan, or the code agent's conversation and summary |
| Model | `agents.review.model`, else `agents.default.model` (section 9). With neither: `MINION_REVIEW_MODEL`, else `MINION_MODEL` |
| Limit | 8 minutes and 25 requests per pass |

It runs twice: a **general** pass, then a **team rules** pass if `.minion/review/*.md` exists. Rules are read from the base commit.

```python
class Finding(BaseModel):
    path: str
    line: int          # line in the new version of the file
    severity: Literal["high", "medium", "low"]
    title: str
    detail: str
```

Code, not the model, then:

1. drops findings that are not on a changed line;
2. sets `source` to `general` or `team-rules`;
3. merges duplicates on the same line;
4. keeps the 10 most severe.

The diff is produced by a new activity with external diff and text conversion turned off, and is cut off past a size limit. A cut-off diff is stated in the PR.

The second review after a fix is given the earlier findings and counts one as fixed only if it says so; it also reports new ones. If that second review fails, the fix stays and nothing is marked fixed. It does not start another fix round.

**Posting.** After the PR opens, findings are posted as one GitHub review of type `COMMENT`, each on its line. Fixed ones say which commit fixed them. The text goes through the same filter as the PR body, so it cannot mention people or close issues.

## 4. People's comments on the PR

```
minion address TASK_ID
```

This starts a short new workflow for the same issue. There is no polling and no webhook.

1. Read review comments and PR comments that Minion has not replied to. (GitHub's resolved state needs its GraphQL API, which is not used.)
2. **Keep only those from people with write access to the repository**, checked through the collaborator permission API. Anyone else's text never reaches the agent.
3. Check out the current branch head, including commits people pushed.
4. Run the code agent with those comments, then verify.
5. Push a new commit and reply under each comment with what changed or why nothing did.

Differences from a first run, each of which needs a test:

- It never deletes the branch, whatever the outcome.
- It never force-pushes. If the branch moved during the run, it stops as `BLOCKED`.
- It does not resolve threads. The person who commented does.
- If checks still fail after repairs, it puts the branch back with a new commit and stops as `BLOCKED`.
- It has its own cost and time limits, using the same values.

## 5. Test role

| | |
|---|---|
| Name | `minion_tester` |
| Tools | Read, search, write |
| May change | Test paths only |
| Job | Add missing tests for the diff and try inputs that break it |

- The path rule is enforced at commit time, like the protected paths: a change outside test paths rejects the test commit.
- Test paths come from `agents.test.paths`, defaulting to `tests/**`, `test/**`, `test_*`, `*_test.*` and `*.test.*`.
- If a new test fails, the code agent fixes the source. **It may not edit the tester's tests.** This also is checked at commit time.
- A test that is wrong therefore cannot be "fixed" away. When repairs run out, Minion restores the last passing files and lists the failing test in the PR for a person to judge.

The configured CI/CD provider (section 7) still decides pass or fail. "Verify" means that provider's run everywhere in this document.

## 6. Team skills

[Agent Skills](https://agentskills.io/specification) folders, `NAME/SKILL.md`, in `skills_dir` (default `.minion/skills/`). Each agent run gets Pydantic AI's `Skills` capability limited to the names on its `skills` line: the model sees names and descriptions and loads a skill when it applies. The worker checks each `SKILL.md` before any work, because the library only warns about a bad one. No new tool or loader. `.minion/` is already read-only to agents.

Skills from Minion and from a team, and the full config, are designed in [Factory config design](CONFIG_DESIGN.md).

## 7. CI/CD providers

A repository chooses **one** provider to verify Minion's commits. GitHub Actions stays the default, Cloudflare Workers Builds is the first alternative, and more can be added later. Code and pull requests stay on GitHub.

Minion uses the CI half only. Deployment stays with the provider: after a person merges, Workers Builds deploys the production branch as it is configured to.

### 7.1 Provider interface

```python
class Verifier(Protocol):
    def preflight(self, repo, checkout, base_sha, config) -> None: ...  # is the repository set up?
    def poll(self, repo, sha, branch, config) -> VerifyResult: ...      # result for one commit
    def cancel(self, repo, branch, config) -> None: ...                 # stop runs for the branch
```

- `VerifyResult` keeps its four states (`pending`, `passed`, `failed`, `infrastructure`), checks and log tail. `run_id` changes from a number to text.
- The workflow, repair loop and PR body use only this interface.
- GitHub Actions is `ci/github_actions.py`. A new provider is one module in `ci/` and one config block.
- The provider is read from the base commit, so a task cannot switch it.

```yaml
# .minion/factory.yaml
verify:
  provider: github-actions     # the default, so existing files still work
  workflow: minion-verify.yml
  required_steps: [format, lint, unit]
```

```yaml
verify:
  provider: cloudflare-builds
  worker: my-worker
```

### 7.2 Settle first: what a Workers build can reach

Preview builds run on every non-production branch, so agent-written code on `minion/**` is built **before any review**, and it can change the package scripts. The build holds variables, secrets and a token that can deploy. The documentation lists five default variables and does not include the API token, but does not say the build command cannot reach it.

**Test before building the provider:** in a throwaway account, have the build command print what it can reach: environment variable names, credential files and whether `wrangler whoami` succeeds. In the same test, check whether preview builds can be limited by branch, whether pushing an already built commit to a new branch starts a build, and what a build record contains.

| Result | Then |
|---|---|
| Nothing usable is reachable | Use it as designed below |
| The token or a secret is reachable | Allow it only for an account with no production access |

### 7.3 Workers Builds provider

| Need | How |
|---|---|
| Find the run | List the Worker's builds through the [Builds API](https://developers.cloudflare.com/workers/ci-cd/builds/api-reference/) and match the commit hash and branch |
| Result | One check, `cloudflare-build`: `PASS`, `FAIL` or `NOT_RUN`. No build within the start timeout is `BLOCKED` |
| Logs for repair | The end of the build log |
| Cancel | The API's cancel call |
| Preview URL | Cloudflare comments on the PR. The test must show this also works when the build ends before the PR exists |

**Protect the checks.** With GitHub Actions, the agent cannot edit the workflow. Here the build command is set in Cloudflare, but package scripts are in the repository, where the agent can edit them. So set the build command to `bash .minion/ci.sh`, which agents cannot write:

```bash
#!/usr/bin/env bash
set -euo pipefail
npm ci
npx tsc --noEmit
npx eslint .
npx vitest run
```

The agent still controls the source, tests and tool config files; changes to tests and config are flagged in the PR. `wrangler.toml`, `wrangler.json`, `wrangler.jsonc`, `package.json` and the lint, type and test config files are added to the flagged list.

**What is weaker than Actions:** one pass or fail instead of a result per step, and the build command lives outside the repository, so Minion cannot pin it to the base commit. The PR names the provider.

The worker needs `CLOUDFLARE_ACCOUNT_ID` and a user-owned API token with Workers Builds Configuration (Edit) and Workers Scripts (Read). Edit is more than reading needs, so use a token only for this.

### 7.4 Local provider

`minion run --local` and `minion address --local` run the required steps in Docker on the worker, for when CI is slow. Only the person starting the task can choose it; a repository cannot.

```yaml
verify:
  required_steps: [format, lint, unit]
  local:
    image: open-minion-verify
    steps:
      format: ruff format --no-cache --check .
      lint: ruff check --no-cache .
      unit: pytest -q -p no:cacheprovider
```

- Each step runs in a new container with a fresh copy of the commit's files: no network, no environment variables, no Linux capabilities, not root.
- The image must already hold every dependency, because there is no network. A step that needs a service, such as the demo's simulator, cannot run this way yet.
- The PR says the checks ran locally. GitHub Actions still runs on the push, but Minion does not wait for it, so read its result before merging.
- This runs agent-written code on your machine. A container is weaker isolation than a separate CI runner.

## 8. Data and commands

| Change | Detail |
|---|---|
| New table `findings` | task_id, round, seq, source, severity, path, line, title, outcome, comment_id |
| `usage` | Record the model of each run, since the reviewer may differ |
| `minion findings TASK_ID` | List findings and outcomes |
| `minion address TASK_ID` | Section 4 |
| `minion stats` | Adds the two review measures below |

Measuring without a UI:

- **Marked not useful:** share of posted findings with a 👎 reaction from someone with write access.
- **Acted on:** `minion stats` counts findings fixed by Auto-fix and 👍 reactions. A fix made by a person is not detected, so that share needs checking by hand.

A finding nobody reacts to counts as neither, so a low 👎 rate may only mean nobody is reacting.

## 9. Configuration, security and compatibility

The factory config is `.minion/factory.yaml`; the [README](../README.md#factory-config) lists every option. An old `.minion/config.yaml` is still read when there is no `factory.yaml`.

```yaml
models:
  opus: {api: anthropic, model: claude-opus-5-6, key_env: ANTHROPIC_API_KEY}
agents:
  review: {enabled: true, model: opus, fix: [high, medium]}   # fix: [] reports only
  test: {enabled: false}
```

- A repository defines models and agents choose them by name. The workflow passes a description of the model with each run; the worker builds it, reading the key from its environment then. Keys never enter the task history.
- Because the repository chooses `base_url` and `key_env`, the worker only calls the official Anthropic, OpenAI and DeepSeek hosts and those in `MINION_MODEL_HOSTS`, and `key_env` must end in `_API_KEY`.
- `.minion/factory.yaml` rejects unknown keys, so upgrade the worker before a repository adds any of these.
- A repository without them behaves as the MVP does.
- New workflow steps change Temporal history. Finish or cancel open tasks before upgrading, or guard the new steps with `workflow.patched`.
- The diff, comments, rules and build logs are untrusted text to every agent. The reviewer can be steered by text in the code it reviews, so **a clean review is never a reason to skip human review**.
- GitHub permissions do not change.

## 10. Build order

Each slice is one PR and useful alone.

| # | Slice | Done when |
|---|---|---|
| 1 | Review agent, report only | Findings appear on the right lines of a real PR; on 10 past diffs we have read every finding and judged it |
| 2 | Team review rules | A planted rule violation is found and labelled `team-rules` |
| 3 | Fix findings | A planted bug is fixed and re-reviewed; a fix that breaks checks still ends in a PR |
| 4 | `minion address` | A comment from a collaborator is addressed; one from anyone else is ignored |
| 5 | Test role | It cannot change source; the code agent cannot change its tests |
| 6 | Team skills | An agent reads and follows a skill |
| 7 | Provider interface | Existing tests pass with GitHub Actions behind the interface |
| 8 | Workers Builds provider | The section 7.2 test is recorded; on a test Worker, a task verifies, repairs a broken build and cancels |

Report only comes first so that noise is measured before anything acts on it. Slices 7 and 8 and the section 7.2 test do not depend on slices 1 to 6, so they can go first if the Workers repository is more urgent.

## 11. Decisions needed

1. Is one separate fix round for findings right, or must it share `max_repairs`?
2. Should the reviewer use a different model from the code agent?
3. Is the test role wanted in stage 2 by default, or off until the pilot shows missing tests?
4. Which repository is the Workers one, and is there a Cloudflare account with no production access for it?
