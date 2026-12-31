# Factory config design

Status: built. `loops.pr.provider: cloudflare-builds` has not been run against a Cloudflare account. Not yet tried with a real model or a real team repository on GitHub.

## 1. One config file

`.minion/factory.yaml` is the only config, and it belongs to the project. The worker reads it from the base commit, so a change takes effect after it is merged. Unknown keys are rejected. A team folder holds content only: it cannot set models, agents, checks or limits.

```text
.minion/
  factory.yaml          # the only config
  skills/               # project skills
  review/               # project review rules
  team/                 # default team folder
    skills/
    review/             # team review rules
```

## 2. Example

```yaml
version: 2
defaults: true                    # each agent gets Minion's skills for its role
team: .minion/team                # or {repo: jacktang/team-factory, ref: v1.2.0, path: .}
skills_dir: .minion/skills        # project skills
instructions: AGENTS.md

models:                           # keys stay in the worker's .env
  flash:
    api: openai
    model: deepseek-flash
    base_url: https://api.deepseek.com
    key_env: DEEPSEEK_API_KEY
  opus:
    api: anthropic
    model: claude-opus-5-6
    key_env: ANTHROPIC_API_KEY

agents:
  default:     {model: flash}
  plan:        {}
  investigate: {}
  code:        {skills: [add-a-sensor, team:code-style]}
  test:        {enabled: false}
  review:      {model: opus, skills: [team:code-review], without: [minion:code-review]}

loops:
  inner:
    image: my-verify-image
    steps: {format: ruff format --check ., unit: pytest -q}
  pr:
    provider: github-actions
    workflow: minion-verify.yml
    steps: [format, lint, unit]
  review:
    fix: [high, medium]

budget: {task_usd: 5, issue_usd: 10}
limits: {max_minutes: 90}
```

## 3. Keys

Only `version`, `loops.inner` and `loops.pr` are required.

| Key | Default | Meaning |
|---|---|---|
| `version` | | `2` |
| `defaults` | `true` | Give each agent Minion's skills for its role |
| `team` | `.minion/team` | Team folder, or a GitHub repo |
| `skills_dir` | `.minion/skills` | Project skills, under `.minion/` |
| `instructions` | `AGENTS.md` | Repository guidance every agent reads |
| `models.NAME.api` | | `openai` (also DeepSeek and compatible servers) or `anthropic` |
| `models.NAME.model` | | Model ID |
| `models.NAME.base_url` | official endpoint of `api` | Server |
| `models.NAME.key_env` | none | Variable in the worker's `.env`, ending in `_API_KEY` |
| `models.NAME.price` | known price | `{input, output}` in USD per million tokens |
| `agents.ROLE.model` | `agents.default.model`, else the worker's `MINION_MODEL` | A name in `models` |
| `agents.ROLE.skills` | `[]` | Added to `agents.default.skills` |
| `agents.ROLE.without` | `[]` | Skills to drop |
| `agents.test.enabled`, `.paths` | `false`, common test paths | The test agent and the only files it may change |
| `loops.inner.image`, `.steps` | | The Docker image and the checks run before the first push, also by `minion run --local` |
| `loops.pr.provider` | `github-actions` | `github-actions` or `cloudflare-builds` |
| `loops.pr.workflow` | `minion-verify.yml` | GitHub Actions workflow |
| `loops.pr.steps` | | Names of the CI steps that must pass |
| `loops.inner.auto_fix_rounds`, `loops.pr.auto_fix_rounds` | `2` | 0 to 5 |
| `loops.review.fix` | `[high, medium]` | Which findings get fixed |
| `loops.review.rules_dir` | `.minion/review` | Project review rules |
| `loops.inner.max_minutes` | `15` | Then the change is pushed anyway |
| `loops.pr.max_minutes` | `45` | Then the task is blocked |
| `loops.review.max_minutes` | `15` | Then the findings are left for a person |
| `budget.task_usd`, `.issue_usd` | `5`, `10` | Model cost of one run, and of every run for an issue. A monthly budget is not built |
| `limits.max_minutes` | `90` | The whole task, apart from waiting for plan approval |

Roles are `plan`, `investigate`, `code`, `test` and `review`; `default` takes `model` and `skills`. See [Loops](LOOPS_DESIGN.md).

## 4. Skills

### 4.1 Three sources

| Name in config | Source | Folder |
|---|---|---|
| `add-a-sensor` | Project | `skills_dir/add-a-sensor/SKILL.md` |
| `team:code-style` | Team | `code-style/SKILL.md` under the team's `skills/` |
| `minion:code-review` | Minion | Shipped with the worker |

Skills use the [Agent Skills](https://agentskills.io/specification) layout. Nothing overrides anything: `minion:code-review` and `team:code-review` can both be active.

### 4.2 What an agent gets

Its role's Minion skills (when `defaults` is `true`), plus `agents.default.skills`, plus its own `skills`, minus its `without`. With `defaults: false`, a single Minion skill can still be named.

| Agent | Minion skill | Covers |
|---|---|---|
| plan | `minion:plan-mode` | Files, risks and tests a plan must name |
| investigate | `minion:investigate` | Evidence for each finding |
| code | `minion:small-change` | The smallest change that fixes the issue, with a test |
| test | `minion:write-tests` | Behaviour and edge cases, not implementation |
| review | `minion:code-review` | Bugs, security, the issue and code smells |

### 4.3 Names the model sees

A skill name may only hold lowercase letters, digits and hyphens, so the model sees `team-code-style` and `minion-code-review`. Project skills therefore may not start with `team-` or `minion-`.

## 5. Team source

```yaml
team: .minion/team                                             # a folder under .minion/
team: {repo: jacktang/team-factory, ref: v1.2.0, path: .}      # or a GitHub repo
```

- Both have the same layout: `skills/` and `review/`.
- A repo replaces the local folder; there is one team source.
- `ref` is required: a tag or a full commit SHA. The worker resolves it once, when the task starts, and keeps that commit for the whole task, auto-fixes included.
- The review agent gets the team's review rules and then the project's.
- A missing default folder means no team content. A missing `team:` skill, or a configured folder or repo that cannot be read, blocks the task before any work.

## 6. Safety

- **Team repos need the worker's permission.** The worker's GitHub token may read other private repositories, whose contents would reach prompts. The worker fetches only repos listed in `MINION_TEAM_REPOS`.
- **Agents cannot edit skills or rules.** Before a task's first agent run, the worker copies the skills into `.minion/.skills/` in the checkout, which agents cannot write. The folder is never committed, and a repository may not have one of its own.
- **Files from a team repo** are copied without following symlinks, within size limits.
- **Models:** the project chooses `base_url`, so the worker sends requests only to the official Anthropic, OpenAI and DeepSeek hosts and those in `MINION_MODEL_HOSTS`.
- **No scripts:** agents have no shell, so a skill's scripts are never run.
- **Record:** the task log lists every skill each agent was offered, its source, and the Minion version or team commit. Defaults are not written in the config, so this is where to see them.

## 7. Compatibility

- `defaults` is `true` when left out, so after the upgrade existing projects get Minion's skills. Set `defaults: false` to keep today's behaviour.
- Upgrading the worker can change Minion's skills.
- Finish or cancel open tasks before upgrading a worker.
