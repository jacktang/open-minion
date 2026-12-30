"""A stand-in model. The issue title selects what it does."""

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

TEST = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"


def _loaded(messages: list[ModelMessage]) -> str:
    """The instructions of the skills loaded in this run."""
    return "".join(str(getattr(p, "content", "")) for m in messages for p in m.parts)


def _respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    output = info.output_tools[0]
    fields = output.parameters_json_schema["properties"]
    prompt = str(messages[0].parts[-1].content)

    def done(**values):
        return ModelResponse(parts=[ToolCallPart(output.name, values)])

    if "files" in fields:
        return done(summary="Fix add", files=["calc.py"], risks=["none"], tests=["test_add"])
    if "findings" in fields and "suggested_next_steps" not in fields:
        # Without a verdict nothing counts as fixed.
        resolved = [0] if "# checked" in prompt and "noverdict" not in prompt else []
        return done(findings=_review(prompt), resolved=resolved)
    if "findings" in fields:
        return done(summary="add subtracts", findings=["calc.py"], suggested_next_steps=["fix"])
    returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
    if any(p.tool_name != "load_capability" for p in returns):
        return done(title="Fix add @someone", summary="Fixes #1 by adding", risks=[])
    if "Write only test files" in (info.instructions or ""):
        return _tests(prompt)
    if "Reviewers commented" in prompt:
        assert "please document" in prompt and "evil" not in prompt
        if "nochange" in prompt:
            return done(title="x", summary="Nothing to do", risks=[])
        operator = "*" if "breakit" in prompt else "+"
        text = f"def add(a, b):\n    return a {operator} b  # documented\n"
        return ModelResponse(
            parts=[ToolCallPart("write_file", {"path": "calc.py", "content": text})]
        )
    if "A reviewer found these problems" in prompt:
        # "badfix" breaks the checks, and keeps breaking them on every auto-fix.
        operator = "*" if "badfix" in prompt else "+"
        text = f"def add(a, b):\n    return a {operator} b  # checked\n"
        return ModelResponse(
            parts=[ToolCallPart("write_file", {"path": "calc.py", "content": text})]
        )
    if "badfix" in prompt and "# checked" in prompt:
        return done(title="x", summary="x", risks=[])
    if "forbidden" in prompt:
        path, content = ".GitHub/workflows/x.yml", "on: push\n"
    else:
        # The first try is wrong, so that an auto-fix happens.
        operator = "+" if "checks failed" in prompt else "*"
        path, content = "calc.py", f"def add(a, b):\n    return a {operator} b\n"
    calls = [ToolCallPart("write_file", {"path": path, "content": content})]
    if path == "calc.py":
        calls.append(ToolCallPart("write_file", {"path": "test_calc.py", "content": TEST}))
    return ModelResponse(parts=calls)


def _finding(path, line, severity, title):
    return {"path": path, "line": line, "severity": severity, "title": title, "detail": "Fix @you"}


def _review(prompt: str) -> list[dict]:
    if "only breaks of these rules" in prompt:
        return [_finding("test_calc.py", 4, "low", "Name the numbers")]
    found = [_finding("calc.py", 99, "high", "Not a changed line")]
    if "# checked" not in prompt:
        found.append(_finding("calc.py", 2, "high", "Unchecked add"))
    return found


def _tests(prompt: str) -> ModelResponse:
    path, expected = "tests/test_more.py", 2
    if "badtest" in prompt:
        expected = 99
    if "sneaky" in prompt:
        path = "calc.py"
    text = (
        "import sys\n\nsys.path.insert(0, '.')\nfrom calc import add\n\n\n"
        f"def test_more():\n    assert add(1, 1) == {expected}\n"
    )
    write = ToolCallPart("write_file", {"path": path, "content": text})
    if "/" in path:
        folder = ToolCallPart("create_directory", {"path": "tests"})
        return ModelResponse(parts=[folder, write])
    return ModelResponse(parts=[write])


def _recording(messages, info):
    seen.append((info.instructions or "", _loaded(messages)))
    if load and f"- {load}:" in (info.instructions or "") and f"# Skill: {load}" not in seen[-1][1]:
        return ModelResponse(parts=[ToolCallPart("load_capability", {"id": load})])
    return _respond(messages, info)


seen: list[tuple[str, str]] = []  # (instructions, all message text) of every request
load = ""  # a skill the model loads before it does anything else


model = FunctionModel(_recording, model_name="scripted")
