# Plan: verify with Cloudflare Workers Builds

**Date:** 2026-12-30 · **Status:** Steps 1 to 3 written against the documentation. Not run against a Cloudflare account (section 7)
**Design:** [Stage 2, section 7](STAGE2_DESIGN.md#7-cicd-providers). This plan adds what has changed since, and the order of work.

## 1. Goal

A repository can say that Cloudflare Workers Builds checks Minion's commits instead of GitHub Actions:

```yaml
verify:
  provider: cloudflare-builds
  worker: my-worker
```

A failed build is repaired like a failed Actions run. Code and pull requests stay on GitHub, and deploying after a merge stays with Cloudflare.

## 2. What Cloudflare's documentation says now

Read on 2026-12-30. None of it has been tried on an account.

| Topic | Documentation | Effect on the design |
|---|---|---|
| Non-production branches | Run a preview command, by default `npx wrangler preview` | **New risk:** agent-written code is not only built but deployed as a Preview, before any review |
| Build token | The API token authorizes uploads and deployments | The probe must show whether the build command can reach it |
| Build variables and secrets | Available to the build, deploy and preview commands | Agent-edited package scripts can read them |
| [Builds API](https://developers.cloudflare.com/workers/ci-cd/builds/api-reference/) | Builds are listed per Worker, with logs and cancel. No filter by commit or branch | Minion lists builds and matches the commit itself |
| API token for Minion | User-owned, Workers Builds Configuration (Edit) and Workers Scripts (Read) | As designed |
| [GitHub integration](https://developers.cloudflare.com/workers/ci-cd/builds/git-integration/github-integration/) | Each build is a GitHub check run whose details link holds the build ID, and a PR comment holds the status | A second way to find the build for a commit |

The pages read do not list the values of a build's `status` and `build_outcome`.

### The Preview risk

The design limits what the build command does with `bash .minion/ci.sh`, which agents cannot edit. That does not limit the code being deployed: a Preview runs the agent's Worker at a URL, with whatever the Preview is bound to.

**Proposed:** on a repository that Minion works on, set the preview command to one that does nothing, such as `true`. The build result then reflects only the checks. People lose automatic preview URLs on every branch of that repository, not only Minion's. If the probe or the settings show another way to exclude `minion/**` from previews alone, use that.

## 3. Work

| # | Step | Who | Done when |
|---|---|---|---|
| 0 | **Probe.** A throwaway account and a small test Worker. Run `scripts/workers_build_probe.sh`, and record the answers to section 4 | You | Answers recorded in this file |
| 1 | **Make the provider interface real.** No behaviour change | Minion repo | Existing tests pass; no code outside `ci/` names a provider |
| 2 | **Cloudflare provider**, against a fake API built from responses captured in step 0 | Minion repo | Tests for pass, fail, pending, no build, cancel and API errors |
| 3 | **Setup checks** before a task starts | Minion repo | A wrong setup blocks with a message that says what to change |
| 4 | **Live test** on the test Worker | Both | A task verifies, repairs a broken build and cancels |

Step 1 can start now. Steps 2 and 3 depend on the probe.

### Step 1: the interface

- `verify` becomes one block per provider. `workflow` and `required_steps` belong to GitHub Actions and local checks; `worker` belongs to Cloudflare.
- `cancel` takes the repository's config, since Cloudflare needs the Worker's name. `cancel_checks` and `cleanup` name `github-actions` directly today.
- `run_id` accepts text as well as numbers, so that histories recorded before the change still replay.
- Error messages stop saying "workflow" and "Actions".

### Step 2: the provider

`minion/ci/cloudflare_builds.py`, one module.

| Need | How |
|---|---|
| Find the build | List the Worker's builds and match the commit hash and branch |
| Result | One check, `cloudflare-build`. An outcome that means Cloudflare failed, not the code, is `infrastructure` and is not repaired |
| Logs for repair | The end of the build log |
| Cancel | The cancel call, for running builds on the task's branch |
| Keys | `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` in the worker's `.env`, never given to an agent |
| Which Workers | Only those listed in `MINION_CLOUDFLARE_WORKERS`, so that a repository cannot read another Worker's logs |

The baseline check needs care. Minion first checks the base commit on a new branch. If pushing an already built commit starts no build, the baseline must accept that commit's earlier build on the production branch.

### Step 3: setup checks

Block the task unless:

- `.minion/ci.sh` exists at the base commit;
- the Worker is allowed and connected to this repository;
- its build command is `bash .minion/ci.sh`;
- its preview command does nothing, or the repository has accepted the risk explicitly.

Reading the settings from the API covers the weakness noted in the design, that the build command lives outside the repository. Changed `package.json`, `wrangler` and test configuration files are also added to the files flagged in the PR.

## 4. What the probe must answer

1. Which variables, credential files and tokens can the build command reach?
2. Can previews be limited by branch? Does a preview command of `true` leave a successful build?
3. Does pushing an already built commit to a new branch start a build?
4. What does a build record contain, and what are its status and outcome values? Save one passed and one failed response, with secrets removed.
5. Does a fine-grained GitHub token read the build's check run? If so, use it to find the build.

**Stop rule:** if the build command can reach the deploy token or a secret, the provider is allowed only for an account with no production access.

## 5. Order against the pilot

The [next stage plan](NEXT_STAGE_PLAN.md) leaves Workers Builds out, so that the first runs and the pilot come first. The probe and step 1 are small and can run beside it. Steps 2 to 4 compete with the pilot for attention.

The pilot repository is ESP32 firmware and cannot test this. A separate test Worker repository is needed.

## 6. Decisions needed

1. Is there a Cloudflare account with no production access for the test?
2. May previews be switched off on the repositories Minion works on?
3. Should steps 2 to 4 wait for the pilot's first results?

## 7. What was built, and what is still unproven

Steps 1 to 3 are in the code, with tests against a fake API. Two things differ from sections 3 and 4:

- `cancel` still takes only the repository and branch. It cancels at every allowed Worker, which is safe because a branch belongs to one task, and it keeps tasks that were already running unaffected.
- Setup checks do not confirm that the Worker is connected to this repository: the fields of `git_repository` are not documented. A wrong Worker finds no build and the task is blocked.

Check these guesses with the probe's responses. All are in `minion/ci/cloudflare_builds.py`, marked `ASSUMED` where the code depends on them:

| Guess | If wrong |
|---|---|
| A finished build's `build_outcome` is `success`, `fail` or `failure` | An unknown value counts as infrastructure: nothing passes by mistake, but failures are not repaired |
| An unfinished build has no `build_outcome` | A running build could end the wait too early |
| Logs are `{"lines": [[time, text]], "cursor", "truncated"}` | The repair sees the raw response instead |
| Builds are listed newest first, with `page` and `per_page` | A build on a busy Worker may not be found |
| Settings have `production_settings` and `previews_base_config` with `build_command` and `deploy_command` | Every task is blocked at setup |
