# Uber Factory Engineering — PortCon 2026
## Consolidated slide-by-slide notes

**Source:** [The Infinite Improbability of Factory Engineering at Uber](https://eng.uber.com/slides/portcon/deck.html)  
**Speakers:** Adam Huda (Senior Engineering Manager, Uber) and Ty Smith (Principal Engineer, Uber)  
**Date shown in deck:** November 2026  
**Deck:** 29 numbered slides, organized into four parts.

> **Reading note:** This is a structured synthesis of the complete slide content, not a verbatim transcript. Metrics and rollout states below are reproduced as presented in the deck; some are explicitly illustrative, early, or still rolling out. The slides do not provide full implementation specifications.

---

## Executive summary

Uber's thesis is that AI-assisted coding is evolving into **factory engineering**: a managed system that takes work from idea/specification through planning, implementation, verification, review, approval, merge, deployment and operational learning.

The factory is not just a coding agent. It combines:

1. **Team-owned context and configuration** — instructions, review rules, skills, validation configuration, team memory and project budgets.
2. **Platform capabilities** — Minion, durable workflows, tenancy, validation policies, AI Review, Auto-Fix, scheduled loops and self-improvement loops.
3. **Shared infrastructure** — model and MCP gateways, agent runtimes, development environments, simulators, browsers, context and knowledge systems, skills distribution, evaluation, cost governance and guardrails.

The central engineering principle is **“think in loops, not phases.”** Run each check in the fastest feedback loop that can answer the question. Move fast checks before the push; keep expensive integration checks in CI; automate repair where safe; preserve human decisions for high-risk changes.

The factory itself also needs feedback loops: capture agent paper cuts, mine recurring review findings into rules, test rule changes against historical incidents, and benchmark models against the team's own codebase.

Uber's own results and operational constraints show both sides of scaling: more AI-generated work and faster repair, but also pressure on merge queues, CI, code review and source control. The next bottleneck is end-to-end cycle time, not merely code generation.

---

# Part I — The factory today

## Slide 1 — Title and framing

**The Infinite Improbability of Factory Engineering at Uber**

- Speakers: Adam Huda and Ty Smith.
- The presentation introduces Minion as Uber's factory agent.
- The framing is broader than an individual coding assistant: the subject is the engineering system around agents.

## Slide 2 — Agenda and the “sales brochure” factory

The idealized factory flow is:

**Idea → Plan → Build → Verify → Review → Land → Operate → Observe → Value**

- Agents are imagined to handle the hand-offs between steps.
- Production learning should feed the next planning cycle.
- The slide previews platform building blocks:
  - Model Gateway
  - MCP Gateway and tools
  - Agent runtimes
  - Devpods
  - Emulator and simulator grid
  - Web browsers
  - Context Graph
  - Knowledge bases
  - Skills Marketplace
  - UberBench
  - Budgets
  - Agent guardrails

The “sales brochure” is the end-to-end aspiration; subsequent slides compare it with what Uber actually has.

## Slide 3 — The factory Uber actually has

The evolution described:

- **A year earlier:** many separate agents, each operating as its own island:
  - Minion
  - Test agent
  - Review agent
  - Maintenance agent
  - On-call agent
- **Today:** Minion is positioned as the factory agent.
- **Tomorrow / in progress:** Spec-Driven Development.
- **Exploring:** Change Orchestration, intended to carry each change through the lifecycle.

Metrics shown:

- Approximately **15% of all PRs** come from Minion.
- Approximately **60% Minion PR land rate**.
- Approximately **4×** more medium-complexity work than a year earlier.

Growth by change type versus a year earlier:

| Change type | Growth |
|---|---:|
| Python and data | ~22× |
| Config and infrastructure | ~15× |
| Backend | ~9× |
| Web | ~8× |
| Mobile | ~3× |

The mix of work is shifting toward features and bug fixes, and away from cleanup and migrations:

| PR category | A year ago | Today |
|---|---:|---:|
| New features | 14% | 36% |
| Bug fixes | 12% | 20% |
| Cleanup | 20% | 6% |
| Migrations | 9% | 2% |

The broad implication: agents are increasing the amount of feature work and reducing some toil, rather than merely accelerating the same distribution of tasks.

## Slide 4 — Measure the factory by outcomes

Uber groups measurements into five outcome dimensions.

### Adoption
- 99% of engineers used AI in October.

### Cost efficiency
- Cost per session fell by 50% on the same model from June to August.

### Activity
- Around 60% of PRs carry a detectable AI fingerprint.
- PRs per engineer increased by 60%.
- Lines of code changed per engineer increased by approximately 2.5×.
- More than one million skill runs per month.

### Autonomy
- Most engineers now hand work to Minion each month; a year earlier it was about one in seven.
- AI Review comments are addressed at roughly a 70% rate.
- Automated maintenance accounts for around 5% of PRs.
- AI Review produces around 10× the review comments.

### Quality and outcomes
- Fewer incidents per thousand PRs.
- Bug reports increased roughly in step with code volume.
- Reverts declined as a share of PRs.
- Feature throughput is higher.
- End-to-end cycle time remains an improvement area.
- Uber wants shipped features connected to business metrics, not just code output.

**Interpretation:** adoption and code volume are leading indicators, not sufficient success criteria. Quality, delivery time and business impact matter too.

## Slide 5 — Infrastructure that broke at agent speed

Increased agent output exposed bottlenecks in systems designed around human-paced development:

- **Merge queue:** waiting time rose from about 10 minutes to 3.5 hours at Monday peak.
- **CI load:** twice as many CI jobs as a year earlier.
- **Review queue:** median PR time to land doubled.
- **Source control:** branches accumulated, and each push had to list them all.

The slide's warning: these problems arise before the factory reaches its next scale level. Increasing code-generation capacity without redesigning downstream systems can make overall delivery slower.

---

# Part II — Tomorrow's autonomous factory

## Slide 6 — Part divider

Introduces Part 2: **Tomorrow's autonomous factory**, with themes of team tenancy, building blocks, who builds the factory, teaching, guardrails and cost.

## Slide 7 — Teams bring the “why and what”; the factory owns the “how”

### Team-owned context and configuration

Teams contribute the intent and domain context:

- Team context
- Team memory
- Meetings and chats
- Factory configuration as code:
  - Instructions file
  - Review rules
  - Team skills
  - Validation configuration
- Project token budget
- Feature specification

The deck frames teams as owning their skills and policies.

### Platform-managed execution

The factory owns the implementation machinery:

- Minion plans, builds and verifies.
- Change Orchestration is being explored to carry each change through the lifecycle.
- The lifecycle includes Plan, Build, Verify, Review, Land, Operate and Observe.

### “Dark plumbing” / enabling capabilities

- Self-Healing CI
- Workflow Orchestration
- Model Selection
- Risk-Gated Landing

The platform building blocks include Model Gateway, MCP Gateway, Devpods, Emulator & Simulator Grid, Web Browsers, Context Graph, Skills Marketplace, UberBench, cost governance and Agent Guardrails.

**Architectural boundary:** teams specify the desired outcome and local constraints; the platform supplies and operates the execution mechanism.

## Slide 8 — Software factory building blocks (key architecture slide)

The slide explicitly divides the factory into three layers.

### A. Factory Config — kept with your code

- **Instructions File (`AGENTS.md`)**
- **Review Rules**
- **Team Skills**
- **Validation Config**

These are team/repository-level configuration artifacts.

### B. Platform Capabilities

- **Minion** — the factory agent.
- **Workflows** — long-running, durable workflows.
- **Tenancy** — teams, projects and features.
- **Validation Policies**
- **AI Review**
- **Auto-Fix**
- **Scheduled Loops**
- **Self-Improvement Loops**

These are the platform's user-facing or orchestrated functions.

### C. Platform Infrastructure

- **Model Gateway**
- **MCP Gateway** — tools
- **Agent Runtimes**
- **Devpods** — cloud development environments
- **Emulator & Simulator Grid**
- **Web Browsers**
- **Context Graph**
- **Knowledge Bases**
- **Skills Marketplace**
- **UberBench**
- **Cost governance**
- **Agent Guardrails**
- **Agent Identity** — in progress
- **Self-Repairing Main** — in progress
- **Risk-Gated Landing** — rolling out

The slide also points to a related AI Engineer talk for additional details.

**Important distinction:** Team Skills are authored/selected as team configuration; the Skills Marketplace is the platform mechanism for discovering and distributing skills. Similarly, repository validation configuration is distinct from centrally managed validation policies.

## Slide 9 — The teams that build the factory

Uber distinguishes two roles.

### Factory engineers
Build the building blocks and platform itself. The slide names participating groups:

- AI developer experience teams
- Code validation teams
- Client platform teams
- Code infrastructure teams
- Service platform teams
- Sibling teams:
  - Engineering security
  - ML platform
  - Edge gateway

### Product engineers
Build on the managed factory using specifications and configuration as code:

- Spec
- Instructions File
- Review Rules
- Team Skills
- Validation Config

Other organizational patterns:

- Uber is exploring PMs and designers as builders too.
- Some teams build bespoke factories and act as “Frontier factory engineers.”
- An **Agentic Engineering Task Force** brings a small group from every organization.
- What works in frontier teams is brought back and scaled for everyone.
- Uber is working toward one unified Factory Platform API and UI.

## Slide 10 — Teaching teams to run a factory

The enablement model is embedded in teams.

### Team AI Champion
- Every team has an AI Champion.
- A product engineer becomes a factory engineer.
- The champion is forward-deployed from the team itself.

### Monthly cadence
- **Champs Circle:** one hour for champions.
- **Enablement session:** one hour, open to everyone.

### Playbook
The playbook is the operating manual for the factory. The slide lists practical workflows, their step counts and indicative durations:

| Playbook task | Purpose | Steps / time shown |
|---|---|---:|
| Fix a bug | From report to shipped fix | 6 / ~1.5 h |
| Review a change | Request to defensible decision | 6 / ~1 h |
| Respond to an on-call page | Mitigate first, then learn | 6 / ~10 min |
| Spec to Android and iOS PRs | One spec produces a PR for each app | 5 / New |
| Understand unfamiliar code | First safe change in handed-over code | 5 / ~2 h |
| Roll back a change | Find change, reverse it, verify recovery | 5 / ~45 min |
| Create or update a skill | Turn repeated work into a tested skill | 6 / ~4 h |
| Migrate or upgrade | Apply one change in many places | 6 / ~4 h |
| Run an experiment | Build variant, ship test, read result | 6 / ~4 h |
| Turn on pre-publish checks | Agents validate before publishing | 3 / ~20 min |
| Make it faster or cheaper | Improve latency, app start or cost | 6 / ~3 h |
| Start from a spec | One spec shared by agents and sessions | 5 / ~4 h |
| Deploy code | Landed change to verified rollout | 5 / ~3 h |
| Hand a ticket to the agent | Delegate from the issue tracker | 3 / ~45 min |
| Schedule cleanup loops | Weekly service cleanup and PR review | 6 / ~1.5 h |
| Attend the monthly session | Learn what changed and what to try | 4 / ~1.5 h |

The bug-fix example has six steps:

1. Reproduce it.
2. Find the cause.
3. Fix it.
4. Prove it.
5. Publish with the ticket.
6. Ship and watch.

Its stated goal is to create a test that fails because of the bug and continues to test that behavior.

The deck also shows a new “spec to Android and iOS PRs” play.

## Slide 11 — Success metrics need guardrails

Uber argues that every improvement metric needs a counter-metric to prevent gaming or harmful trade-offs. The values are explicitly labeled illustrative.

| Phase | Success metric | Example improvement | Guardrail | Example movement |
|---|---|---:|---|---:|
| Plan | Design approval time | 5 days, −15% | Design approval rate | 90%, −2% |
| Build | Agentic PRs per engineer | 12, +30% | Revert rate | 2.4%, +35% |
| Verify | Review-to-close time | 9 hours, −22% | Standard checks skipped | 1.5%, +5% |
| Release | Land-to-deploy time | 7 hours, −18% | Rollback rate | 0.6%, +4% |
| Observe | Time to mitigate | 32 min, −13% | Pages per on-call hour | 0.2, flat |

The slide labels some cases “The win counts” and one “Not a win yet,” reinforcing that an improved headline metric is not enough if its guardrail deteriorates.

Feature throughput and overall cycle time are marked as coming metrics. Teams should see metrics through the lifecycle phases in the playbook.

## Slide 12 — Budgets and cost governance

The slide presents two modes:

1. **Engineer choice:** the engineer picks the model.
2. **Managed factory:** UberBench selects a best-value model.

The Model Gateway enforces budgets in both modes. Moving up to a more expensive model tier requires manager approval.

### Make tokens go further

- Code-mode tool calls run as code.
- Context is kept smaller and compacts itself.
- Longer cache lifetime reuses repeated context.
- Harness defaults are set centrally so engineers do not tune them manually.

### Cultural side effects

- Some engineers may hold back good work rather than request more budget.
- Engineers need to get into the habit of stating the value of their work.

### Exploring

- Separate budget for top models.
- Circuit breaker for runaway sessions.
- Engineer approval accompanied by a written reason.

The goal is not simply to minimize token spend; it is to make experimentation possible while retaining accountability and cost control.

## Slide 13 — Part divider

Introduces Part 3: **Inside the factory loops** — inner, PR, review, approval and merge loops.

---

# Part III — Inside the factory loops

## Slide 14 — Loop engineering, from fast to slow

The deck identifies five of many feedback loops:

1. **Inner loop:** within the agent session.
2. **PR loop:** CI and self-healing CI.
3. **Review loop:** AI Review.
4. **Approval loop:** human or automated decision.
5. **Merge loop:** keeping main healthy at peak load.

Post-merge activities include:

- Deploy
- End-to-end tests
- Beta and dogfood
- Launch readiness
- Experiments
- Ramp-up

The slide distinguishes what is in use today, in progress and not yet available.

**Core principle:** “Think in loops, not phases. Every check runs in the fastest loop that can answer it.”

A fast loop gives an answer quickly; slower loops are reserved for checks that need more context, integration or human judgment. The slide also emphasizes that a machine can check while a person decides.

## Slide 15 — Inner loop and PR loop

### Inner loop: before the push

Minion writes code, validation checks it, and Auto-Fix repairs failures before the push.

Checks listed by ecosystem:

- Go: lint, tests, coverage, build files.
- Web: lint, typecheck, tests, coverage.
- Java: lint, coverage.
- Android: lint, coverage.
- iOS: lint, tests.
- Python: coverage.
- Teams can provide their own commands.

Additional verification techniques:
- Mutation testing — in progress.
- TLA+ state machines — exploring.
- Lean proofs — exploring.

The example command is `aifx validate --fix`, with a bounded retry illustration: a lint issue is fixed, then lint, tests and rules pass.

### PR loop: after the push

The goal is to confirm once in CI rather than repeat checks already completed locally.

- Example shown: three CI runs before, one after.
- Early data from one monorepo:
  - Around 20% fewer CI runs per PR.
  - CI failure rate moved from 35% to 25%.
- Heavy checks remain in CI:
  - Full builds
  - Library builds
  - Full test suites

**Design rule:** pull forward checks that are fast and likely to fail; leave heavy integration checks in the PR loop.

## Slide 16 — Self-healing CI

The workflow shown:

1. An author pushes a PR.
2. Auto-Fix rules classify the failure and select a runbook.
3. Infrastructure failures are excluded from agent repair.
4. Minion writes a fix in one session per PR.
5. A second agent checks the fix.
6. A person remains in the loop where required.

Operational rules:

- A new author push cancels the existing fix attempt.
- A fix counts only when CI is green.
- Runbooks are organized by failure type.
- Critical-system changes still require human approval.

The test-coverage runbook example:

- First rule out whether tests could not run because of a build error; if so, do not attempt to add tests.
- Add targeted tests for the actual reported coverage gaps.
- Do not reshape the code being covered merely to make it testable.
- Re-run the check to confirm the uncovered lines are now covered.

Other runbook categories include flaky tests, lint, merge conflicts and compile errors.

Two implementation patterns are contrasted:

- **Babysitting skills:** every agent independently polls CI and babysits its PR, stack or merge queue.
- **Managed platform setting:** enable self-healing CI once, and the platform heals every PR.

Lessons:
- Push the fix instead of waiting for a person.
- Never let the fixer delete tests or overwrite commits.

Rollout metrics shown:
- About 4,000 Auto-Fix PRs per month.
- 39% reduction in time to green for PRs.
- The slide notes Auto-Fix is still rolling out.

## Slide 17 — What AI Review looks like on a PR

The example review displays:

- Findings ranked by severity: high, medium or low.
- Each finding includes source and severity.
- Findings target changed lines.
- The PR experience links to the review run and its details.

Example findings:

- A failed promotion lookup could overwrite a stored promotion with an empty value; preserve the stored value. Source: general review. Severity: high.
- Monetary values represented as floating point can drift by a cent; use a Money type. Source: team skill. Severity: medium.
- A further comment is shown in the example.

The review detail page includes outcome, comment count, runtime, finding source and severity. The example reports three comments and a runtime of 2m 40s.

The team's repository skill includes rules such as:
- Money is never a float; use Money.
- Every price change logs its reason.

Lessons:
- Users scrutinize confidence scores. A highly confident but incorrect comment damages trust.
- Power users benefit from direct access to traces and comments so they can tune the system methodically.

## Slide 18 — Code-review harness engineering

Uber's AI Review harness:

- Built on **Pydantic AI**.
- Supports any model through configuration.
- Executes one review run in three stages, saving each stage first:
  1. General review — always on.
  2. Global skills — languages, domains and frameworks.
  3. Team skills — files from more than 100 teams.

Custom tools abstract where code lives:

- Read
- Grep
- Code search
- Load a skill
- Submit findings

The harness intentionally has:
- No shell
- No writes
- No repository checkout
- A fixed eight-minute budget
- An exploration phase, a wrap-up instruction and a submit-only phase

Finding filters:
- One format
- Changed lines only
- No duplicates
- Ranked by severity

Additional behavior:
- Auto-Fix runs on Minion PRs; findings are fixed in the session and then reviewed again.
- The code server provides changed PR files and fetches other files on demand.

Lessons:
- A custom harness can be more efficient than a general coding environment: no repository checkout is needed, and custom tools abstract code location.
- AI Linters can be cheaper because they operate on limited scope and can use cheaper models, but they require more post-processing to reduce noise.

## Slide 19 — Risk-Gated Landing: a green lane for low-risk changes

A low-risk PR can enter the automated approval lane if all conditions pass:

- AI Review has no high-risk findings.
- CI build, lint and tests pass.
- Security scan is clean.
- Risk score and blast radius are low.
- The team policy has enrolled the relevant paths.
- Conditions are checked again immediately before approval.

Approval is stamped by a bot and is valid only for the specific commit shown.

High-risk changes, open findings or changes outside the low-risk path remain human-only.

Early rollout metrics:
- Around 100 projects enrolled.
- Around 40% of changes in those projects land through the green lane.

Lessons:
- Teams wanted the highest-risk items flagged while allowing the rest to proceed, so the policy is configurable.
- Engineers and their agents expect a verdict in minutes.

## Slide 20 — Self-Repairing Main

The main-branch system is marked in progress.

The design:

- PR traffic is shaped during peak periods; very large PRs wait until after the rush.
- Quick checks run early.
- Full checks run on main in batches.
- Auto-Fix is reused from self-healing CI.
- The system distinguishes `main` from `verified main`.
- Deployment occurs only from verified main.

Lessons:
- Queues designed for human-paced work jam at agent pace.
- Shape traffic at peak before rebuilding the queue.
- Build the fixer once and reuse it in every loop.

## Slide 21 — One factory run, end to end

This is a transition/example slide in the deck. It signals an end-to-end factory run rather than introducing a new detailed component specification in the extracted slide text.

## Slide 22 — Part divider

Introduces Part 4: **A factory that improves itself**, focused on paper cuts, review rules and benchmarks.

---

# Part IV — A factory that improves itself

## Slide 23 — Three loops for the factory itself

The three improvement loops are:

- Paper cuts
- Review rules
- UberBench

The framing is that the factory is itself a product and should systematically capture defects in its own tools, improve its quality policies and select better models.

## Slide 24 — The factory files its own paper cuts

A five-stage process is illustrated.

1. **Capture — automatic:** around 200 reports per week.
   - During a Minion session, a skill can notice a tool limitation and log a paper cut without the user explicitly asking.
2. **Store — automatic:** reports go into an inbox.
3. **Triage — skill-assisted:** a skill groups and routes reports; some cases need a human.
4. **Fix:** Minion takes a ticket and modifies the relevant code.
5. **Verify:** replay the case to demonstrate that the issue is fixed.

Example defect:
- A query returned a short result without warning that output had been truncated.
- Expected behavior: return every row or clearly warn about truncation.
- Evidence: rows were missing.
- Fix: return both the rows and a `cut_off` indicator.
- Replay result: 0/3 passing before the fix, 3/3 after.

Lesson:
- Agents can overfit a fix to one example; reviewers should look for the general rule.

## Slide 25 — Review rules that learn from bugs: bootstrap

The bootstrap workflow mines a team's review history and proposes reusable conventions.

Example:
- A `/ureview:bootstrap` command targets a service/handler area.
- It mines review history and extracts three conventions:
  1. Retry must keep data — linter rule.
  2. No false success — checklist item.
  3. Log before a fallback — do-not-flag guidance.
- The user can keep all, choose some or stop.
- The tool writes configuration, a rules file and a checklist skill, then opens a draft PR.

The review analytics example shows:
- 420 PRs reviewed.
- 64 PRs commented on.
- 7 linters and skills.
- 150 comments.
- $176 review spend.

An example table reports:
- `team-checklist`: 88 comments, feedback 31 / 0.
- `retry-no-erase`: 54 comments, feedback 12 / 1.

The slide also includes an addressal-rate-per-week view.

## Slide 26 — Review rules that update themselves

A beta scheduled loop proposes small rule improvements.

Workflow:
1. Use a bug database containing incidents, bug fixes and past review comments.
2. A **Generator** proposes one small edit to a rule.
3. An **Adversary** attacks the proposed rule blindly.
4. Replay the real incident to see whether the rule catches it.
5. Trim the rule to plain language.
6. Open a draft PR for a person to merge.

Constraints:
- Up to three rounds.
- Repeats on a schedule.
- Example schedule: weekly.
- Example cost cap: $5 per run.
- A person merges the proposed rule change.

The two agents have distinct responsibilities:
- Generator writes one small edit; each attempt builds on the previous rule and critique.
- Adversary receives the edited rule and information about what failed, but not the fix.

The slide reports that updated rules caught twice as many past incidents on replay.

Example proposed rule:
> When a change adds a list-processing step, check it keeps the order its consumer needs.

## Slide 27 — UberBench: your code is the best benchmark

Uber argues that public coding benchmarks are not sufficient for choosing a model for a particular repository.

### How to build a repository-specific benchmark

1. **Mine merged work:** start from 1,000+ reviewed and merged PRs.
2. **Rewrite each PR as a goal:** PR descriptions may reveal the solution, so formulate the task as the goal instead.
3. **Hide the tests and test the task:** the PR's tests should fail before the fix and pass after it.
4. **Pin the environment and block history:** prevent the model from finding the answer in Git history.
5. **Gate first, then grade:** if a gate fails, the score is zero before any judge is applied.

### What Uber learned

- Public benchmarks mostly agree on model ordering with FrontierCode.
- One nuance: top models are nearly tied in Uber's results, while the public benchmark separates them more.
- Open question: the benchmark cannot identify a fix better than the one that originally shipped.

Other observations:
- Model ranking changes by repository.
- The same model scores about one-third lower on Uber's Java or Python code than on Go.
- iOS and Android benchmarks are in progress.

UberBench is used as an input to model selection in the managed factory.

## Slide 28 — The factory is a product with loops too

The slide summarizes the factory's own feedback loops and rollout status:

- Paper cuts from agents.
- Review rules in beta.
- Costly runs generate fix suggestions.
- UberBench picks the model.
- Run traces are in progress.
- Regressions in skills and rules are part of the feedback picture.

The key distinction is between:
- Loops that deliver software through the factory.
- Loops that improve the factory itself.

Both are required for a sustainable autonomous engineering system.

## Slide 29 — Closing message

The closing argument:

- Factory engineering is a new craft and a natural direction for software engineering.
- The amount of software left to build is effectively near-infinite.
- People and agents will work together.
- End-to-end cycle time is not yet solved.
- With much higher throughput, cycle time becomes a primary focus for Uber and other teams operating at this scale.

---

# Cross-slide synthesis

## 1. Architecture: separate configuration, capabilities and infrastructure

| Layer | Ownership / role | Examples |
|---|---|---|
| Factory Config | Team-owned, versioned with code | `AGENTS.md`, review rules, team skills, validation config |
| Platform Capabilities | Managed product functions | Minion, durable workflows, tenancy, validation policies, AI Review, Auto-Fix, scheduled and self-improvement loops |
| Platform Infrastructure | Shared technical foundation | Model/MCP gateways, runtimes, Devpods, simulator grid, browsers, context graph, knowledge bases, skills marketplace, UberBench, budgets and guardrails |

Do not conflate:
- A team's skill files with the marketplace that distributes skills.
- Repository validation commands with centrally enforced validation policies.
- A factory agent with the platform that manages its execution, tools, identity, cost and lifecycle.

## 2. The engineering lifecycle is a set of nested feedback loops

| Loop | Timing / location | Main purpose | Typical automation |
|---|---|---|---|
| Inner | During agent session, before push | Catch cheap, local failures | Lint, typecheck, unit tests, coverage, build checks, Auto-Fix |
| PR | After push | Confirm integrated change | CI, full builds, full suites, self-healing CI |
| Review | PR review | Find correctness and maintainability issues | AI Review, global and team skills |
| Approval | Before merge | Decide whether change is safe | Risk-gated approval, human path for high risk |
| Merge | Main branch | Keep main verified under load | Traffic shaping, batched checks, repair |
| Post-merge | After merge | Validate deployment and product behavior | Deploy, E2E, beta/dogfood, experiments, ramp-up |

Principle: execute each check in the earliest/fastest loop that can reliably answer it.

## 3. Autonomy should be risk-gated, not all-or-nothing

- Automate deterministic, low-risk checks and repairs.
- Exclude infrastructure failures from code-fixing agents when the agent cannot reasonably fix the underlying cause.
- Require a second check of an automated fix.
- Do not allow repair agents to delete tests or overwrite commits.
- Keep human approval for critical systems and high-risk changes.
- Bind automated approval to the exact commit and re-check immediately before approval.

## 4. Factory improvement needs its own product loops

| Loop | Signal | Mechanism | Output |
|---|---|---|---|
| Paper cuts | Tool/agent friction during real work | Automatic capture, triage, ticket, fix and replay | Better tools and workflows |
| Review rules | Repeated bugs and review findings | Mine history, bootstrap rules, adversarially test edits, replay incidents | Better skills, linters and review policies |
| UberBench | Repository-specific task performance | Build tasks from merged PRs, hide tests/history, gate and score | Repository-aware model choice |

## 5. Metrics should balance throughput, quality and cost

Measure more than lines of code or PR count.

- Adoption and usage.
- PR throughput per engineer.
- End-to-end cycle time.
- Review-to-close and land-to-deploy time.
- CI reliability and time to green.
- Revert and rollback rates.
- Incidents and on-call burden.
- Feature outcomes tied to business metrics.
- Cost per session and model efficiency.
- Automated repair and review effectiveness.

Every success metric needs a guardrail. Faster review is not a win if standard checks are skipped; more agentic PRs are not a win if revert rates rise.

---

# Implications for a Factory Agent implementation

These are architectural deductions from the presentation, not claims that Uber uses the exact implementation suggested here.

1. **Keep team configuration Git-native.** Treat repository instructions, review rules, skills and validation commands as versioned inputs to factory execution.
2. **Make workflow orchestration durable.** A factory run spans tools, CI, review, approval and merge; it must survive retries, cancellation and long waits.
3. **Separate agent logic from platform services.** The agent should orchestrate; gateways, sandboxing, evaluation, identity, policy and cost controls should be reusable services.
4. **Implement fast validation before expensive CI.** Shift cheap, predictive checks into the inner loop and retain full integration checks after push.
5. **Build one repair mechanism and reuse it.** The same constrained repair workflow can support CI, merge-queue and maintenance loops.
6. **Treat review as a constrained harness.** Limit tool permissions, scope code access, bound runtime, normalize findings and expose traces.
7. **Use risk-based autonomy.** Define explicit eligibility, commit binding, re-checks and human-only paths.
8. **Create a paper-cut pipeline early.** Capture failures and friction as structured, replayable cases.
9. **Evaluate models on the target repository.** Historical merged PRs can seed a benchmark, but prevent leakage through tests and Git history.
10. **Track factory health as a product.** Include cycle time, quality, cost, reliability and user trust.

---

## Terminology

| Term | Meaning in this deck |
|---|---|
| Factory | The managed end-to-end system for agent-assisted software delivery |
| Minion | Uber's factory agent |
| Factory Config | Team/repository-owned instructions, review rules, skills and validation config |
| Platform Capabilities | Managed factory functions such as workflows, review and Auto-Fix |
| Platform Infrastructure | Shared gateways, runtimes, environments, knowledge, evaluation and controls |
| Devpod | Cloud development environment for agent work |
| Context Graph | Structured context connecting engineering entities and relationships |
| AI Review | Automated review harness producing findings on changed code |
| Auto-Fix | Platform-managed automated repair of eligible failures |
| Self-Healing CI | CI failure classification and automated repair workflow |
| Risk-Gated Landing | Automated approval lane for eligible low-risk changes |
| Self-Repairing Main | Main-branch verification and repair system |
| Paper cut | A small but recurring friction or defect in factory tools/workflows |
| UberBench | Repository-specific benchmark for evaluating coding models |
| Team Skill | Reusable team-specific agent guidance/workflow |
| Skills Marketplace | Platform distribution/discovery mechanism for skills |

---

## Source and limitations

Primary source: [Uber PortCon 2026 slide deck](https://eng.uber.com/slides/portcon/deck.html).

The notes preserve the deck's stated metrics, examples and rollout labels. They do not independently verify the metrics or infer details that are not shown in the slides. Some slide elements are demos or illustrative examples; some features are marked “in progress,” “exploring,” “rolling out” or “beta.”
