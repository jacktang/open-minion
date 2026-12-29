"""Builds and prices the models the agents run on."""

import importlib
import os
from decimal import Decimal

from pydantic_ai.exceptions import UserError
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.openai import OpenAIProvider
from temporalio import workflow

from ..factory import model_rules
from ..schema import Price


def default_model(spec: str):
    """`provider:name`, or `function:module:attribute` for a scripted model."""
    if spec.startswith("function:"):
        _, module, attribute = spec.split(":")
        return getattr(importlib.import_module(module), attribute)
    return spec


class Priced(WrapperModel):
    """Prices a model from the repository's `price`, so the cost limit can be enforced."""

    def __init__(self, wrapped: Model, price: Price):
        super().__init__(wrapped)
        self.price = price

    async def request(self, messages, model_settings, model_request_parameters) -> ModelResponse:
        response = await super().request(messages, model_settings, model_request_parameters)
        used = response.usage
        cost = used.input_tokens * self.price.input + used.output_tokens * self.price.output
        response.usage.cost = Decimal(str(cost)) / 1_000_000
        return response


def build_model(model_id: str) -> Model | None:
    """A repository's model, built on the worker. The key is read here and goes nowhere else.

    Workflow code also asks for the model. It only needs the model's shape, and must not depend
    on the environment, which may differ when the history is replayed.
    """
    if not model_id.startswith(model_rules.PREFIX):
        return None
    definition = model_rules.decode(model_id)
    replayable = workflow.in_workflow()
    if not replayable and (problem := model_rules.problem(definition)):
        raise UserError(problem)
    url = model_rules.base_url(definition)
    # Never None: the clients would then send a key of their own choosing to this host.
    key = "no-key"
    if definition.key_env and not replayable:
        key = os.environ[definition.key_env]
    name = definition.model
    if definition.api == "anthropic":
        model = AnthropicModel(name, provider=AnthropicProvider(api_key=key, base_url=url))
    elif url == model_rules.OFFICIAL["openai"]:
        model = OpenAIResponsesModel(name, provider=OpenAIProvider(api_key=key, base_url=url))
    elif model_rules.host(url) == "api.deepseek.com" and definition.api == "openai":
        model = OpenAIChatModel(name, provider=DeepSeekProvider(api_key=key))
    else:
        model = OpenAIChatModel(name, provider=OpenAIProvider(api_key=key, base_url=url))
    return Priced(model, definition.price) if definition.price else model
