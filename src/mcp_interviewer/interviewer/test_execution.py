"""Test execution functionality."""

import logging
from collections.abc import Sequence

from mcp import Client as MCPClient
from mcp.types import CallToolResult, ResourceLink, Tool

from ..models import (
    FetchedResource,
    FunctionalTest,
    FunctionalTestOutput,
    FunctionalTestStep,
    FunctionalTestStepOutput,
    OutputSchemaValidationResult,
)
from .output_validation import validate_tool_output_schema
from .tool_safety import check_tool_allowed

logger = logging.getLogger(__name__)


async def fetch_call_tool_resources(
    session: MCPClient,
    result: CallToolResult,
) -> list[FetchedResource]:
    """Fetch resources linked via ResourceLink blocks in a CallToolResult."""
    fetched: list[FetchedResource] = []
    seen_uris: set[str] = set()

    for content in result.content:
        if not isinstance(content, ResourceLink):
            continue

        uri_str = str(content.uri)
        if uri_str in seen_uris:
            continue
        seen_uris.add(uri_str)

        try:
            logger.debug(f"Fetching resource link '{uri_str}' from CallToolResult")
            read_result = await session.read_resource(uri_str)
            fetched.append(FetchedResource(uri=uri_str, result=read_result))
        except Exception as e:
            logger.warning(
                f"Failed to fetch resource link '{uri_str}': {e}", exc_info=True
            )
            fetched.append(FetchedResource(uri=uri_str, exception=str(e)))

    return fetched


async def execute_functional_test_step(
    session: MCPClient,
    step: FunctionalTestStep,
    request_counters: dict[str, int],
    *,
    tool: Tool | None = None,
    read_only: bool = False,
    allow_destructive: bool = False,
) -> FunctionalTestStepOutput:
    """Execute a single step of a functional test.

    Enforces tool annotation safety policy, calls the tool, validates any declared
    outputSchema against structuredContent, fetches ResourceLink blocks, and tracks
    server-initiated MCP request counts.
    """
    if tool is not None:
        allowed, skip_reason = check_tool_allowed(
            tool,
            read_only=read_only,
            allow_destructive=allow_destructive,
        )
        if not allowed:
            logger.info(skip_reason)
            return FunctionalTestStepOutput(
                tool_output=None,
                exception=None,
                skipped=True,
                skip_reason=skip_reason,
            )

    start_sampling_requests = request_counters["sampling"]
    start_elicitation_requests = request_counters["elicitation"]
    start_list_roots_requests = request_counters["list_roots"]
    start_logging_requests = request_counters["logging"]
    exception = None
    fetched_resources: list[FetchedResource] = []
    output_schema_validation: OutputSchemaValidationResult | None = None
    try:
        logger.debug(f"Calling tool '{step.tool_name}'")
        result = await session.call_tool(step.tool_name, step.tool_arguments)
    except Exception as e:
        logger.error(
            f"Failed to execute test step '{step.tool_name}': {e}", exc_info=True
        )
        result = None
        exception = str(e)

    if result is not None:
        if tool is not None:
            output_schema_validation = validate_tool_output_schema(tool, result)
        fetched_resources = await fetch_call_tool_resources(session, result)

    logger.debug(f"Tool output: {result}")
    return FunctionalTestStepOutput(
        tool_output=result,
        exception=exception,
        fetched_resources=fetched_resources,
        output_schema_validation=output_schema_validation,
        sampling_requests=request_counters["sampling"] - start_sampling_requests,
        elicitation_requests=request_counters["elicitation"]
        - start_elicitation_requests,
        list_roots_requests=request_counters["list_roots"] - start_list_roots_requests,
        logging_requests=request_counters["logging"] - start_logging_requests,
    )


async def execute_functional_test(
    session: MCPClient,
    test: FunctionalTest,
    request_counters: dict[str, int],
    *,
    tools: Sequence[Tool] | None = None,
    read_only: bool = False,
    allow_destructive: bool = False,
) -> tuple[FunctionalTestOutput, list[FunctionalTestStepOutput]]:
    """Execute all steps of a functional test sequentially."""
    logger.debug(f"Starting test execution with {len(test.steps)} steps")

    # Reset counters
    request_counters.update(
        {
            "sampling": 0,
            "elicitation": 0,
            "list_roots": 0,
            "logging": 0,
        }
    )

    tool_by_name = {t.name: t for t in tools} if tools else {}
    step_outputs = []
    for i, step in enumerate(test.steps, 1):
        logger.info(f"Step {i}/{len(test.steps)}: {step.tool_name}")
        try:
            output = await execute_functional_test_step(
                session,
                step,
                request_counters,
                tool=tool_by_name.get(step.tool_name),
                read_only=read_only,
                allow_destructive=allow_destructive,
            )
            step_outputs.append(output)
        except Exception as e:
            logger.error(f"Step {i}/{len(test.steps)} failed: {e}")
            raise

    return FunctionalTestOutput(
        sampling_requests=request_counters["sampling"],
        elicitation_requests=request_counters["elicitation"],
        list_roots_requests=request_counters["list_roots"],
        logging_requests=request_counters["logging"],
    ), step_outputs
