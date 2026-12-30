# /// script
# requires-python = ">=3.12"
# dependencies = ["e2b==2.46.0"]
# ///
"""Runs checks on a commit's files in E2B sandboxes, as the inner loop is designed to.

Usage: run.py [directory in a git repository]. Without one, it checks `sample/`.
The same script talks to E2B Embed or E2B cloud; only the environment differs.
"""

import subprocess
import sys
from pathlib import Path

from e2b import CommandExitException, Sandbox

TEMPLATE = "open-minion-sample"
STEPS = {
    "format": "ruff format --no-cache --check .",
    "lint": "ruff check --no-cache .",
    "unit": "python -m pytest -q -p no:cacheprovider",
}
WORK = "/tmp/work"


def files_of(directory: Path) -> bytes:
    """What is committed at HEAD: no .git, no .env, nothing untracked."""
    command = ["git", "-C", str(directory), "archive", "--format=tar", "HEAD"]
    return subprocess.run(command, check=True, capture_output=True).stdout


def run_step(command: str, archive: bytes) -> tuple[bool, str]:
    """One step in one new sandbox, without network and without any key."""
    sandbox = Sandbox.create(template=TEMPLATE, timeout=600, allow_internet_access=False)
    try:
        sandbox.files.write("/tmp/source.tar", archive)
        sandbox.commands.run(f"mkdir -p {WORK} && tar -xf /tmp/source.tar -C {WORK}")
        try:
            done = sandbox.commands.run(command, cwd=WORK, timeout=300)
        except CommandExitException as failed:
            return False, failed.stdout + failed.stderr
        return True, done.stdout + done.stderr
    finally:
        sandbox.kill()


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "sample"
    archive = files_of(target)
    failed = False
    for name, command in STEPS.items():
        passed, output = run_step(command, archive)
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
        if not passed:
            failed = True
            print(output[-4000:])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
