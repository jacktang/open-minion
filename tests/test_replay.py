"""Tasks that were running before a change to the workflows must still replay.

The histories were recorded before the workflows moved onto `LoopEngine`.
"""

import asyncio
import gzip
from pathlib import Path

import pytest
from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness.temporal import PydanticAIPlugin
from temporalio.client import WorkflowHistory
from temporalio.worker import Replayer

from minion.agents.capabilities import TaskCheckout
from minion.durable.codec import DATA_CONVERTER
from minion.durable.workflows import AddressWorkflow, TaskWorkflow

HISTORIES = sorted((Path(__file__).parent / "histories").glob("*.json.gz"))


@pytest.mark.parametrize("path", HISTORIES, ids=lambda p: p.name.removesuffix(".json.gz"))
def test_a_recorded_history_replays(path, monkeypatch):
    # The history names a checkout under the recording run's home. Replay reads no files, but an
    # agent run needs its workspace to be accepted.
    def any_checkout(self, ctx, *, ref):
        return LocalWorkspaceBackend(ref.id) if ref else None

    monkeypatch.setattr(TaskCheckout, "get_workspace", any_checkout)
    history = WorkflowHistory.from_json(path.stem, gzip.decompress(path.read_bytes()).decode())
    replayer = Replayer(
        workflows=[TaskWorkflow, AddressWorkflow],
        data_converter=DATA_CONVERTER,
        plugins=[PydanticAIPlugin()],
    )
    asyncio.run(replayer.replay_workflow(history))
