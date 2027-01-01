"""Settings must be in the environment before `minion.agents` is imported."""

import os
import sys
import tempfile
from pathlib import Path

_home = tempfile.mkdtemp(prefix="minion-test-")
os.environ.update(
    MINION_HOME=_home,
    MINION_MODEL="function:tests.scripted:model",
    MINION_ALLOW_UNPRICED="1",
    MINION_APPROVAL_POLL_SECONDS="0.2",
    MINION_MAIN_POLL_SECONDS="0.2",
    NO_PROXY="127.0.0.1,localhost",
    no_proxy="127.0.0.1,localhost",
    PYDANTIC_AI_NO_BANNER="1",
)
for name in ("GITHUB_TOKEN", "MINION_GITHUB_TOKEN", "MINION_GITHUB_APP_ID"):
    os.environ.pop(name, None)

# A stand-in `docker` that runs the script on this machine, for the inner loop.
FAKE_DOCKER = f"""#!{sys.executable}
import subprocess, sys
args = sys.argv[1:]
if args[:2] == ["image", "inspect"]:
    sys.exit(1 if args[2] == "unbuilt-image" else 0)
if args[0] != "run":
    sys.exit(0)
if "missing-image" in args:
    print("no such image")
    sys.exit(125)
source = args[args.index("--volume") + 1].split(":")[0]
sys.exit(subprocess.run(["sh", "-c", args[-1]], cwd=source).returncode)
"""
_docker = Path(_home) / "bin" / "docker"
_docker.parent.mkdir()
_docker.write_text(FAKE_DOCKER)
_docker.chmod(0o755)
os.environ["PATH"] = f"{_docker.parent}{os.pathsep}{os.environ['PATH']}"
