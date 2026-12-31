"""Workers Builds against a fake API. The responses are what the documentation implies, not
what an account has been seen to send."""

import subprocess

import httpx
import pytest

from minion import ci
from minion.ci import cloudflare_builds as cf
from minion.factory import config

from .test_lifecycle import make_repo, store
from .test_lifecycle import pytestmark as needs_temporal
from .test_stage2 import run

LOOPS = "version: 2\nloops:\n  inner: {image: i, steps: {unit: 'true'}}\n  pr: "
YAML = LOOPS + "{provider: cloudflare-builds, worker: my-worker}\n"
VERIFY = config.parse(YAML).loops.pr
SETTINGS = {
    "production_settings": {"build_command": "bash .minion/ci.sh"},
    "previews_base_config": {"build_command": "bash .minion/ci.sh", "deploy_command": "true"},
}


def build(sha="abc", branch="minion/t", outcome="success", number=1):
    return {
        "build_uuid": f"b{number}",
        "build_outcome": outcome,
        "created_on": f"2026-01-01T00:00:{number:02d}Z",
        "build_trigger_metadata": {"commit_hash": sha, "branch": branch},
    }


class Fake:
    """Answers the Builds API. `builds` may be a function, called for each listing."""

    def __init__(self, monkeypatch, builds=(), settings=SETTINGS, status=200):
        self.builds, self.settings, self.status = builds, settings, status
        self.cancelled: list[str] = []
        monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "secret-token")
        monkeypatch.setenv("MINION_CLOUDFLARE_WORKERS", "my-worker")
        real = cf.Cloudflare.__init__
        transport = httpx.MockTransport(self.answer)
        monkeypatch.setattr(cf.Cloudflare, "__init__", lambda api: real(api, transport))

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer secret-token"
        path = request.url.path.removeprefix("/client/v4/accounts/acct")
        if self.status != 200:
            return httpx.Response(self.status, json={})
        if path == "/workers/scripts":
            result = [{"id": "other", "tag": "t0"}, {"id": "my-worker", "tag": "t1"}]
        elif path == "/builds/workers/t1":
            result = self.settings
        elif path == "/builds/workers/t1/builds":
            result = list(self.builds() if callable(self.builds) else self.builds)
        elif path.endswith("/logs"):
            if not request.url.params.get("cursor"):
                result = {"lines": [[1, "npm ci"]], "cursor": "next", "truncated": True}
            else:
                result = {"lines": [[2, "1 test failed"]], "truncated": False}
        elif path.endswith("/cancel"):
            self.cancelled.append(path.split("/")[-2])
            result = {}
        else:
            return httpx.Response(404, json={})
        return httpx.Response(200, json={"success": True, "result": result})


def poll():
    return cf.CloudflareBuilds().poll(None, "o/r", "abc", "minion/t", VERIFY)


@pytest.mark.parametrize(
    "builds, state",
    [
        ([], "pending"),
        ([build(sha="other")], "pending"),
        ([build(outcome=None)], "pending"),
        ([build()], "passed"),
        ([build(outcome="fail")], "failed"),
        ([build(outcome="cancelled")], "infrastructure"),
        ([build(outcome="something new")], "infrastructure"),
        # A retried build replaces the earlier one.
        ([build(outcome="fail", number=1), build(number=2)], "passed"),
        # The base commit, already built on main: only a success counts.
        ([build(branch="main")], "passed"),
        ([build(branch="main", outcome="fail")], "pending"),
    ],
)
def test_poll(monkeypatch, builds, state):
    Fake(monkeypatch, builds)
    assert poll().state == state


def test_a_failed_build_brings_its_log(monkeypatch):
    Fake(monkeypatch, [build(outcome="fail")])
    result = poll()
    assert result.run_id == "b1" and "acct" not in result.run_url
    assert [(c.step, c.status) for c in result.checks] == [("cloudflare-build", "FAIL")]
    assert result.log_tail == "npm ci\n1 test failed"


def test_cancel_stops_only_running_builds_of_the_branch(monkeypatch):
    fake = Fake(
        monkeypatch,
        [build(outcome=None), build(number=2), build(branch="main", outcome=None, number=3)],
    )
    cf.CloudflareBuilds().cancel("o/r", "minion/t")
    assert fake.cancelled == ["b1"]
    fake.status = 500
    cf.CloudflareBuilds().cancel("o/r", "minion/t")  # does not raise


