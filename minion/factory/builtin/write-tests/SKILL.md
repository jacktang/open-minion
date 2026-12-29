---
name: write-tests
description: When adding tests for a change
---
# Writing tests
- Test behaviour through the public interface, not private details. A good test reads like a statement of what the code can do, and survives a refactor.
- Cover the case from the issue, the boundaries around it, and bad input.
- One behaviour per test, with a name that says it.
- No network, clock or random values that make a test fail now and then.
- Take expected values from somewhere independent: a known literal, a worked example or the issue. A test that computes the answer the way the code does cannot fail.
- Check results through the same interface callers use, not by looking behind it, such as querying the database directly.
- Mock only at system boundaries: external services, time, randomness, sometimes the database or file system. Do not mock your own modules.
- A mock must behave as the real thing does. Take its behaviour from the dependency's documentation, types or a recorded response.
