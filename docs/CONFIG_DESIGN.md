# Factory config design

Status: proposed. `defaults`, `team`, `without`, skill prefixes and Minion's own skills are **not built**. The rest works today.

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
version: 1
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
  review:      {enabled: true, model: opus, skills: [team:code-review], without: [minion:code-review]}

verify:
  provider: github-actions
  workflow: minion-verify.yml
  required_steps: [format, lint, unit]

limits: {max_cost_usd: 5, max_minutes: 45, max_repairs: 2}
```

## 3. Keys

Only `version` and `verify` are required.

| Key | Default | Meaning |
|---|---|---|
| `version` | | `1` |
| `defaults` | `true` | Give each agent Minion's skills for its role (new) |
| `team` | `.minion/team` | Team folder, or a GitHub repo (new) |
| `skills_dir` | `.minion/skills` | Project skills, under `.minion/` |
| `instructions` | `AGENTS.md` | Repository guidance every agent reads |
| `models.NAME.api` | | `openai` (also DeepSeek and compatible servers) or `anthropic` |
| `models.NAME.model` | | Model ID |
| `models.NAME.base_url` | official endpoint of `api` | Server |
| `models.NAME.key_env` | none | Variable in the worker's `.env`, ending in `_API_KEY` |
| `models.NAME.price` | known price | `{input, output}` in USD per million tokens |
| `agents.ROLE.model` | `agents.default.model`, else the worker's `MINION_MODEL` | A name in `models` |
| `agents.ROLE.skills` | `[]` | Added to `agents.default.skills` (`default.skills` is new) |
| `agents.ROLE.without` | `[]` | Skills to drop (new) |
| `agents.test.enabled`, `.paths` | `false`, common test paths | The test agent and the only files it may change |
| `agents.review.enabled`, `.fix` | `false`, `[high, medium]` | The review agent and which findings get fixed |
| `agents.review.rules_dir` | `.minion/review` | Project review rules |
| `verify.provider` | `github-actions` | `github-actions`; `cloudflare-builds` is designed, not built |
| `verify.workflow` | `minion-verify.yml` | GitHub Actions workflow |
| `verify.required_steps` | | Steps that must pass |
| `verify.local` | none | `{image, steps}` for `minion run --local` |
| `limits.max_cost_usd`, `.max_minutes`, `.max_repairs` | `5`, `45`, `2` | Per task; repairs 0 to 5 |

Roles are `plan`, `investigate`, `code`, `test` and `review`; `default` takes `model` and `skills`.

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

| Agent | Minion skill (to be written) | Covers |
|---|---|---|
| plan | `minion:plan-a-change` | Files, risks and tests a plan must name |
| investigate | `minion:investigate` | Evidence for each finding |
| code | `minion:small-change` | The smallest change that fixes the issue, with a test |
| test | `minion:write-tests` | Behaviour and edge cases, not implementation |
| review | `minion:code-review` | What makes a finding high, medium or low |

### 4.3 Names the model sees

A skill name may only hold lowercase letters, digits and hyphens, so the model sees `team-code-style` and `minion-code-review`. Project skills therefore may not start with `team-` or `minion-`.

## 5. Team source

```yaml
team: .minion/team                                             # a folder under .minion/
team: {repo: jacktang/team-factory, ref: v1.2.0, path: .}      # or a GitHub repo
```

- Both have the same layout: `skills/` and `review/`.
- A repo replaces the local folder; there is one team source.
- `ref` is required: a tag or a full commit SHA. The worker resolves it once, when the task starts, and keeps that commit for the whole task, repairs included.
- The review agent gets the team's review rules and then the project's.
- A missing default folder means no team content. A missing `team:` skill, or a configured folder or repo that cannot be read, blocks the task before any work.

## 6. Safety

- **Team repos need the worker's permission.** The worker's GitHub token may read other private repositories, whose contents would reach prompts. The worker fetches only repos listed in `MINION_TEAM_REPOS`.
- **Agents cannot edit skills or rules.** Before a task's first agent run, the worker copies team and Minion skills into a folder under `.minion/` in the checkout, which agents cannot write. The folder is never committed.
- **Files from a team repo** are copied without following symlinks, within size limits.
- **Models:** the project chooses `base_url`, so the worker sends requests only to the official Anthropic, OpenAI and DeepSeek hosts and those in `MINION_MODEL_HOSTS`.
- **No scripts:** agents have no shell, so a skill's scripts are never run.
- **Record:** the task log lists every skill each agent was offered, its source, and the Minion version or team commit. Defaults are not written in the config, so this is where to see them.

## 7. Compatibility

- `defaults` is `true` when left out, so after the upgrade existing projects get Minion's skills. Set `defaults: false` to keep today's behaviour.
- Upgrading the worker can change Minion's skills.
- `.minion/config.yaml` is still read when there is no `factory.yaml`.
- Finish or cancel open tasks before upgrading a worker.

## 8. Build order

1. Skill names with prefixes, `agents.default.skills` and `without`.
2. Minion's five skills and `defaults`.
3. The local team folder, with team review rules.
4. GitHub team repos and `MINION_TEAM_REPOS`.
