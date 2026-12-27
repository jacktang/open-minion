"""Settings must be in the environment before `minion.agents` is imported."""

import os
import tempfile

_home = tempfile.mkdtemp(prefix="minion-test-")
os.environ.update(
    MINION_HOME=_home,
    MINION_MODEL="function:tests.scripted:model",
    MINION_ALLOW_UNPRICED="1",
    NO_PROXY="127.0.0.1,localhost",
    no_proxy="127.0.0.1,localhost",
    PYDANTIC_AI_NO_BANNER="1",
)
for name in ("GITHUB_TOKEN", "MINION_GITHUB_TOKEN", "MINION_GITHUB_APP_ID"):
    os.environ.pop(name, None)
