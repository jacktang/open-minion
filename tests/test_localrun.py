"""The local provider against a stand-in `docker` that runs the script on this machine."""

import os
import subprocess
import sys

import pytest

from minion.ci import local_docker as localrun
from minion.schema import LocalChecks, VerifyConfig
from minion.scm import checkout

FAKE = f"""#!{sys.executable}
import subprocess, sys
args = sys.argv[1:]
if args[0] != "run":
    sys.exit(0)
if "missing-image" in args:
    print("no such image")
    sys.exit(125)
source = args[args.index("--volume") + 1].split(":")[0]
sys.exit(subprocess.run(["sh", "-c", args[-1]], cwd=source).returncode)
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE)
    (bin_dir / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    path = tmp_path / "repo"
    path.mkdir()
    (path / "hello.txt").write_text("hello\n")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        who = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", *who, *args], cwd=path, check=True)
    return path


def config(image="img", **steps):
    steps = steps or {"unit": "grep hello hello.txt"}
    return VerifyConfig(required_steps=list(steps), local=LocalChecks(image=image, steps=steps))


def poll(repo, wanted):
    sha = checkout.head(repo)
    return localrun.LocalDocker().poll(repo, "o/r", sha, "minion/x", wanted)


def test_runs_each_step_on_the_commit_only(repo):
    (repo / "hello.txt").write_text("not committed\n")
    result = poll(repo, config(format="test ! -e .git", unit="grep hello hello.txt"))
    assert result.state == "passed", result.log_tail
    assert [c.status for c in result.checks] == ["PASS", "PASS"]


def test_a_failure_returns_the_log(repo):
    result = poll(repo, config(lint="echo broken; exit 3", unit="true"))
    assert result.state == "failed" and "broken" in result.log_tail
    assert [c.status for c in result.checks] == ["FAIL", "PASS"]


def test_docker_errors_are_not_check_failures(repo):
    assert poll(repo, config(image="missing-image")).state == "infrastructure"


def test_preflight_names_what_is_missing(repo):
    local = localrun.LocalDocker()
    assert "not set" in local.preflight(repo, "x", VerifyConfig(required_steps=["unit"]))
    lacking = config()
    lacking.required_steps.append("lint")
    assert "lacks lint" in local.preflight(repo, "x", lacking)


def test_the_container_is_locked_down():
    args = localrun.command("img", "/src", "minion/x", "n", "true")
    assert args[args.index("--network") + 1] == "none"
    assert args[args.index("--cap-drop") + 1] == "ALL"
    assert args[args.index("--user") + 1].split(":")[0] != "0"
    assert [args[i + 1] for i, a in enumerate(args) if a == "--env"] == ["HOME=/tmp"]


def test_each_step_gets_a_fresh_copy(repo):
    result = poll(repo, config(first="echo changed > hello.txt", second="grep hello hello.txt"))
    assert result.state == "passed", result.log_tail
