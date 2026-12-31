"""Docker checks against the stand-in `docker` of conftest, which runs the script here."""

import subprocess

import pytest

from minion.ci import local_docker as localrun
from minion.schema import InnerLoopConfig, PrLoopConfig
from minion.scm import checkout


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    (path / "hello.txt").write_text("hello\n")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        who = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", *who, *args], cwd=path, check=True)
    return path


def config(image="img", **steps):
    steps = steps or {"unit": "grep hello hello.txt"}
    return InnerLoopConfig(image=image, steps=steps), PrLoopConfig(required_steps=list(steps))


def poll(repo, wanted):
    inner, verify = wanted
    sha = checkout.head(repo)
    return localrun.LocalDocker(inner).poll(repo, "o/r", sha, "minion/x", verify)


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
    inner, verify = config()
    local = localrun.LocalDocker(inner)
    assert local.preflight(repo, "x", verify) is None
    assert "needs `required_steps`" in local.preflight(
        repo, "x", PrLoopConfig(provider="cloudflare-builds", worker="w")
    )
    verify.required_steps.append("lint")
    assert "lack lint" in local.preflight(repo, "x", verify)


def test_an_image_the_worker_lacks_is_a_setup_problem():
    inner, _ = config(image="unbuilt-image")
    assert "unbuilt-image is not on the worker" in localrun.LocalDocker(inner).problem()


def test_the_container_is_locked_down():
    args = localrun.command("img", "/src", "minion/x", "n", "true")
    assert args[args.index("--network") + 1] == "none"
    assert args[args.index("--pull") + 1] == "never"
    assert args[args.index("--cap-drop") + 1] == "ALL"
    assert args[args.index("--user") + 1].split(":")[0] != "0"
    assert [args[i + 1] for i, a in enumerate(args) if a == "--env"] == ["HOME=/tmp"]


def test_each_step_gets_a_fresh_copy(repo):
    result = poll(repo, config(first="echo changed > hello.txt", second="grep hello hello.txt"))
    assert result.state == "passed", result.log_tail
