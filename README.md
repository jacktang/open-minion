# Open Minion — Factory Agent

**An open-source, AI-native software factory for turning engineering tasks into verified, reviewable pull requests.**

Open Minion is a lightweight **Factory Agent** platform that orchestrates AI coding agents, isolated development environments, automated validation, and GitHub delivery.

Instead of treating an AI agent as a standalone coding assistant, Open Minion treats software development as an end-to-end engineering workflow:

**Task → Plan → Code → Test → Review → Pull Request**

The goal is to make AI-driven software development repeatable, observable, controllable, and auditable.

> **Project status:** Early-stage / under development. Architecture and implementation are evolving. Not yet recommended for production use.

---

## Why Open Minion?

AI coding agents are becoming increasingly capable, but using them reliably in engineering teams introduces several challenges:

- **Execution isolation:** Agents need controlled environments to inspect, modify, and test code.
- **Workflow orchestration:** A coding task involves multiple steps, retries, validation, and state transitions.
- **Quality assurance:** Generated code must pass deterministic checks before delivery.
- **Human oversight:** Sensitive operations and important decisions should require approval.
- **Observability:** Teams need visibility into agent runs, tool calls, execution time, and costs.
- **Reproducibility:** Engineering work should be traceable from the original task to the final code changes.

Open Minion provides the factory infrastructure around coding agents, rather than building another coding agent from scratch.

## Core principles

1. **Replaceable parts** — Keep the factory workflow separate from the agent library, sandbox and model provider.
2. **Isolated execution** — Run repository code only in disposable environments, never on the worker.
3. **Deterministic validation** — Use tests, linters, type checks, and policy checks as quality gates.
4. **Human-in-the-loop** — Require approval for privileged or high-impact operations.
5. **Observable by default** — Capture execution traces, costs, failures, and workflow events.
6. **Lightweight architecture** — Add infrastructure only for a clear need; the MVP runs a CLI, one worker and Temporal.
7. **Auditable delivery** — Maintain a traceable history of tasks, attempts, decisions, and GitHub operations.



---

## MVP

One team, one Python repository, driven from the command line:

```text
minion run https://github.com/OWNER/REPO/issues/123 --plan
minion plan TASK_ID
minion approve TASK_ID
minion status TASK_ID
```

*The MVP is implemented and tested against a stand-in GitHub. It has not yet run against a real repository or model.*

- Plans first, with optional approval.
- Edits code with file tools only; the worker never runs repository code.
- Checks the change in Docker before the first push, and auto-fixes what fails (the inner loop).
- Verifies each pushed commit with a GitHub Actions workflow that holds no secrets.
- Makes at most two auto-fix rounds in each loop, by default.
- Opens a **draft** pull request with the check results. It never merges.

A web UI and multi-repository support come later.

## Stack

| Concern | Choice |
|---|---|
| Language | Python |
| Agent | Pydantic AI and Pydantic AI Harness |
| Verification | GitHub Actions (E2B sandbox later) |
| Durable workflow | Temporal |
| Task records | DuckDB 2.0 |
| Observability | Logfire |
| Delivery | GitHub |

## Documentation

- [Product requirements](docs/minion-prd.md)
- [Design](docs/DESIGN.md)

---

