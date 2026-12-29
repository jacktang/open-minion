---
name: change-a-temporal-activity
description: When adding or changing a Temporal activity or workflow step
---
# Changing a Temporal activity or workflow step

1. Give activity parameters no default values, and pass every argument at every call. With a
   missing argument Temporal hands the activity plain dictionaries and retries without end.
2. Add a new activity to the matching module in `minion/durable/activities/` and to `ALL` in its `__init__.py`.
3. Assume the activity can run twice. Do not work out what changed from `HEAD`; pass the commit
   to compare with.
4. In workflow code, use no clock, network or file access. Use `workflow.now()`.
5. A new or reordered step breaks tasks that are already running. Say so in the PR.
6. Add a test in `tests/` that runs the whole workflow with the scripted model.
