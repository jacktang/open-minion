"""Imports go one way between the packages of `minion`."""

import ast
from pathlib import Path

ROOT = Path(__file__).parent.parent / "minion"

# What each part may import from the rest of `minion`.
ALLOWED = {
    "schema": set(),
    "settings": set(),
    "store": set(),
    "progress": set(),
    "scm": {"schema"},
    "factory": {"schema", "scm"},
    "ci": {"schema", "scm"},
    "agents": {"schema", "settings", "factory"},
    "durable": {"schema", "settings", "store", "scm", "factory", "ci", "agents"},
    "cli": {"schema", "settings", "store", "progress", "scm", "durable"},
}


def imported(path: Path) -> set[str]:
    """The parts of `minion` that a module imports."""
    package = ["minion", *path.relative_to(ROOT).parts[:-1]]
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = base + (node.module.split(".") if node.module else [])
            names = [module + [alias.name] for alias in node.names]
        elif isinstance(node, ast.Import):
            names = [alias.name.split(".") for alias in node.names]
        else:
            continue
        found |= {name[1] for name in names if len(name) > 1 and name[0] == "minion"}
    return found


def test_imports_go_one_way():
    seen = set()
    for path in ROOT.rglob("*.py"):
        part = path.relative_to(ROOT).parts[0].removesuffix(".py")
        if part == "__init__":
            continue
        seen.add(part)
        assert part in ALLOWED, f"add {part} to ALLOWED"
        wrong = imported(path) - ALLOWED[part] - {part}
        assert not wrong, f"{path.relative_to(ROOT)} may not import {', '.join(sorted(wrong))}"
    assert seen == set(ALLOWED)