## Getting started

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), git, the [Temporal CLI](https://docs.temporal.io/cli) and Docker on the worker.

**Prepare the pilot repository** (commit to its default branch):

1. Add `.minion/factory.yaml` and `.github/workflows/minion-verify.yml`. Copy the ones here and adjust the install and check steps.
2. Build the image the inner loop runs in, on the worker: here, `docker build -t open-minion-verify -f docker/verify.Dockerfile .`. It runs without network, so the image must hold every dependency. Minion never downloads an image: a task is blocked until the worker has it.
3. Make sure no workflow triggered by `minion/**` branches or their pull requests gets secrets or a write token. See [Design §10](docs/DESIGN.md).

**Settings.** Copy the example file and fill in a model key and GitHub access:

```bash
cp .env.example .env
```

`minion` reads `.env` from the directory you run it in; variables already set in your shell take precedence. Never commit it. For GitHub, use either:

- a GitHub App (`MINION_GITHUB_APP_ID`, `MINION_GITHUB_APP_KEY`) with Contents, Pull requests and Actions read and write, and Issues read; or
- `MINION_GITHUB_TOKEN`, a fine-grained token for that one repository with the same permissions, for a trial.

**Run**, in three terminals:

```bash
temporal server start-dev --db-filename temporal.db
uv run minion worker
uv run minion run https://github.com/OWNER/REPO/issues/123 --plan
```

| Setting | Default |
|---|---|
| `MINION_MODEL` | `anthropic:claude-sonnet-5-6`, for agents with no model in `factory.yaml` |
| `MINION_HOME` | `~/.minion` |
| `TEMPORAL_ADDRESS` | `localhost:7233` |

**Develop:** `uv run ruff format --check . && uv run ruff check . && uv run pytest`. The end-to-end tests are skipped unless `temporal` is on `PATH` or `TEMPORAL_BIN` is set.

### ESP32 demo (simulated board)

[open-minion-demo](https://github.com/jacktang/open-minion-demo) is a firmware project whose workflow compiles the sketch and runs it on a simulated ESP32 ([Velxio](https://github.com/davidmonterocrespo24/velxio), in Docker on the GitHub runner). You need no board and no local Docker. Give your GitHub token access to that repository, then:

```bash
uv run minion run https://github.com/jacktang/open-minion-demo/issues/1 --plan
```

Results and licence notes are in [the simulator plan](docs/FIRMWARE_SIM_PLAN.md).

---

## Factory config

`.minion/factory.yaml` in the repository Minion works on sets its models, agents, checks and limits. It is read from the base commit, so merge a change to the default branch first. Unknown keys are rejected: upgrade the worker first, and finish or cancel open tasks before upgrading. A `.minion/config.yaml` is still read when there is no `factory.yaml`.

```yaml
version: 1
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

agents:
  default:     {model: flash}     # used by an agent without `model`
  plan:        {skills: []}
  investigate: {skills: []}
  code:        {skills: [add-a-sensor]}
  test:        {enabled: false, skills: []}           # may only write test files (`paths`)
  review:      {enabled: true, model: opus, fix: [high, medium], skills: []}   # fix: [] reports only

verify:
  provider: github-actions        # github-actions | cloudflare-builds (see below)
  workflow: minion-verify.yml
  required_steps: [format, lint, unit]
  local: {image: my-verify, steps: {format: "...", lint: "...", unit: "..."}}   # for --local

limits: {max_cost_usd: 5, max_minutes: 45, auto_fix_rounds: 2}   # auto_fix_rounds: 0 to 5
```

**`verify.local` is required:** it is the inner loop. Its `steps` run in Docker on the worker before the first push, and failures are auto-fixed for up to `verify.local.auto_fix_rounds` rounds (default 2). The change is then pushed even if they still fail, and CI decides.

### Version 2: loops

`version: 2` replaces `verify` with `loops`, which says when each check runs and how often it auto-fixes. `agents` keeps saying who does the work. The review loop is required here, so `agents.review` takes only `model` and `skills`.

```yaml
version: 2
loops:
  inner:                      # required: before the first push, in Docker
    image: my-verify
    auto_fix_rounds: 2
    steps:
      unit: pytest -q -p no:cacheprovider
  pr:                         # required: the result that counts
    provider: github-actions
    required_steps: [format, lint, unit]
    auto_fix_rounds: 2
  review:
    fix: [high, medium]
    rules_dir: .minion/review
limits: {max_cost_usd: 5, max_minutes: 45}
```

`plan`, `investigate` and `code` take `model` and `skills`. `test` also takes `enabled` and `paths`; `review` takes `enabled`, `fix` and `rules_dir` (team review rules, `.minion/review/*.md`). An agent with no model anywhere uses the worker's `MINION_MODEL`.

**Model safeguards.** The repository chooses `base_url`, so the worker sends requests only to the official Anthropic, OpenAI and DeepSeek hosts, plus hosts you list in its `.env`, such as `MINION_MODEL_HOSTS=localhost:11434`. A listed host can be given any `*_API_KEY` the repository names, so list only hosts you trust.

### Cloudflare Workers Builds

Not yet run against a Cloudflare account; see [the plan](docs/CLOUDFLARE_BUILDS_PLAN.md#7-what-was-built-and-what-is-still-unproven).

```yaml
verify:                        # `loops.pr` in version 2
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

In the Worker's build settings, set both build commands to `bash .minion/ci.sh` and the preview command to `true`. Otherwise every branch is deployed, including code nobody has read. `verify.allow_previews: true` accepts that.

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
  review:  {enabled: true, without: [minion:code-review], skills: [team:code-review]}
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

To install a skill, copy its folder into `skills_dir`, name it on an agent, and merge. An agent sees the name and description of its skills, with `team:x` shown as `team-x`, and loads one when it applies. A named skill that is missing or has no `description` blocks the task. Agents cannot edit skills, and cannot run a skill's scripts, having no shell. The task log lists what each agent was offered. See [Factory config design](docs/CONFIG_DESIGN.md).

```bash
minion findings TASK_ID          # what the review found
minion address TASK_ID           # act on PR comments from people with write access
```

If CI is slow, run the checks in Docker on this machine. The image must hold all dependencies, since the container has no network.

```bash
docker build -f docker/verify.Dockerfile -t open-minion-verify .   # for this repository
minion run --local ISSUE_URL
```

Details and limits: [Stage 2 design](docs/STAGE2_DESIGN.md).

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