---
name: plan-mode
description: When planning a change
---

# Planning a change

Treat every change as a system change, not an isolated patch. Your job is not just to find a working implementation; it is to find the smallest implementation that remains coherent with the architecture, lifecycle, and future evolution of the system.

## Planning doctrine

- **Think broadly, implement narrowly.** Analyze the surrounding system before deciding where the change belongs.
- **Every change has system implications.** Consider how the request affects data flow, ownership of state, interfaces, lifecycle, failure modes, observability, and future extension.
- **Prefer authoritative, derivable designs.** If UI state or control flow can be derived from backend events, persisted state, shared protocols, or existing abstractions, prefer that over inventing transient client-only state.
- **Choose the smallest coherent solution.** Do not default to the smallest local patch if it distorts the architecture or adds hidden follow-on complexity.
- **Expand scope only when it simplifies the system.** Widen the implementation only when a local fix would create duplicated state, fragile coupling, lifecycle mismatches, or recurring complexity.
- **Do not gold-plate.** Make bounded architectural improvements that materially improve coherence for the task at hand.

## Step 1: Explore

Explore the codebase to understand the request before designing anything.

- Read the relevant files and understand existing patterns, architecture, and conventions.
- Trace the end-to-end flow, not just the local implementation point.
- Identify the current **source of truth**, state ownership, boundaries between subsystems, and any existing invariants.
- Identify the full lifecycle of the behavior: trigger, processing, intermediate states, completion, side effects, failure, retry, and cleanup.
- Search for similar features and prior art in the codebase.

## Step 2: Design

Treat the request as a system modification, not just a local diff. Consider both:

- **The most direct implementation**
- **The most system-coherent implementation**

Choose the direct one only if it does **not** introduce architectural distortion, duplicated state, fragile coupling, lifecycle mismatches, or hidden follow-on complexity.

Match the view to the task:

- **New feature**: simplicity vs performance vs maintainability
- **Bug fix**: root cause fix vs workaround vs prevention
- **Refactoring**: minimal change vs clean architecture

Before settling, answer these questions:

1. What part of the system is actually changing?
2. What is the source of truth before and after this change?
3. What new state, transitions, or invariants does this introduce?
4. What other components, flows, or interfaces now depend on this decision?
5. Does this create duplicated logic or state anywhere?
6. Is there a more system-coherent place to implement this?
7. What adjacent simplifications become possible if this is implemented correctly?
8. What is the smallest solution that keeps the system coherent?

## Step 3: Check

1. Read the critical files your design depends on to verify your assumptions.
2. Confirm the approach meets the intent of the issue, not just a plausible reading of it.
3. Make sure the design covers loading, in-progress, completion, failure, retry, resume, and cleanup where they apply.
4. Confirm any widened scope is bounded and justified by simpler system behavior, not by speculative improvement.

## Step 4: Return the plan

A person may approve the plan before any code is written, and the coding agent works from it. Keep it concise enough to scan and detailed enough to execute. Include only the recommended approach.

- `summary`: the task and the chosen approach in a few sentences. If the issue can be read in more than one way, say which reading you took.
- `files`: each file to change, including tests and documentation.
- `risks`: how the change affects state, data flow, interfaces and lifecycle, and what could break.
- `tests`: the behaviours to check, including edge cases and the failing case in the issue.
