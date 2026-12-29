"""What an agent can do: file tools on its task's checkout, and nothing else.

Never add `Shell` or `Coder`: the workspace is a directory on the worker, which holds the
credentials and must not run repository code.
"""

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from pydantic_ai.capabilities import AbstractCapability, ResolveModelId
from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness.compaction import ClearToolResults
from pydantic_ai_harness.file_system import FileSystem
from pydantic_ai_harness.skills import Skills
from pydantic_ai_harness.temporal import TemporalDurability
from temporalio.common import RetryPolicy
from temporalio.workflow import ActivityConfig

from .. import settings
from .llm import build_model

SETTINGS = settings.load()


READ_TOOLS = ["read_file", "list_directory", "search_files", "find_files"]


WRITE_TOOLS = [*READ_TOOLS, "write_file", "edit_file", "create_directory"]


PROTECTED = [
    "**/.git",
    "**/.github",
    "**/.minion",
    "**/.env",
    "**/.env.*",
    "*.pem",
    "*.key",
]


@dataclass
class TaskCheckout(AbstractCapability):
    """Gives a run the checkout of its task, and nothing outside `base`."""

    base: str = ""
    id: str | None = "task_checkout"

    def get_workspace(self, ctx, *, ref):
        if ref is None or ref.provider != "local":
            return None
        if Path(self.base).resolve() not in Path(ref.id).resolve().parents:
            return None
        return LocalWorkspaceBackend(ref.id)


def team_skills(directory: str, names: list[str]) -> list[AbstractCapability]:
    """The `name/SKILL.md` skills one agent run may load, read from its checkout.

    The files are those of the base commit: no agent can write under `.minion/`.
    """
    return [Skills(directory, include=names, missing_directories="error")] if names else []


def capabilities(tools: list[str]):
    return [
        ResolveModelId(lambda ctx, model_id: build_model(model_id)),
        TaskCheckout(base=str(SETTINGS.checkouts)),
        FileSystem(tools=tools, read_only_patterns=PROTECTED, max_read_chars=30_000),
        # Keeps each model call, and so the workflow history, from growing without bound.
        ClearToolResults(keep_pairs=8, clear_tool_inputs=True),
        TemporalDurability(
            model_activity_config=ActivityConfig(
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=RetryPolicy(maximum_attempts=4),
            )
        ),
    ]
