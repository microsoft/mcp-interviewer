"""Tests for fetching linked resources from CallToolResult during test execution."""

import asyncio
from unittest.mock import AsyncMock

from mcp.types import (
    BlobResourceContents,
    CallToolResult,
    EmbeddedResource,
    Implementation,
    InitializeResult,
    ReadResourceResult,
    ResourceLink,
    ServerCapabilities,
    TextContent,
    TextResourceContents,
)
from pydantic import AnyUrl

from mcp_interviewer.interviewer.callbacks import create_request_counters
from mcp_interviewer.interviewer.test_execution import execute_functional_test_step
from mcp_interviewer.interviewer.test_judging import judge_functional_test_step
from mcp_interviewer.models import (
    FunctionalTestStep,
    ServerScoreCard,
    StdioServerParameters,
)
from mcp_interviewer.reports.functional_test.test_step import TestStepReport


def _make_step() -> FunctionalTestStep:
    return FunctionalTestStep(
        justification="Verify linked resources are fetched",
        expected_output="Returns a resource link",
        tool_name="get_report",
        tool_arguments={"id": "42"},
    )


def _make_scorecard() -> ServerScoreCard:
    return ServerScoreCard(
        parameters=StdioServerParameters(command="echo", args=[]),
        initialize_result=InitializeResult(
            protocolVersion="2025-06-18",
            capabilities=ServerCapabilities(),
            serverInfo=Implementation(name="test-server", version="1.0.0"),
        ),
        tools=[],
        resources=[],
        resource_templates=[],
        prompts=[],
        model="gpt-4.1",
        tool_scorecards=[],
        functional_test_scorecard=None,
    )


def test_fetches_resource_links_and_deduplicates():
    session = AsyncMock()
    uri_a = AnyUrl("file:///reports/a.txt")
    uri_b = AnyUrl("file:///reports/b.bin")
    session.call_tool.return_value = CallToolResult(
        content=[
            TextContent(type="text", text="See attached resources"),
            ResourceLink(type="resource_link", name="a", uri=uri_a),
            ResourceLink(type="resource_link", name="a-dup", uri=uri_a),
            ResourceLink(type="resource_link", name="b", uri=uri_b),
        ]
    )
    session.read_resource.side_effect = [
        ReadResourceResult(
            contents=[
                TextResourceContents(
                    uri=uri_a, mimeType="text/plain", text="Report A contents"
                )
            ]
        ),
        ReadResourceResult(
            contents=[
                BlobResourceContents(
                    uri=uri_b, mimeType="application/octet-stream", blob="YWJj"
                )
            ]
        ),
    ]

    output = asyncio.run(
        execute_functional_test_step(session, _make_step(), create_request_counters())
    )

    assert session.read_resource.await_count == 2
    assert len(output.fetched_resources) == 2
    assert output.fetched_resources[0].uri == str(uri_a)
    assert output.fetched_resources[0].result is not None
    assert output.fetched_resources[0].exception is None
    assert output.fetched_resources[1].uri == str(uri_b)
    assert output.fetched_resources[1].result is not None


def test_handles_resource_fetch_exception_gracefully():
    session = AsyncMock()
    uri_bad = AnyUrl("file:///missing.txt")
    uri_ok = AnyUrl("file:///ok.txt")
    session.call_tool.return_value = CallToolResult(
        content=[
            ResourceLink(type="resource_link", name="bad", uri=uri_bad),
            ResourceLink(type="resource_link", name="ok", uri=uri_ok),
        ]
    )
    session.read_resource.side_effect = [
        RuntimeError("Resource not found"),
        ReadResourceResult(
            contents=[TextResourceContents(uri=uri_ok, text="Found it")]
        ),
    ]

    output = asyncio.run(
        execute_functional_test_step(session, _make_step(), create_request_counters())
    )

    assert len(output.fetched_resources) == 2
    assert output.fetched_resources[0].result is None
    assert output.fetched_resources[0].exception == "Resource not found"
    assert output.fetched_resources[1].result is not None
    assert output.fetched_resources[1].exception is None


def test_does_not_fetch_inline_embedded_resources():
    session = AsyncMock()
    session.call_tool.return_value = CallToolResult(
        content=[
            EmbeddedResource(
                type="resource",
                resource=TextResourceContents(
                    uri=AnyUrl("file:///inline.txt"), text="already inline"
                ),
            )
        ]
    )

    output = asyncio.run(
        execute_functional_test_step(session, _make_step(), create_request_counters())
    )

    session.read_resource.assert_not_awaited()
    assert output.fetched_resources == []


def test_fetched_resources_preserved_and_rendered_in_report():
    session = AsyncMock()
    uri_ok = AnyUrl("file:///ok.txt")
    uri_err = AnyUrl("file:///err.txt")
    session.call_tool.return_value = CallToolResult(
        content=[
            ResourceLink(type="resource_link", name="ok", uri=uri_ok),
            ResourceLink(type="resource_link", name="err", uri=uri_err),
        ]
    )
    session.read_resource.side_effect = [
        ReadResourceResult(
            contents=[
                TextResourceContents(
                    uri=uri_ok, mimeType="text/plain", text="Hello resource"
                )
            ]
        ),
        RuntimeError("Access denied"),
    ]

    step = _make_step()
    output = asyncio.run(
        execute_functional_test_step(session, step, create_request_counters())
    )
    step_scorecard = asyncio.run(
        judge_functional_test_step(
            client=AsyncMock(),
            model="gpt-4.1",
            step=step,
            output=output,
            should_judge=False,
        )
    )

    assert len(step_scorecard.fetched_resources) == 2

    markdown = TestStepReport(
        _make_scorecard(), step_scorecard, 0, include_evaluations=False
    ).build()

    assert "**Fetched Resources (2):**" in markdown
    assert "Hello resource" in markdown
    assert "Access denied" in markdown
