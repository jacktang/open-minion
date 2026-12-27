from minion import review
from minion.models import DEFAULT_TEST_PATHS, Finding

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
    assert review.changed_lines(DIFF) == {"a.py": {2, 3}}


def test_select_drops_unchanged_and_keeps_most_severe_per_line():
    def finding(line, severity):
        return Finding(path="a.py", line=line, severity=severity, title=severity, detail="")

    found = [("general", finding(1, "high")), ("general", finding(2, "low"))]
    found.append(("team-rules", finding(2, "medium")))
    [only] = review.select(found, {"a.py": {2}}, "abc")
    assert (only.severity, only.source, only.sha) == ("medium", "team-rules", "abc")


def test_test_paths():
    yes = ["tests/a.py", "x/tests/a.py", "test_a.py", "pkg/test_a.py", "a_test.go", "a.test.ts"]
    no = ["a.py", "contest.py", "src/latest/a.py", "conftest.py", "attests/a.py"]
    assert all(review.is_test(p, DEFAULT_TEST_PATHS) for p in yes)
    assert not any(review.is_test(p, DEFAULT_TEST_PATHS) for p in no)
