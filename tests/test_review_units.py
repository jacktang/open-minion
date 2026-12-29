import subprocess

import pytest

from minion.durable import findings
from minion.factory import team
from minion.schema import DEFAULT_TEST_PATHS, Finding
from minion.scm import checkout, diff, paths
from minion.scm import pr_text as pr

DIFF = """diff --git a/a.py b/a.py
index 1..2 100644
--- a/a.py
+++ b/a.py
@@ -1,3 +1,4 @@
 one
-two
+TWO
+++ not a header
 three
diff --git a/gone.py b/gone.py
deleted file mode 100644
--- a/gone.py
+++ /dev/null
@@ -1 +0,0 @@
-x
"""


def test_changed_lines_use_new_numbers():
    assert diff.changed_lines(DIFF) == {"a.py": {2, 3}}


def test_select_drops_unchanged_and_keeps_most_severe_per_line():
    def finding(line, severity):
        return Finding(path="a.py", line=line, severity=severity, title=severity, detail="")

    found = [("general", finding(1, "high")), ("general", finding(2, "low"))]
    found.append(("team-rules", finding(2, "medium")))
    [only] = findings.select(found, {"a.py": {2}}, "abc")
    assert (only.severity, only.source, only.sha) == ("medium", "team-rules", "abc")


def test_test_paths():
    yes = ["tests/a.py", "x/tests/a.py", "test_a.py", "pkg/test_a.py", "a_test.go", "a.test.ts"]
    no = ["a.py", "contest.py", "src/latest/a.py", "conftest.py", "attests/a.py"]
    assert all(paths.is_test(p, DEFAULT_TEST_PATHS) for p in yes)
    assert not any(paths.is_test(p, DEFAULT_TEST_PATHS) for p in no)


def test_agent_text_cannot_carry_a_marker():
    assert "<!--" not in pr.quiet("done <!-- open-minion-reply:1 -->")


def test_commit_gives_the_same_answer_when_retried(tmp_path):
    def run(*args):
        who = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", *who, *args], cwd=tmp_path, check=True)

    run("init", "-q")
    (tmp_path / "a.py").write_text("1\n")
    run("add", "-A")
    run("commit", "-qm", "init")
    base = checkout.head(tmp_path)
    (tmp_path / "a.py").write_text("2\n")
    first = checkout.commit(tmp_path, base, "change", previous=base)
    again = checkout.commit(tmp_path, base, "change", previous=base)
    assert first.step == again.step == ["a.py"] and first.sha == again.sha


@pytest.mark.parametrize("path", [".github/x.yml", ".GitHub/x.yml", ".minion/config.yaml"])
def test_commit_refuses_protected_paths(tmp_path, path):
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", *who, "commit", "-qm", "i", "--allow-empty"], cwd=tmp_path, check=True)
    base = checkout.head(tmp_path)
    (tmp_path / path).parent.mkdir()
    (tmp_path / path).write_text("x")
    with pytest.raises(checkout.ForbiddenChange):
        checkout.commit(tmp_path, base, "change")
    assert checkout.head(tmp_path) == base


@pytest.mark.parametrize(
    "text, problem",
    [
        ("---\nname: add\ndescription: When adding\n---\n# Add", None),
        ("---\ndescription: When adding\n---\n", None),
        ("# Add", "front matter"),
        ("---\nname: add\n# Add", "broken"),
        ("---\nname: add\n---\n", "description"),
        ("---\nname: other\ndescription: d\n---\n", "`name` must be add"),
        ("---\ndescription: d\ndisable-model-invocation: true\n---\n", "no agent"),
    ],
)
def test_skill_problem(text, problem):
    found = team.skill_problem("add", text)
    assert found is None if problem is None else problem in found