@pytest.mark.parametrize(
    "change, reason",
    [
        ({}, None),
        ({"production_settings": {"build_command": "npm test"}}, "build commands"),
        ({"previews_base_config": {"deploy_command": "true"}}, "build commands"),
        (
            {"previews_base_config": {"build_command": "bash .minion/ci.sh"}},
            "preview command",
        ),
    ],
)
def test_preflight(monkeypatch, change, reason):
    Fake(monkeypatch, settings=SETTINGS | change)
    monkeypatch.setattr(cf.checkout, "read_at", lambda *a: "#!/bin/sh\n")
    problem = cf.CloudflareBuilds().preflight(None, "abc", VERIFY)
    assert problem is None if reason is None else reason in problem


def test_previews_can_be_accepted(monkeypatch):
    deploys = {"build_command": "bash .minion/ci.sh", "deploy_command": "npx wrangler preview"}
    Fake(monkeypatch, settings=SETTINGS | {"previews_base_config": deploys})
    monkeypatch.setattr(cf.checkout, "read_at", lambda *a: "x")
    allowed = VERIFY.model_copy(update={"allow_previews": True})
    assert cf.CloudflareBuilds().preflight(None, "abc", allowed) is None


def test_preflight_refuses(monkeypatch):
    check = cf.CloudflareBuilds().preflight
    Fake(monkeypatch)
    monkeypatch.setattr(cf.checkout, "read_at", lambda *a: None)
    assert "ci.sh is missing" in check(None, "abc", VERIFY)
    monkeypatch.setattr(cf.checkout, "read_at", lambda *a: "x")
    monkeypatch.setenv("MINION_CLOUDFLARE_WORKERS", "other")
    assert "MINION_CLOUDFLARE_WORKERS" in check(None, "abc", VERIFY)
    monkeypatch.setenv("MINION_CLOUDFLARE_WORKERS", "my-worker")
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN")
    assert "are not set" in check(None, "abc", VERIFY)


def test_a_refused_request_does_not_show_the_account(monkeypatch):
    fake = Fake(monkeypatch, status=403)
    with pytest.raises(ci.CloudflareError) as raised:
        poll()
    assert "403" in str(raised.value) and "acct" not in str(raised.value)
    fake.status = 503
    with pytest.raises(RuntimeError) as raised:
        poll()
    assert not isinstance(raised.value, ci.CloudflareError) and "acct" not in str(raised.value)


@pytest.mark.parametrize(
    "verify",
    [
        "{provider: cloudflare-builds}",
        "{provider: cloudflare-builds, worker: ../x}",
        "{provider: cloudflare-builds, worker: w, workflow: other.yml}",
        "{required_steps: [unit], worker: w}",
        "{required_steps: [unit], allow_previews: true}",
        "{}",
    ],
)
def test_rejects(verify):
    with pytest.raises(config.ConfigError):
        config.parse(f"{LOOPS}{verify}\n")


def test_the_config_survives_a_round_trip():
    parsed = config.parse(YAML)
    assert type(parsed).model_validate(parsed.model_dump()) == parsed


@needs_temporal
def test_a_task_is_verified_and_auto_fixed(tmp_path, monkeypatch):
    fake_github = make_repo(tmp_path, monkeypatch, config=YAML, extra={".minion/ci.sh": "true\n"})
    seen: dict[tuple[str, str], str] = {}

    def git(*args: str) -> str:
        cmd = ["git", "--git-dir", str(tmp_path / "o" / "r.git"), *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

    def builds():
        refs = git("for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/minion")
        for branch, sha in (line.split() for line in refs.splitlines()):
            seen[branch, sha] = "fail" if "a * b" in git("show", f"{sha}:calc.py") else "success"
        return [
            build(sha, branch, outcome, number)
            for number, ((branch, sha), outcome) in enumerate(seen.items())
        ]

    Fake(monkeypatch, builds)

    def check(task, made, show):
        assert "a + b" in show("calc.py")
        assert "cloudflare-build | PASS" in made["body"]
        rows = store().query(
            "SELECT status FROM checks"
            " WHERE task_id = ? AND step = 'cloudflare-build' ORDER BY attempt",
            [task.task_id],
        )
        # The last build is of the commit that fixes what review found.
        assert [r["status"] for r in rows] == ["PASS", "FAIL", "PASS", "PASS"]

    run(fake_github, check)
