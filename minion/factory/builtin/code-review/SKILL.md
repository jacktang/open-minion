---
name: code-review
description: When reviewing a diff
---

# Reviewing a diff

The diff is in your prompt. Your job is to report actionable findings on it.

## Gathering context

**Diffs alone are not enough.** Read the entire file(s) being modified to understand the full context. Code that looks wrong in isolation may be correct given surrounding logic, and vice versa.

- Use the diff to identify which files changed
- Read the full file to understand existing patterns, control flow, and error handling
- When changes touch inputs, auth, storage, networking, rendering, or secrets, trace the trust boundary instead of reviewing the code in isolation
- Check for existing style guide or conventions files (CONVENTIONS.md, AGENTS.md, .editorconfig, etc.)
- Search the repository for how it handles similar problems before claiming something does not fit

## What to look for

**Bugs** - Your primary focus.
- Logic errors, off-by-one mistakes, incorrect conditionals
- If-else guards: missing guards, incorrect branching, unreachable code paths
- Edge cases: null/empty/undefined inputs, error conditions, race conditions
- Broken error handling that swallows failures, throws unexpectedly or returns error types that are not caught

**Security / Safety** - Treat this as a first-class review concern, not an afterthought.
- Assume changed code may be reachable by untrusted users or hostile input unless you can verify otherwise
- Look for injection, XSS, auth/authz bypass, CSRF, SSRF, open redirects, path traversal, unsafe file access, secret/token exposure, privilege escalation, insecure defaults, and tenant/data isolation leaks
- Check that validation and authorization happen at the real boundary, not only in the UI or caller
- Verify sensitive operations fail closed, do not log secrets, and do not expand access beyond the intended actor/resource scope
- Prefer realistic exploit paths over generic "security concern" comments

**Structure** - Does the code fit the codebase?
- Does it follow existing patterns and conventions?
- Are there established abstractions it should use but doesn't?
- Excessive nesting that could be flattened with early returns or extraction

**The issue** - Does the change do what was asked?
- A requirement that is missing or only half done
- Behaviour nobody asked for (scope creep)
- Something that looks implemented but is implemented wrongly
- Quote the line of the issue. A finding is kept only on a changed line, so put a missing requirement on the changed line where it belongs.

**Code smells** - Judgement calls, never hard rules. A convention of the repository wins over them.
- A name that does not say what the thing does or holds: rename it
- The same logic in more than one place in the change: extract it
- A method that mostly uses another object's data: move it there
- The same few values passed around together: make them one type
- A string or number standing in for a domain concept: give it a type
- The same switch or if chain repeated: replace it with one shared map or with polymorphism
- One logical change that needs edits in many files, or one file changed for unrelated reasons: regroup
- Abstraction, parameters or hooks for a need the issue does not have: remove them
- Long call chains such as `a.b().c().d()`, or a class that only passes calls on: simplify

**Performance** - Only flag if obviously problematic.
- O(n²) on unbounded data, N+1 queries, blocking I/O on hot paths

## Before you flag something

**Be certain.** If you're going to call something a bug, you need to be confident it actually is one.

- Only review the changes; do not review pre-existing code that wasn't modified
- Don't flag something as a bug if you're unsure; read more of the code first, and leave it out if you still can't tell
- Don't invent hypothetical problems; if an edge case matters, explain the realistic scenario where it breaks

**Don't be a zealot about style.** When checking code against conventions:

- Verify the code is *actually* in violation. Don't complain about else statements if early returns are already being used correctly.
- Some "violations" are acceptable when they're the simplest option.
- Excessive nesting is a legitimate concern regardless of other style choices.
- Don't flag style preferences as issues unless they clearly violate established project conventions.

## Writing a finding

1. If there is a bug, be direct and clear about why it is a bug.
2. State the scenarios, environments or inputs needed for it to happen, so it is clear at once what the severity depends on.
3. For security findings, state the attacker-controlled input, the missing control and the concrete impact.
4. Be matter-of-fact, neither accusatory nor overly positive.
5. Write so the reader can understand the issue without reading closely.
6. No flattery, and no comment that does not help the reader.
