---
name: code-review
description: When reviewing a diff
---
# Reviewing a change
- Report only problems the diff causes or exposes, on lines it changed.
- high: wrong result, crash, data loss or a security hole. Say which input triggers it.
- medium: an edge case handled wrongly, or changed behaviour that nothing tests.
- low: naming, readability and consistency.
- When unsure that something is a problem, leave it out.
