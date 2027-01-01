"""The worker process: the workflow and its activities."""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

import logfire
from pydantic_ai_harness.temporal import PydanticAIPlugin
from temporalio.client import Client
from temporalio.worker import Worker

from .. import settings
from . import activities
from .codec import DATA_CONVERTER
from .workflows import AddressWorkflow, ApprovalWorkflow, MainWorkflow, TaskWorkflow


def configure_telemetry() -> None:
    logfire.configure(send_to_logfire="if-token-present", console=False)
    logfire.instrument_pydantic_ai(include_content=False)


async def connect(config: settings.Settings) -> Client:
    return await Client.connect(
        config.temporal_address,
        namespace=config.temporal_namespace,
        data_converter=DATA_CONVERTER,
        plugins=[PydanticAIPlugin()],
    )


def build_worker(client: Client, config: settings.Settings, executor) -> Worker:
    return Worker(
        client,
        task_queue=config.task_queue,
        workflows=[TaskWorkflow, AddressWorkflow, ApprovalWorkflow, MainWorkflow],
        activities=activities.ALL,
        activity_executor=executor,
    )


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    config = settings.load()
    config.checkouts.mkdir(parents=True, exist_ok=True)
    configure_telemetry()
    client = await connect(config)
    with ThreadPoolExecutor(max_workers=8) as executor:
        async with build_worker(client, config, executor):
            logging.info("worker ready on task queue %s", config.task_queue)
            await asyncio.Event().wait()
