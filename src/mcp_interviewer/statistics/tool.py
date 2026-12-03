import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Generator, Sequence
from typing import cast

import tiktoken
from mcp.types import Tool
from openai.types.chat import ChatCompletionToolParam

from .base import CompositeStatistic, ServerScoreCard, Statistic, StatisticValue

logger = logging.getLogger(__name__)

_MODERN_O200K_MODELS = {
    "gpt-4o",
    "gpt-4o-mini",
    "gpt-4.1",
    "gpt-4.1-mini",
    "gpt-4.1-nano",
    "gpt-5",
    "gpt-5-mini",
    "gpt-5-nano",
    "o1",
    "o3",
    "o3-mini",
    "o4-mini",
}


def get_o200k_encoding() -> tiktoken.Encoding:
    """Return the modern OpenAI o200k_base tiktoken encoding."""
    return tiktoken.get_encoding("o200k_base")


def num_tokens_for_tool(
    tool: ChatCompletionToolParam, model: str = "gpt-5-mini"
) -> int:
    """Estimate token count for a single OpenAI-format tool definition."""
    if model in ["gpt-3.5-turbo", "gpt-4"]:
        func_init = 10
        prop_init = 3
        prop_key = 3
        enum_init = -3
        enum_item = 3
        func_end = 12
        encoding = tiktoken.encoding_for_model(model)
    else:
        if model not in _MODERN_O200K_MODELS:
            logger.debug(
                f"Unrecognized model {model}, defaulting to o200k_base tokenizer settings."
            )
        func_init = 7
        prop_init = 3
        prop_key = 3
        enum_init = -3
        enum_item = 3
        func_end = 12
        try:
            encoding = tiktoken.encoding_for_model(model)
        except KeyError:
            encoding = get_o200k_encoding()

    func_token_count = func_init
    function = tool["function"]
    f_name = function["name"]
    f_desc = function.get("description", "") or ""
    if f_desc.endswith("."):
        f_desc = f_desc[:-1]
    line = f_name + ":" + f_desc
    func_token_count += len(encoding.encode(line))

    properties: dict = {}
    function_parameters = function.get("parameters")
    if function_parameters is not None and "properties" in function_parameters:
        raw_props = function_parameters["properties"]
        if isinstance(raw_props, dict):
            properties = cast(dict, raw_props)

    if len(properties) > 0:
        func_token_count += prop_init
        for key, prop_schema in properties.items():
            func_token_count += prop_key
            if not isinstance(prop_schema, dict):
                func_token_count += len(encoding.encode(f"{key}:{prop_schema}"))
                continue
            p_type = str(prop_schema.get("type", ""))
            p_desc = str(prop_schema.get("description", "") or "")

            enum_values = prop_schema.get("enum")
            if isinstance(enum_values, list):
                func_token_count += enum_init
                for item in enum_values:
                    func_token_count += enum_item
                    func_token_count += len(encoding.encode(str(item)))
            if p_desc.endswith("."):
                p_desc = p_desc[:-1]
            line = f"{key}:{p_type}:{p_desc}"
            func_token_count += len(encoding.encode(line))
    func_token_count += func_end

    return func_token_count


def count_tool_definition_tokens(tool: Tool) -> int:
    """Count exact o200k_base tokens for a tool's full serialized definition (including nested schemas)."""
    encoding = get_o200k_encoding()
    payload = {
        "name": tool.name,
        "title": tool.title,
        "description": tool.description or "",
        "inputSchema": tool.input_schema,
        "outputSchema": tool.output_schema,
    }
    serialized = json.dumps(
        {k: v for k, v in payload.items() if v is not None},
        separators=(",", ":"),
    )
    return len(encoding.encode(serialized))


def compute_server_context_budget_tokens(
    tools: Sequence[Tool],
    instructions: str | None = None,
) -> int:
    """Compute total upfront context-window tokens consumed by server tool definitions and instructions."""
    encoding = get_o200k_encoding()
    total = sum(count_tool_definition_tokens(tool) for tool in tools)
    if instructions:
        total += len(encoding.encode(instructions))
    return total


class ServerToolContextTokenCount(Statistic):
    """Total upfront context tokens consumed by all tool definitions and server instructions."""

    def compute(self, server: ServerScoreCard) -> Generator[StatisticValue, None, None]:
        yield StatisticValue(
            self,
            compute_server_context_budget_tokens(server.tools, server.instructions),
        )


class ToolStatistic(Statistic, ABC):
    @abstractmethod
    def compute_tool(self, tool: Tool) -> Generator[StatisticValue, None, None]: ...

    def compute(self, server: ServerScoreCard) -> Generator[StatisticValue, None, None]:
        for tool in server.tools:
            yield from self.compute_tool(tool)


class ToolInputSchemaTokenCount(ToolStatistic):
    def compute_tool(self, tool: Tool) -> Generator[StatisticValue, None, None]:
        yield StatisticValue(self, count_tool_definition_tokens(tool))


class ToolInputSchemaTotalParametersCount(ToolStatistic):
    def compute_tool(self, tool: Tool) -> Generator[StatisticValue, None, None]:
        yield StatisticValue(self, len(tool.input_schema.get("properties", {})))


class ToolInputSchemaRequiredParametersCount(ToolStatistic):
    def compute_tool(self, tool: Tool) -> Generator[StatisticValue, None, None]:
        yield StatisticValue(self, len(tool.input_schema.get("required", [])))


class ToolInputSchemaOptionalParametersCount(ToolStatistic):
    def compute_tool(self, tool: Tool) -> Generator[StatisticValue, None, None]:
        yield StatisticValue(
            self,
            len(tool.input_schema.get("properties", {}))
            - len(tool.input_schema.get("required", [])),
        )


class ToolInputSchemaMaxDepthCount(ToolStatistic):
    def compute_tool(self, tool: Tool) -> Generator[StatisticValue, None, None]:
        def get_max_depth(o, depth=0):
            max_depth = depth
            if isinstance(o, (list, tuple)):  # noqa: UP038
                for item in o:
                    max_depth = max(get_max_depth(item, depth + 1), max_depth)
            elif isinstance(o, dict):
                for value in o.values():
                    max_depth = max(get_max_depth(value, depth + 1), max_depth)
            return max_depth

        yield StatisticValue(
            self, get_max_depth(tool.input_schema.get("properties", {}))
        )


class AllToolStatistics(CompositeStatistic):
    def __init__(self) -> None:
        super().__init__(
            ToolInputSchemaTokenCount(),
        )
