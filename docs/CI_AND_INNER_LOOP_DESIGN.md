# Design: CI providers and the inner loop

**Date:** 2026-12-30 · **Status:** Proposed, not built
**Related:** [Loops](LOOPS_DESIGN.md), which proposes `loops:` in place of section 2's `ci` and `inner_loop` · [Config design](CONFIG_DESIGN.md) · [Cloudflare plan](CLOUDFLARE_BUILDS_PLAN.md) · [Next stage](NEXT_STAGE_PLAN.md)

## 1. Two loops

| | Inner loop | CI (outer loop) |
|---|---|---|
| When | Before the push | After the push |
| Purpose | Find and fix mistakes quickly | The result that goes on the pull request |
| Who runs the steps | Minion, in a sandbox | A CI server |
| Options | Local Docker, E2B | GitHub Actions, Cloudflare Workers Builds, Jenkins |
| Required | No | Yes |

Jenkins is the local CI provider: the equal of GitHub Actions, run by you. Docker and E2B only run the inner loop, so a passing inner loop never counts as a passing result.

**This removes `minion run --local`**, which used Docker in place of CI.

## 2. `factory.yaml`

`verify` splits into `ci` and `inner_loop`. Nothing else changes. The whole file:

```yaml
version: 2

defaults: true                    # each agent gets Minion's skill for its role
team: .minion/team                # or {repo: owner/name, ref: v1.0.0, path: .}
skills_dir: .minion/skills
instructions: AGENTS.md

models:
  flash:
    api: openai                   # openai (also DeepSeek and compatible) | anthropic
    model: deepseek-flash
    base_url: https://api.deepseek.com
    key_env: DEEPSEEK_API_KEY     # the key is in the worker's .env
    # price: {input: 0.3, output: 1.2}   # USD per million tokens, if not known

agents:
  default:     {model: flash, skills: []}
  plan:        {skills: []}       # every agent takes model, skills, without
  investigate: {skills: []}
  code:        {skills: []}
  test:        {enabled: false, skills: []}
  review:      {enabled: false, fix: [high, medium], rules_dir: .minion/review, skills: []}

ci:                               # required: the result that counts
  provider: jenkins               # github-actions | cloudflare-builds | jenkins
  required_steps: [format, lint, unit]
  job: open-minion                # jenkins only
  # workflow: minion-verify.yml   # github-actions only (the default name)
  # worker: my-worker             # cloudflare-builds only; no required_steps
  # allow_previews: false         # cloudflare-builds only

inner_loop:                       # optional: check and fix before the push
  max_rounds: 2                   # repairs before pushing anyway, 0 to 5
  image: open-minion-verify       # used by Docker
  template: open-minion-verify    # used by E2B
  steps:
    format: ruff format --no-cache --check .
    lint: ruff check --no-cache .
    unit: pytest -q -p no:cacheprovider

limits:
  max_cost_usd: 5
  max_minutes: 45
  max_repairs: 2                  # repairs after CI fails, 0 to 5
```

| Key in `ci` | GitHub Actions | Cloudflare | Jenkins |
|---|---|---|---|
| `required_steps` | Job names | Not used | Stage names |
| Its own key | `workflow` | `worker`, `allow_previews` | `job` |
| Pipeline agents cannot edit | `.github/` | `.minion/ci.sh` | `.minion/Jenkinsfile` |

**Version 1 files are still read**: `verify` becomes `ci`, and `verify.local` becomes `inner_loop`. A task logs a notice to update the file.

### Set on the worker, not in the repository

```bash
MINION_RUNNER=docker              # docker | e2b; unset turns the inner loop off
E2B_API_KEY=                      # with E2B
E2B_API_URL=                      # E2B Embed only; unset means E2B cloud
E2B_SANDBOX_URL=                  # E2B Embed only
JENKINS_URL=http://localhost:8080
JENKINS_USER=
JENKINS_API_TOKEN=
MINION_JENKINS_JOBS=open-minion   # the jobs Minion may trigger and read
```

A repository says what to run. The machine's owner says where agent-written code runs and where keys are sent.

A runnable example of a local E2B sandbox is in [examples/e2b-local](../examples/e2b-local/README.md).

## 3. Inner loop

1. Before changing anything, run the steps on the base commit. If they fail, skip the inner loop for this task and say so.
2. After the coding agent, run the steps on the new commit.
3. On failure, give the coding agent the log and repeat, up to `max_rounds`.
4. Push in any case. CI decides.

Each step gets a fresh sandbox holding only the commit's files: no tokens, no `.git`, no network. Dependencies must be in the image or template. Agents still have file tools only: they do not run commands themselves.

The pull request and `minion stats` record the rounds used, so the pilot can show whether the loop reduces CI runs.

## 4. Jenkins provider

**Job setup**, done once by the owner: a Pipeline job from SCM, script path `.minion/Jenkinsfile`, one parameter `COMMIT` used as the branch to build, and a read-only GitHub credential for checkout.

```groovy
pipeline {
  agent { docker { image 'open-minion-verify'; args '--network none' } }
  stages {
    stage('format') { steps { sh 'ruff format --no-cache --check .' } }
    stage('lint')   { steps { sh 'ruff check --no-cache .' } }
    stage('unit')   { steps { sh 'pytest -q -p no:cacheprovider' } }
  }
}
```

| Need | How |
|---|---|
| Start | `buildWithParameters` with `COMMIT`, after looking for a build that already has it. A Jenkins on a laptop cannot receive GitHub webhooks |
| Find | The queue item gives the build number |
| Results | One check per stage, from the [Pipeline: REST API plugin](https://plugins.jenkins.io/pipeline-rest-api/) (`wfapi/describe`) |
| Log | The failed stage's node log |
| Cancel | Stop the build, or remove it from the queue |

Stage results `SUCCESS` and `FAILED` are documented. Anything else counts as not passed, and an aborted build is not repaired.

**Safety**

- The pipeline file is under `.minion/`, which agents cannot write. The files it runs, such as tests, are still agent-written.
- Build in a container with no credentials and no network, never on the Jenkins machine itself.
- Setup checks block a task unless the job is allowed, exists, and `.minion/Jenkinsfile` is present. Whether the job really uses that file is read from the job's configuration where the token may read it.

## 5. Order of work

| # | Step | Needs from you |
|---|---|---|
| 1 | Merge the Cloudflare provider (PR #20) | Review |
| 2 | `factory.yaml` version 2, reading version 1; remove `--local` | |
| 3 | Jenkins provider, tested against a fake | |
| 4 | Jenkins live test | Jenkins on your machine |
| 5 | Inner loop with Docker | |
| 6 | E2B as a second runner: cloud first, then Embed | An E2B key; for Embed, a Linux machine or VM with KVM |

Steps 2 and 3 can be built without anything from you. Between 1 and 4, a run on the demo repository with GitHub Actions is still worth doing: nothing built since the first two live runs has met a real model.

## 6. Decisions needed

1. Are the names `ci` and `inner_loop` right?
2. Is the inner loop for checks only, as written here, or should agents also run commands while they work?
3. For E2B Embed: which machine? On a Mac it needs a Linux VM, an M3 or newer chip and macOS 15 or newer.
