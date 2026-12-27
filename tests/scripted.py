"""A stand-in model. The issue title selects what it does."""

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

TEST = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"


def _respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    output = info.output_tools[0]
    fields = output.parameters_json_schema["properties"]
    prompt = str(messages[0].parts[-1].content)

    def done(**values):
        return ModelResponse(parts=[ToolCallPart(output.name, values)])

    if "files" in fields:
        return done(summary="Fix add", files=["calc.py"], risks=["none"], tests=["test_add"])
    if "findings" in fields:
        return done(summary="add subtracts", findings=["calc.py"], suggested_next_steps=["fix"])
    if any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
        return done(title="Fix add @someone", summary="Fixes #1 by adding", risks=[])
    if "forbidden" in prompt:
        path, content = ".GitHub/workflows/x.yml", "on: push\n"
    else:
        # The first try is wrong, so that a repair happens.
        operator = "+" if "checks failed" in prompt else "*"
        path, content = "calc.py", f"def add(a, b):\n    return a {operator} b\n"
    calls = [ToolCallPart("write_file", {"path": path, "content": content})]
    if path == "calc.py":
        calls.append(ToolCallPart("write_file", {"path": "test_calc.py", "content": TEST}))
    return ModelResponse(parts=calls)


model = FunctionModel(_respond, model_name="scripted")
