"""Git operations on the worker. Nothing here runs code from the repository."""

import base64
import os
import subprocess
from pathlib import Path, PurePosixPath

from .models import Commit
from .review import is_test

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


class PushRefused(CheckoutError):
    """The remote said no, and trying again would not help."""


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


def list_at(checkout: Path, sha: str, directory: str) -> list[str]:
    """Markdown files directly in `directory` at `sha`."""
    names = git(checkout, "ls-tree", "--name-only", "-z", sha, "--", f"{directory}/")
    return sorted(n for n in names.split("\0") if n.endswith(".md"))


def diff(checkout: Path, *revisions: str) -> str:
    return git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", *revisions)


def export(checkout: Path, sha: str, dest: Path) -> None:
    """The files of `sha`, without any Git data."""
    dest.mkdir(parents=True)
    index = dest.parent / "export-index"
    env = _env(None) | {"GIT_INDEX_FILE": str(index)}
    base = [
        "git",
        "-c",
        f"core.hooksPath={os.devnull}",
        f"--git-dir={checkout / '.git'}",
        f"--work-tree={dest}",
    ]
    for args in (["read-tree", sha], ["checkout-index", "--all", "--force"]):
        done = subprocess.run([*base, *args], cwd=checkout, env=env, capture_output=True, text=True)
        if done.returncode:
            raise CheckoutError(f"git {args[0]} failed: {done.stderr.strip()[-2000:]}")


def head(checkout: Path) -> str:
    return git(checkout, "rev-parse", "HEAD").strip()


def restore(checkout: Path, good_sha: str, message: str) -> str:
    """A new commit with the files of `good_sha`. History is not rewritten."""
    git(checkout, "read-tree", "-u", "--reset", good_sha)
    git(checkout, "clean", "-fdxq")
    if git(checkout, "status", "--porcelain").strip():
        _commit(checkout, message)
    return head(checkout)


def _commit(checkout: Path, message: str) -> None:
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


def commit(
    checkout: Path,
    base_sha: str,
    message: str,
    only: list[str] | None = None,
    frozen: list[str] | None = None,
    allow_empty: bool = False,
    previous: str | None = None,
) -> Commit:
    """Commit what the agent wrote, after checking the paths against the base commit.

    `only` limits what this commit may touch to test paths, and `frozen` names files it
    must leave alone. Both, and `step`, are measured from `previous` (default `base_sha`),
    not from HEAD, so a retry after the commit was made gets the same answer.
    """
    # `--force`: nothing has run here, so every ignored file is one the agent wrote.
    git(checkout, "add", "--all", "--force")
    changed = git(checkout, "diff", "--cached", "--name-only", "--no-renames", "-z", base_sha)
    paths = [p for p in changed.split("\0") if p]
    if not paths and not allow_empty:
        raise NoChanges("the agent made no changes")
    if bad := [p for p in paths if forbidden(p)]:
        raise ForbiddenChange(f"forbidden paths changed: {', '.join(bad)}")
    since = previous or base_sha
    new = git(checkout, "diff", "--cached", "--name-only", "--no-renames", "-z", since)
    step = [p for p in new.split("\0") if p]
    if only is not None and (bad := [p for p in step if not is_test(p, only)]):
        raise ForbiddenChange(f"the test role changed non-test files: {', '.join(bad)}")
    if bad := sorted(set(step) & set(frozen or [])):
        raise ForbiddenChange(f"the tester's files were changed: {', '.join(bad)}")
    if git(checkout, "status", "--porcelain").strip():
        _commit(checkout, message)
    return Commit(
        sha=head(checkout), changed=paths, step=step, flagged=[p for p in paths if flagged(p)]
    )


def push(checkout: Path, sha: str, branch: str, token: str | None) -> None:
    if not branch.startswith("minion/"):
        raise CheckoutError(f"refusing to push outside minion/: {branch}")
    try:
        git(checkout, "push", "--quiet", "origin", f"{sha}:refs/heads/{branch}", token=token)
    except CheckoutError as exc:
        reason = str(exc)
        if "non-fast-forward" in reason or "fetch first" in reason:
            raise PushRefused(f"{branch} has commits Minion does not have") from exc
        if "403" in reason or "Permission" in reason:
            raise PushRefused(
                f"not allowed to push {branch}; the token needs Contents: write"
            ) from exc
        raise


def delete_remote_branch(checkout: Path, branch: str, token: str | None) -> None:
    if not branch.startswith("minion/"):
        raise CheckoutError(f"refusing to delete outside minion/: {branch}")
    if git(checkout, "ls-remote", "origin", f"refs/heads/{branch}", token=token).strip():
        git(checkout, "push", "--quiet", "origin", "--delete", branch, token=token)
