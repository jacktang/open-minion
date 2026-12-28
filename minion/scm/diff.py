"""Reading a unified diff. No I/O, so it is safe in workflow code."""

import re

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def changed_lines(diff: str) -> dict[str, set[int]]:
    """For each file, the line numbers in its new version that the diff added or changed."""
    lines: dict[str, set[int]] = {}
    path, number = None, 0
    in_hunk = False
    for text in diff.split("\n"):
        if text.startswith("diff --git "):
            path, in_hunk = None, False
        elif not in_hunk and text.startswith("+++ "):
            name = text[4:].rstrip("\t")
            path = name[2:] if name.startswith("b/") else None
        elif found := _HUNK.match(text):
            number, in_hunk = int(found[1]), True
        elif in_hunk and path:
            if text.startswith("+"):
                lines.setdefault(path, set()).add(number)
                number += 1
            elif text.startswith(" "):
                number += 1
    return lines
