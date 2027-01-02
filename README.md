# Open Minion — Factory Agent

Open Minion turns a GitHub issue into a tested **draft** pull request. It plans, edits code with file tools only, checks the change in Docker and again in CI, has a second agent review it, and records every step. It never merges.

> **Project status:** early and under development. Not ready for production use. The full path described here has not yet been run end to end with a real model.

---

## Run the demo

[open-minion-demo](https://github.com/jacktang/open-minion-demo) is an ESP32 temperature alarm. Its CI compiles the sketch and runs it on a simulated board, so you need no hardware.

| Where | What runs there |
|---|---|
| Your computer | Temporal, the Minion worker and CLI, and the **inner loop**: `format` and `unit` in Docker |
| GitHub Actions | The result that counts: `format`, `unit`, `build` and `sim` (the simulator) |
| Model provider | The agents, with `deepseek-flash` |

The commands below are for macOS.

### 1. Install the tools

You need git, Python 3.12+, [uv](https://docs.astral.sh/uv/), the [Temporal CLI](https://docs.temporal.io/cli) and Docker Desktop (running).

```bash
brew install git uv temporal
brew install --cask docker-desktop # then open Docker Desktop once

git clone https://github.com/jacktang/open-minion.git
git clone https://github.com/jacktang/open-minion-demo.git
cd open-minion && uv sync
```

### 2. Prepare the demo repository

To use your own copy, fork it, then turn on **Issues** (Settings → General) and **Actions** (the Actions tab), which are off on a new fork. Use your owner name in the commands below, and open an issue for Minion to work on. A fork does not copy issues.

`main` must hold a version 2 `.minion/factory.yaml`, and its latest `minion-verify` run should be green.

### 3. Give Minion its keys

Create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) for the demo repository only:

| Repository permission | Access |
|---|---|
| Contents | Read and write |
| Pull requests | Read and write |
| Actions | Read and write |
| Issues | Read-only |

Then, in the `open-minion` folder:

```bash
cp .env.example .env
```

and set two lines in `.env`:

```bash
DEEPSEEK_API_KEY=...
MINION_GITHUB_TOKEN=...
```

`minion` reads `.env` from the folder you run it in. Never commit it or paste its values anywhere. **To approve Minion's pull requests yourself, use a GitHub App instead of a token.** With your token, you are the author, and GitHub does not let an author approve.

1. [Register a GitHub App](https://github.com/settings/apps/new). Any homepage URL will do. Turn **Webhook → Active** off, and give it the four repository permissions above.
2. On the app's page, note the **App ID** and generate a **private key**.
3. Choose **Install App** and select the demo repository only.
4. In `.env`, set `MINION_GITHUB_APP_ID` and `MINION_GITHUB_APP_KEY` (the path to the key file), and remove `MINION_GITHUB_TOKEN`. Unset `GITHUB_TOKEN` in your shell too, since a token takes precedence over the app.

### 4. Build the inner loop's image

Once, and again whenever the Dockerfile changes:

```bash
cd ../open-minion-demo
docker build -f .minion/verify.Dockerfile -t open-minion-demo-verify .minion
cd ../open-minion
```

Minion never downloads this image, and the containers have no network.

### 5. Start Temporal and the worker

In two terminals, both in the `open-minion` folder:

```bash
temporal server start-dev --db-filename temporal.db     # web UI: http://localhost:8233
```

```bash
uv run minion worker
```

### 6. Run a task

In a third terminal. Issues [#5 to #9](https://github.com/jacktang/open-minion-demo/issues) go from easy to hard, so start with #5:

```bash
uv run minion run https://github.com/jacktang/open-minion-demo/issues/5 --plan
```

It prints a task ID. With `--plan`, the task waits for you:

```bash
uv run minion plan TASK_ID        # read the plan
uv run minion approve TASK_ID     # or: minion reject TASK_ID --reason "..."
uv run minion status TASK_ID      # state, progress and durations, checks, cost and the PR link
uv run minion logs TASK_ID        # every step, including each loop
uv run minion findings TASK_ID    # what the review agent found
uv run minion bill --issue 5      # model cost; also --pr, --repo, --month 2027-01
```

The task then goes through these steps:

1. The coding agent writes the change.
2. **Inner loop:** `format` and `unit` run in Docker on your computer. Failures are auto-fixed, up to two rounds. Nothing has been pushed yet.
3. **PR loop:** Minion pushes `minion/TASK_ID`, and GitHub Actions runs all four steps. Failures are auto-fixed, up to two rounds. If they still fail, the task is blocked.
4. **Review loop:** the review agent reads the diff, and high and medium findings get one round of fixes.
5. Minion opens a draft pull request. The task is now complete.
6. **Approval loop:** you review, approve and merge. Minion records who approved which commit, and never approves. It merges only through the [merge queue](#merge-queue), which is off by default. `minion status TASK_ID` shows it.

7. **Merge loop:** Minion watches the checks on `main`. If a merge broke them, it comments on that PR and opens a draft revert. `minion status owner/repo` shows where `main` stands.

To enforce approval, protect `main` on GitHub: require one approval, and dismiss stale approvals.

To follow CI, open the repository's **Actions** tab. The `build` and `sim` steps first download the simulator image, so they take much longer than the inner loop.

To have Minion act on your comments on the pull request, or to stop a task:

```bash
uv run minion address TASK_ID
uv run minion cancel TASK_ID
uv run minion list
```

To test the loops one by one, with expected results, follow the [test plan](docs/TEST_PLAN.md).

### Run the demo's checks by hand

This needs no Minion, token or model. It is useful for checking a `minion/...` branch yourself. Run it in the `open-minion-demo` folder.

Format and unit tests, in the same image as the inner loop:

```bash
docker run --rm --network none -v "$PWD:/work" -w /work open-minion-demo-verify sh -c '
  for f in firmware/*.ino firmware/*.h tests/unit/*.cpp; do
    clang-format --style=file:.minion/clang-format --assume-filename=x.cpp < "$f" | diff -u "$f" - || exit 1
  done
  for f in tests/unit/*.cpp; do
    g++ -std=c++17 -Wall -Werror -Ifirmware "$f" -o /tmp/unit && /tmp/unit || exit 1
  done'
```

Compile and simulate, with [Velxio](https://github.com/davidmonterocrespo24/velxio) as CI runs it. These commands have not been tried on a Mac. If Docker reports no image for your platform, add `--platform linux/amd64` to `docker run`, which is slower.

```bash
VELXIO_IMAGE=$(awk '$1 == "VELXIO_IMAGE:" {print $2}' .github/workflows/minion-verify.yml)
docker run -d --name velxio -p 127.0.0.1:3080:8001 \
  -e SECRET_KEY=local-only -e DATA_DIR=/app/data \
  -e DATABASE_URL=sqlite+aiosqlite:////app/data/velxio.db \
  --entrypoint bash "$VELXIO_IMAGE" -c \
  '. /opt/esp-idf/export.sh && cd /app && exec uvicorn app.main:app --host 0.0.0.0 --port 8001'
curl -sf --retry 60 --retry-delay 2 --retry-all-errors http://127.0.0.1:3080/health

uv run --with pyyaml==6.0.3 --with websockets==15.0.1 python .minion/sim/run.py build
uv run --with pyyaml==6.0.3 --with websockets==15.0.1 python .minion/sim/run.py sim

docker rm -f velxio
```

A simulated pass is not a hardware test.

### Without GitHub Actions

`minion run --local` checks the pushed commit in Docker on your computer in place of CI. **The demo cannot use it:** its `build` and `sim` steps need the simulator, so the task stops at setup with `the inner loop's steps lack build, sim`. It works for a repository whose required steps can all run in the inner loop's image, such as this one:

```bash
docker build -f docker/verify.Dockerfile -t open-minion-verify .
uv run minion run --local ISSUE_URL
```

Minion still needs GitHub for the issue, the branch and the pull request.

### If something goes wrong

| What you see | What to do |
|---|---|
| `failed to spawn: temporal` or `command not found: temporal` | `brew install temporal`, and run `temporal` directly, not through `uv run` |
| `the inner loop cannot run: the Docker daemon is not running` | Open Docker Desktop |
| `the image ... is not on the worker` | Build it (step 4) |
| `the inner loop is required` | The repository's `factory.yaml` has no inner loop. It is read from the default branch, so merge the change there |
| `Permission ... denied`, or 403 on push | The token needs Contents: Read and write on that repository |
| A task is `BLOCKED` or `FAILED` | It does not resume. Fix the `reason`, then `minion run` the issue again, which gives a new task ID |
| `a task for this issue is already active` | `uv run minion list`, then `cancel` the task |

---

## Use it on your own repository

Commit these to its default branch:

1. `.minion/factory.yaml`, with the inner and pr loops (below).
2. A CI workflow that runs on pushes to `minion/**`, such as `.github/workflows/minion-verify.yml`, with one step for each name in `loops.pr.steps`. Copy the one here and adjust the install and check steps.

No workflow triggered by `minion/**` branches or their pull requests may get secrets or a write token, because it runs code an agent wrote. Then build the inner loop's image on the worker, holding every dependency, and run as in the demo.

| Setting in `.env` | Default |
|---|---|
| `MINION_MODEL` | `anthropic:claude-sonnet-5-6`, for agents with no model in `factory.yaml` |
| `MINION_HOME` | `~/.minion` |
| `TEMPORAL_ADDRESS` | `localhost:7233` |

**Develop Open Minion:** `uv run ruff format --check . && uv run ruff check . && uv run pytest`. The end-to-end tests are skipped unless `temporal` is on `PATH` or `TEMPORAL_BIN` is set.

---

## Factory config

`.minion/factory.yaml` in the repository Minion works on sets its models, agents, checks and limits. It is read from the base commit, so merge a change to the default branch first. Unknown keys are rejected: upgrade the worker first, and finish or cancel open tasks before upgrading.

```yaml
version: 2
defaults: true                    # Minion's skill for each role
team: .minion/team                # see Skills below
skills_dir: .minion/skills        # must be under .minion/
instructions: AGENTS.md

models:                           # keys stay in the worker's .env
  flash:
    api: openai                   # openai (also DeepSeek and compatible servers) | anthropic
    model: deepseek-flash
    base_url: https://api.deepseek.com   # omit for the official endpoint of `api`
    key_env: DEEPSEEK_API_KEY     # must end in _API_KEY; omit if the server needs no key
  opus:
    api: anthropic
    model: claude-opus-5-6
    key_env: ANTHROPIC_API_KEY
    # price: {input: 5, output: 25}  # USD per million tokens; replaces any known price

agents:                           # who does the work
  default:     {model: flash}     # used by an agent without `model`
  plan:        {skills: []}
  investigate: {skills: []}
  code:        {skills: [add-a-sensor]}
  test:        {enabled: false, skills: []}           # may only write test files (`paths`)
  review:      {model: opus, skills: []}

loops:                            # when each check runs, in this order
  inner:                          # required: before the first push, in Docker on the worker
    image: my-verify
    auto_fix_rounds: 2            # 0 to 5
    max_minutes: 15               # then the change is pushed anyway
    steps:
      format: "..."
      lint: "..."
      unit: "..."
  pr:                             # required: CI on the pushed commit, the result that counts
    provider: github-actions      # github-actions | cloudflare-builds (see below)
    workflow: minion-verify.yml
    steps: [format, lint, unit]
    auto_fix_rounds: 2            # 0 to 5
    max_minutes: 45               # then the task is blocked
  review:                         # always runs
    fix: [high, medium]           # fix: [] reports only
    rules_dir: .minion/review     # team review rules, *.md
    max_minutes: 15               # then the findings are left for a person
  approval:                       # optional: watches the PR until it is merged or closed
    max_days: 14
    green_lane:                   # labels low-risk commits; approves nothing
      paths: ["docs/**", "*.md"]  # none by default
      max_lines: 50
  merge:                          # optional: watches main
    quick:                        # checks of main and of queued PRs
      workflow: minion-verify.yml # default: loops.pr.workflow
      steps: [format, unit]       # default: loops.pr.steps
      max_minutes: 60             # then a commit counts as not checked
    # full:                       # with `queue`: once for each batch
    #   workflow: minion-full.yml
    #   steps: [format, unit, e2e]
    #   max_minutes: 180
    # queue:                      # lets Minion merge; see Merge queue below
    #   batch_size: 5
    #   max_wait_minutes: 30
    verified_branch: verified     # none by default: moved to the last commit that passed
    on_break: revert              # comment | revert (a draft PR)

budget:                           # model cost only, not CI minutes
  task_usd: 5                     # one run
  issue_usd: 10                   # every run for one issue, `address` included
  # month_usd: 100                # not built yet

limits:
  max_minutes: 90                 # the whole task, planning and coding included
```

The inner loop's failures are auto-fixed for up to its `auto_fix_rounds`. The change is then pushed even if checks still fail, and CI decides.

`plan`, `investigate` and `code` take `model` and `skills`. `test` also takes `enabled` and `paths`. `review` takes `model` and `skills`; its `fix` and `rules_dir` are in `loops.review`. An agent with no model anywhere uses the worker's `MINION_MODEL`.

**Approval and the green lane.** An approval counts only from a person with write access, on the current head commit, while nobody with write access asks for changes. With `green_lane.paths` set, each commit gets a comment: **green lane** or **needs a person**, with the reasons. Green lane needs every changed file in `paths`, at most `max_lines` changed lines, no test, build or agent settings changed, CI passed, and a review that covered the commit and left nothing above low open. It is read with the task's config. The worker checks the pull request every 5 minutes (`MINION_APPROVAL_POLL_SECONDS`), then every 30 after a day, so it must be running to record anything.

**Keeping main healthy.** The first merge the approval loop sees starts one watch per repository; `minion watch owner/repo` starts it by hand, and `--stop` ends it. It watches every merged PR, not only Minion's. A failing run is rerun once before it counts. If several PRs are suspects, because runs were cancelled, Minion bisects them by pushing temporary `minion/bisect/…` branches. It never pushes to `main`. Your repository needs:

- CI on pushes to `main`, not cancelled by the next push: `cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}`.
- CI on `minion/**` branches, as above, for bisecting and for the revert PR.
- With GitHub's merge queue (organization repositories only), `merge_group` in the workflow's triggers.

Only GitHub Actions is watched. The worker looks every 2 minutes (`MINION_MAIN_POLL_SECONDS`).

**Cost.** Each model run is a row on the worker's ledger, with its issue, task, loop, agent and model. The budgets are checked against it before every agent run. `minion bill` reads it, and each pull request shows its task's cost. The ledger is the file `MINION_HOME/minion.duckdb`, so each worker counts only its own spending.

**Model safeguards.** The repository chooses `base_url`, so the worker sends requests only to the official Anthropic, OpenAI and DeepSeek hosts, plus hosts you list in its `.env`, such as `MINION_MODEL_HOSTS=localhost:11434`. A listed host can be given any `*_API_KEY` the repository names, so list only hosts you trust.

### Merge queue

With `loops.merge.full` and `loops.merge.queue` set, Minion merges pull requests in batches, running the slow CI **once per batch** ([design](docs/MERGE_LOOP_DESIGN.md)). It is off by default. It needs GitHub Actions.

1. Approve the PR, then add the label **`minion:queue`**. It must target the default branch, not be a draft or from a fork, and have an approval of its newest commit from someone with write access.
2. The quick checks run on the default branch with the PR merged in (`minion/queue/<pr>`).
3. Once `batch_size` PRs pass, or the oldest has waited `max_wait_minutes`, Minion merges them on `minion/batch/<id>` and runs the full workflow there.
4. If it passes, the PRs are merged in order. If it fails, or quick checks fail, each PR gets a comment and `minion:queue` becomes `minion:batch-failed`. Fix the cause and add the label again.

Start it with `minion watch owner/repo`; `minion status owner/repo` shows the queue. Your repository needs:

- Your quick workflow on pushes to `minion/**` except `minion/batch/**`, and to `main`:
  `branches: [main, "minion/**", "!minion/batch/**"]`
- A full workflow on pushes to `minion/batch/**` only.
- Branch protection on `main` that requires pull requests and approvals, and not "Require branches to be up to date" or "Require linear history".
- Merge commits allowed on the repository.
- The GitHub App or token needs the `workflows` permission to merge PRs that change `.github/workflows/`. Without it, merge those by hand.

Automatic fixes of failed checks are not built yet.

### Cloudflare Workers Builds

Not yet run against a Cloudflare account.

```yaml
loops:
  pr:
    provider: cloudflare-builds
    worker: my-worker
```

In the repository, add `.minion/ci.sh` with the checks, which agents cannot edit:

```bash
#!/usr/bin/env bash
set -euo pipefail
npm ci
npm test
```

In the Worker's build settings, set both build commands to `bash .minion/ci.sh` and the preview command to `true`. Otherwise every branch is deployed, including code nobody has read. `loops.pr.allow_previews: true` accepts that.

On the worker, set `CLOUDFLARE_ACCOUNT_ID`, a user-owned `CLOUDFLARE_API_TOKEN` (Workers Builds Configuration: Edit, Workers Scripts: Read) and `MINION_CLOUDFLARE_WORKERS`.

## Skills

Skills follow the [Agent Skills](https://agentskills.io/specification) layout, one folder per skill with a `SKILL.md`, and are loaded by Pydantic AI's `Skills` capability. They come from three places:

| Named in `factory.yaml` as | Comes from |
|---|---|
| `add-a-sensor` | The project: `skills_dir/add-a-sensor/` |
| `team:code-style` | The team: `skills/code-style/` in `team` |
| `minion:code-review` | Minion, one skill per role |

```yaml
defaults: true                 # each agent gets Minion's skill for its role
team: .minion/team             # default, or {repo: your-org/team-factory, ref: v1.0.0, path: .}
agents:
  default: {skills: [team:code-style]}            # every agent
  code:    {skills: [add-a-sensor]}
  review:  {without: [minion:code-review], skills: [team:code-review]}
```

A team folder holds `skills/` and `review/` (rules for the review agent), never config. A team repository must be listed in the worker's `.env`, such as `MINION_TEAM_REPOS=your-org/team-factory`, and `ref` is a tag or a full commit SHA.

```markdown
---
name: add-a-sensor          # the folder's name: lowercase letters, digits and hyphens
description: When adding a sensor
---
# Adding a sensor
1. ...
```

To install a skill, copy its folder into `skills_dir`, name it on an agent, and merge. An agent sees the name and description of its skills, with `team:x` shown as `team-x`, and loads one when it applies. A named skill that is missing or has no `description` blocks the task. Agents cannot edit skills, and cannot run a skill's scripts, having no shell. The task log lists what each agent was offered.

```bash
minion findings TASK_ID          # what the review found
minion address TASK_ID           # act on PR comments from people with write access
```

## Contributing

Contributions, architecture discussions, bug reports, and feature proposals are welcome.

Before submitting a pull request:

1. Discuss significant architectural changes through an issue.
2. Add or update tests for behavioral changes.
3. Ensure code passes the project's configured quality checks.
4. Document changes to public interfaces and configuration.
5. Avoid introducing mandatory infrastructure without a clear requirement.

Contribution guidelines will be added as the project matures.

---

## License

[MIT](LICENSE)

---

**Open Minion — Factory Agent**

*Build a software factory, not just another coding agent.*