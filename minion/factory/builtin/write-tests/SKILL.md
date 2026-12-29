---
name: write-tests
description: When adding tests for a change
---
# Writing tests
- Test behaviour through the public interface, not private details.
- Cover the case from the issue, the boundaries around it, and bad input.
- One behaviour per test, with a name that says it.
- No network, clock or random values that make a test fail now and then.
