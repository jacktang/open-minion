"""`factory.yaml`: what it accepts, and what the worker refuses to do for a repository."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from pydantic_ai_harness.temporal import PydanticAIPlugin
from temporalio.worker import Replayer

from minion import settings
from minion.agents.llm import build_model
from minion.durable.codec import DATA_CONVERTER
from minion.durable.workflows import TaskWorkflow
from minion.factory import config, team
from minion.factory import model_rules as modelspec
from minion.schema import ModelDef

from .test_lifecycle import CONFIG, make_repo, pytestmark, scenario, store  # noqa: F401

MODELS = """\
models:
  flash: {api: openai, model: deepseek-flash, base_url: "https://api.deepseek.com",
          key_env: DEEPSEEK_API_KEY}
  opus: {api: anthropic, model: claude-opus-5-6, key_env: ANTHROPIC_API_KEY}
"""


def test_agents_refer_to_models():
    agents = "agents:\n  default: {model: flash}\n  review: {model: opus, enabled: true}\n"
    parsed = config.parse(CONFIG + MODELS + agents)
    assert parsed.model_name("code") == "flash" and parsed.model_name("review") == "opus"
    assert config.parse(CONFIG).model_name("code") is None  # the worker's MINION_MODEL


@pytest.mark.parametrize(
    "extra",
    [
        "agents:\n  code: {model: nope}\n",
        "models:\n  m: {api: openai, model: x, key_env: GITHUB_TOKEN}\n",
        "models:\n  m: {api: function, model: 'os:system'}\n",
        "skills_dir: docs/skills\n",
        "skills_dir: .minion/../..\n",
        "instructions: ../secrets\n",
        "agents:\n  review: {rules_dir: /etc}\n",
        "agents:\n  code: {skills: ['../../x']}\n",
        "agents:\n  code: {skills: [Add_Numbers]}\n",
        "review: {enabled: true}\n",
    ],
)
def test_rejects(extra):
    with pytest.raises(config.ConfigError):
        config.parse(CONFIG + extra)


def definition(**fields) -> ModelDef:
    return ModelDef(**{"api": "openai", "model": "m", "key_env": "X_API_KEY"} | fields)


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/v1",
        "http://api.openai.com/v1",
        "https://api.openai.com.evil.example",
        "https://api.openai.com@evil.example",
        "https://evil.example\\@api.openai.com",
        "https://api.openai.com:8443/v1",
        "file:///etc/passwd",
    ],
)
def test_keys_only_go_to_allowed_hosts(monkeypatch, url):
    monkeypatch.setenv("X_API_KEY", "secret")
    monkeypatch.delenv("MINION_MODEL_HOSTS", raising=False)
    assert modelspec.problem(definition(base_url=url))
    with pytest.raises(Exception, match="base_url|not allowed"):
        build_model(modelspec.encode(definition(base_url=url)))


def test_allowed_hosts_and_missing_keys(monkeypatch):
    monkeypatch.setenv("X_API_KEY", "secret")
    monkeypatch.delenv("Y_API_KEY", raising=False)
    monkeypatch.setenv("MINION_MODEL_HOSTS", "localhost:11434")
    assert modelspec.problem(definition()) is None
    local = definition(base_url="http://localhost:11434/v1", key_env=None)
    assert modelspec.problem(local) is None
    assert "not set" in modelspec.problem(definition(key_env="Y_API_KEY"))
    assert "required" in modelspec.problem(definition(key_env=None))
    assert "secret" not in modelspec.encode(definition())


def test_a_lookalike_host_is_not_deepseek(monkeypatch):
    monkeypatch.setenv("X_API_KEY", "secret")
    monkeypatch.setenv("MINION_MODEL_HOSTS", "api.deepseek.com.lan")
    model = build_model(modelspec.encode(definition(base_url="https://api.deepseek.com.lan/v1")))
    assert model.client.base_url.host == "api.deepseek.com.lan"


@pytest.mark.parametrize(
    "api, variable",
    [("openai", "OPENAI_CUSTOM_HEADERS"), ("anthropic", "ANTHROPIC_CUSTOM_HEADERS")],
)
def test_the_workers_extra_headers_stay_with_their_vendor(monkeypatch, api, variable):
    monkeypatch.setenv("X_API_KEY", "secret")
    monkeypatch.setenv(variable, "x-gateway: secret")
    elsewhere = definition(api=api, base_url="https://api.deepseek.com/anthropic")
    assert variable in modelspec.problem(elsewhere)


def test_no_key_means_no_key_is_sent(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "workers-own-key")
    monkeypatch.setenv("MINION_MODEL_HOSTS", "localhost:11434")
    model = build_model(
        modelspec.encode(definition(base_url="http://localhost:11434/v1", key_env=None))
    )
    assert model.client.api_key == "no-key"


def test_old_file_name_still_works(tmp_path, monkeypatch):
    files = {".minion/config.yaml": CONFIG}
    monkeypatch.setattr(config.checkout, "read_at", lambda path, sha, name: files.get(name))
    assert config.load(tmp_path, "sha", "main").verify.required_steps
    files.clear()
    with pytest.raises(config.ConfigError, match="factory.yaml is missing"):
        config.load(tmp_path, "sha", "main")


def test_shipped_config_is_valid():
    text = (Path(__file__).parent.parent / ".minion" / "factory.yaml").read_text()
    parsed = config.parse(text)
    skills = Path(__file__).parent.parent / parsed.skills_dir
    for role in ("plan", "investigate", "code", "test", "review"):
        for name in getattr(parsed.agents, role).skills:
            assert team.skill_problem(name, (skills / name / "SKILL.md").read_text()) is None, name


class ModelServer(BaseHTTPRequestHandler):
    """One OpenAI-compatible reply: the investigation report."""

    calls: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.calls.append((self.path, self.headers["Authorization"], body["model"]))
        names = [t["function"]["name"] for t in body["tools"]]
        name = next(n for n in names if "final" in n)
        report = {"summary": "from the repo's model", "findings": [], "suggested_next_steps": []}
        call = {"id": "1", "type": "function"}
        call["function"] = {"name": name, "arguments": json.dumps(report)}
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
        reply = json.dumps(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": message}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


def test_a_task_uses_the_repositorys_model(tmp_path, monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host = f"127.0.0.1:{server.server_port}"
    monkeypatch.setenv("MINION_MODEL_HOSTS", host)
    monkeypatch.setenv("STUB_API_KEY", "stub-secret")
    ModelServer.calls = []
    model = {"api": "openai", "model": "stub-model", "base_url": f"http://{host}/v1"}
    model |= {"key_env": "STUB_API_KEY", "price": {"input": 2, "output": 10}}
    extra = {"models": {"stub": model}, "agents": {"investigate": {"model": "stub"}}}
    make_repo(tmp_path, monkeypatch, config=CONFIG + yaml.safe_dump(extra))

    async def body(handle, task):
        outcome = await handle.result()
        assert outcome.state == "COMPLETED", outcome.reason
        assert ModelServer.calls == [("/v1/chat/completions", "Bearer stub-secret", "stub-model")]
        assert outcome.cost_usd == pytest.approx(0.007)
        [row] = store().query("SELECT model FROM usage WHERE task_id = ?", [task.task_id])
        assert row["model"] == "stub-model"
        history = await handle.fetch_history()
        assert "stub-secret" not in history.to_json()
        # Replaying must not depend on the worker still having the key or the host.
        monkeypatch.delenv("STUB_API_KEY")
        monkeypatch.delenv("MINION_MODEL_HOSTS")
        await Replayer(
            workflows=[TaskWorkflow], data_converter=DATA_CONVERTER, plugins=[PydanticAIPlugin()]
        ).replay_workflow(history)

    try:
        scenario(body, mode="investigate")
    finally:
        server.shutdown()
    assert settings.load().db_path.exists()
