"""The inner loop, on the whole workflow, and the version 2 config that names it."""

import pytest

from minion.factory import config

from .test_lifecycle import loop_events, make_repo, pytestmark, scenario, store  # noqa: F401

V2 = """\
version: 2
loops:
  inner:
    image: img
    auto_fix_rounds: {rounds}
    steps: {{unit: "{step}"}}
  pr:
    required_steps: [format, lint, unit]
    auto_fix_rounds: 3
"""
# Passes on the base commit and fails on the agent's first, wrong change.
ADDS = "! grep -q 'a [*] b' calc.py"


def v2(step=ADDS, rounds=2):
    return V2.format(step=step, rounds=rounds)


def run(fake, check):
    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        [made] = fake.pulls
        sql = "SELECT attempt, step, status FROM checks WHERE task_id = ? ORDER BY 1, 2"
        rows = [tuple(r.values()) for r in store().query(sql, [task.task_id])]
        ended = [e for e in loop_events(task) if e[:2] == ("LOOP_ENDED", "inner")]
        check(made, rows, ended[0][2:])

    scenario(body)


def test_fixes_before_the_first_push(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=v2())

    def check(made, rows, ended):
        assert ended == ("passed", 1)
        assert "Inner loop: passed after 1 auto-fix round" in made["body"]
        assert [r for r in rows if r[1] == "inner:unit"] == [
            (1, "inner:unit", "FAIL"),
            (2, "inner:unit", "PASS"),
        ]
        # CI never saw the broken commit.
        assert {r[2] for r in rows if r[1] == "unit"} == {"PASS"}

    # The review loop is required in version 2.
    run(fake, check)


def test_pushes_anyway_when_the_rounds_run_out(tmp_path, monkeypatch):
    fake = make_repo(tmp_path, monkeypatch, config=v2(rounds=0))

    def check(made, rows, ended):
        assert ended == ("failed", 0)
        assert "pushed for CI to decide" in made["body"]
        assert "FAIL" in {r[2] for r in rows if r[1] == "unit"}  # CI caught and fixed it

    run(fake, check)


@pytest.mark.parametrize("step", ["false", "exit 125"])
def test_does_not_fix_what_the_change_did_not_cause(tmp_path, monkeypatch, step):
    broken = v2(step=step)
    if step == "exit 125":
        broken = broken.replace("image: img", "image: missing-image")
    fake = make_repo(tmp_path, monkeypatch, config=broken)

    def check(made, rows, ended):
        assert ended == ("skipped", 0)
        assert "Inner loop: " in made["body"]

    run(fake, check)


def test_version_2_reads_loops():
    text = v2() + "  review: {fix: [high]}\nagents:\n  review: {skills: [add]}\n"
    parsed = config.parse(text)
    assert parsed.inner.auto_fix_rounds == 2 and parsed.limits.auto_fix_rounds == 3
    assert parsed.verify.required_steps == ["format", "lint", "unit"]
    assert parsed.agents.review.enabled and parsed.agents.review.fix == ["high"]
    assert config.RepoConfig.model_validate(parsed.model_dump()) == parsed


@pytest.mark.parametrize(
    "text, why",
    [
        ("version: 1\nverify: {required_steps: [unit]}\n", "the inner loop is required"),
        ("version: 2\nloops: {pr: {required_steps: [unit]}}\n", "loops.inner is required"),
        ("version: 2\nloops: {inner: {image: i, steps: {u: t}}}\n", "loops.pr is required"),
        (v2().replace('{unit: "' + ADDS + '"}', "{}"), "steps"),
        (v2() + "verify: {required_steps: [unit]}\n", "version 2 has no `verify`"),
        (v2() + "  merge: {by: person}\n", "unknown keys: merge"),
        (v2() + "limits: {auto_fix_rounds: 1}\n", "in `loops.pr`"),
        (v2() + "agents:\n  review: {enabled: false}\n", "agents.review.enabled"),
        (v2() + "inner: {image: i, steps: {u: t}}\n", "unknown key `inner`"),
    ],
)
def test_rejects(text, why):
    with pytest.raises(config.ConfigError, match=why):
        config.parse(text)
