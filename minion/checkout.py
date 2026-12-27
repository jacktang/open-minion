"""Git operations on the worker. Nothing here runs code from the repository."""

import base64
import os
import subprocess
from pathlib import Path, PurePosixPath

from .models import Commit

FORBIDDEN = (".github", ".minion")
FLAGGED_NAMES = {
    "conftest.py",
    "pyproject.toml",
    "Makefile",
    "setup.py",
    "setup.cfg",
    "tox.ini",
    "pytest.ini",
    "ruff.toml",
    ".ruff.toml",
    ".gitignore",
    ".gitattributes",
    "uv.lock",
    "poetry.lock",
    "AGENTS.md",
    "CLAUDE.md",
}


class CheckoutError(RuntimeError):
    pass


class ForbiddenChange(CheckoutError):
    pass


class NoChanges(CheckoutError):
    pass


def _env(token: str | None) -> dict[str, str]:
    env = dict(os.environ)
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    if token:
        # Passed through the environment, so it is not in argv or `.git/config`.
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="http.extraHeader",
            GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}",
        )
    return env


def git(cwd: Path | None, *args: str, token: str | None = None) -> str:
    cmd = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.quotePath=false", *args]
    done = subprocess.run(
        cmd, cwd=cwd, env=_env(token), capture_output=True, text=True, errors="replace"
    )
    if done.returncode:
        raise CheckoutError(f"git {args[0]} failed: {done.stderr.strip()[-2000:]}")
    return done.stdout


def clone(url: str, dest: Path, base_sha: str, branch: str, token: str | None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    git(None, "clone", "--quiet", "--no-checkout", url, str(dest), token=token)
    git(dest, "checkout", "--quiet", "-b", branch, base_sha)


def read_at(checkout: Path, sha: str, path: str) -> str | None:
    """A regular file's content at `sha`, or None. Symlinks are not followed."""
    entry = git(checkout, "ls-tree", sha, "--", path).split()
    if not entry or entry[0] not in ("100644", "100755"):
        return None
    return git(checkout, "cat-file", "blob", entry[2])


def forbidden(path: str) -> bool:
    return PurePosixPath(path).parts[0].lower() in FORBIDDEN


def flagged(path: str) -> bool:
    p = PurePosixPath(path)
    return (
        p.name in FLAGGED_NAMES
        or p.name.startswith(("test_", "requirements"))
        or p.stem.endswith("_test")
        or any(part in ("tests", "test") for part in p.parts[:-1])
    )


def commit(checkout: Path, base_sha: str, message: str) -> Commit:
    """Commit what the agent wrote, after checking the paths against the base commit."""
    # `--force`: nothing has run here, so every ignored file is one the agent wrote.
    git(checkout, "add", "--all", "--force")
    changed = git(checkout, "diff", "--cached", "--name-only", "--no-renames", "-z", base_sha)
    paths = [p for p in changed.split("\0") if p]
    if not paths:
        raise NoChanges("the agent made no changes")
    if bad := [p for p in paths if forbidden(p)]:
        raise ForbiddenChange(f"forbidden paths changed: {', '.join(bad)}")
    if git(checkout, "status", "--porcelain").strip():
        git(
            checkout,
            "-c",
            "user.name=Open Minion",
            "-c",
            "user.email=open-minion@users.noreply.github.com",
            "commit",
            "--quiet",
            "--no-verify",
            "-m",
            message,
        )
    sha = git(checkout, "rev-parse", "HEAD").strip()
    return Commit(sha=sha, changed=paths, flagged=[p for p in paths if flagged(p)])


def push(checkout: Path, sha: str, branch: str, token: str | None) -> None:
    if not branch.startswith("minion/"):
        raise CheckoutError(f"refusing to push outside minion/: {branch}")
    git(checkout, "push", "--quiet", "origin", f"{sha}:refs/heads/{branch}", token=token)


def delete_remote_branch(checkout: Path, branch: str, token: str | None) -> None:
    if not branch.startswith("minion/"):
        raise CheckoutError(f"refusing to delete outside minion/: {branch}")
    if git(checkout, "ls-remote", "origin", f"refs/heads/{branch}", token=token).strip():
        git(checkout, "push", "--quiet", "origin", "--delete", branch, token=token)
