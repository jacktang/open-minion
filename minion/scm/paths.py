"""Which paths an agent may not change, which need a look, and which are tests."""

from fnmatch import fnmatchcase
from pathlib import PurePosixPath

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
    "package.json",
    "package-lock.json",
    "wrangler.toml",
    "wrangler.json",
    "wrangler.jsonc",
    "tsconfig.json",
    "eslint.config.js",
    "eslint.config.mjs",
    "vitest.config.js",
    "vitest.config.ts",
    "uv.lock",
    "poetry.lock",
    "AGENTS.md",
    "CLAUDE.md",
}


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


def is_test(path: str, patterns: list[str]) -> bool:
    """A pattern with a slash matches the whole path, otherwise the file name."""
    name = path.rsplit("/", 1)[-1]
    return any(fnmatchcase(path if "/" in p else name, p) for p in patterns)
