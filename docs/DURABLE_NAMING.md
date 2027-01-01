# Durable naming convention

**Status:** draft for review. Nothing here is built yet.

Temporal's web UI is where you look when a run misbehaves. This sets the names it shows.

## Why the UI is hard to read today

| What you see | Cause |
|---|---|
| Inputs, results and summaries as `binary/zlib` | `ZlibCodec` compresses every payload, and the UI cannot decode it |
| `record_state`, `prepare`, `observe_pr` with no context | Activities have no summary, and the type is the bare function name |
| `minion/...`, `minion-approval/...`, `minion-main/...` | Three ID prefixes, so one search cannot list a repository's workflows |
| `TaskWorkflow`, `MainWorkflow` | The type does not say which loop it drives |

**The codec comes first.** Names added without fixing it would be unreadable. Compress only payloads over **4 KB**. Smaller ones, which include summaries and most inputs and results, stay plain JSON. Tested on a local dev server: the summaries are then stored as `json/plain`. Old histories still decode.

Plain payloads can be read by anyone with access to the Temporal server. That is you on a local dev server. Revisit this, with a codec server, before sharing one.

## Two kinds of name

| Kind | Examples | Rule |
|---|---|---|
| **Identity** | workflow ID, workflow type, activity type | Stable and machine-readable. A change can break running workflows |
| **Display** | summaries | For people. Free to change, as replay does not compare them |

## Workflow IDs

`minion/<owner>/<repo>/<kind>/<number>`, in lower case.

| Workflow | Today | Proposed |
|---|---|---|
| Issue run, and `address` | `minion/o/r/5` | `minion/o/r/issue/5` |
| Approval | `minion-approval/o/r/15` | `minion/o/r/pr/15` |
| Merge | `minion-main/o/r` | `minion/o/r/main` |

- An issue run and `address` keep sharing one ID, which stops two of them working on one branch.
- The UI can then list a repository: `WorkflowId STARTS_WITH "minion/o/r/"`.
- The ID names the thing worked on. The run's `task ID` goes in the summary.

## Workflow types

`<What it drives>Workflow`.

| Today | Proposed |
|---|---|
| `TaskWorkflow` | `IssueWorkflow` |
| `AddressWorkflow` | unchanged |
| `ApprovalWorkflow` | unchanged |
| `MainWorkflow` | `MergeWorkflow`, as the loop is called |

## Activity types

`<module>.<function>`, where the module is the file in `durable/activities/`.

Examples: `repo.prepare`, `checks.run_inner_checks`, `pull_request.publish`, `approval.observe_pr`, `merge.look_at_main`, `records.record_state`.

The rule is mechanical, so a test can enforce it.

**Agent activities keep their names**, such as `agent__minion_coder__model_request`. Pydantic AI derives them from the agent's name, and gives them summaries such as `request model: <model>`. Renaming an agent renames its activities.

## Summaries

`<loop or phase> · <what> · <detail>`, on one line, at most about 80 characters.

| Where | Example |
|---|---|
| Issue run | `o/r #5 · change · open-minion-demo-5-e3ec50` |
| Approval | `o/r PR #15 · approval` |
| Merge | `o/r main · merge` |
| Activity | `inner · checks · attempt 1 · bee4f71` |
| Activity | `pr · poll CI · attempt 2` |
| Activity | `review · read diff · bee4f71` |
| Activity | `publish · open draft PR` |
| Timer | `pr · waiting for CI` |
| Timer | `approval · next look at PR #15` |
| Wait | `plan approval · waiting for you` |

Rules:

- The loop or phase words are the ones `minion status` prints.
- No text from an issue, a comment, a diff or a model. It is untrusted, and the UI renders summaries as Markdown.
- No keys or tokens.

## Names that stay

| Thing | Form |
|---|---|
| Task ID | `<repo>-<issue>-<6 hex>` |
| Work branch | `minion/<task ID>` |
| Bisect branch | `minion/bisect/<sha>` |
| Revert branch | `minion/revert-<pr>-<sha7>` |
| Loops | `inner`, `pr`, `review`, `approval`, `merge` |
| States | `UPPER_SNAKE_CASE` |

## Rollout

| Step | Change | Running workflows |
|---|---|---|
| 1 | Codec threshold and summaries | Should be unaffected |
| 2 | Workflow IDs, workflow types and activity types | **Break** |

Step 2 has no compatibility code, as the project is pre-beta. Before upgrading:

1. Let issue runs finish, or `minion cancel` them.
2. `minion watch <owner/repo> --stop` for each watched repository, while still on the old version.
3. Terminate any approval workflow still open, in the Temporal UI.

After step 2, `minion status` still reads old tasks from the database.

## Not proposed

Custom search attributes. They would allow filtering by loop or state, but they must be registered on the Temporal server. `minion list` and `status` cover this for now.
