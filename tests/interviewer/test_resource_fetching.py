"""Tests for fetching resources and resource templates."""

import asyncio
from unittest.mock import AsyncMock, patch

from mcp.types import (
    Implementation,
    InitializeResult,
    ReadResourceResult,
    Resource,
    ResourceTemplate,
    ServerCapabilities,
    TextResourceContents,
)
from pydantic import AnyUrl

from mcp_interviewer.interviewer.resource_fetching import (
    expand_uri_template,
    extract_template_variables,
    fetch_resource_templates,
    fetch_resources,
)
from mcp_interviewer.models import (
    ResourceTemplateArguments,
    ResourceTemplateArgumentsPlan,
    Server,
    ServerScoreCard,
    StdioServerParameters,
)
from mcp_interviewer.reports.server.resource_templates import ResourceTemplatesReport
from mcp_interviewer.reports.server.resources import ResourcesReport


def _make_server(
    resources: list[Resource] | None = None,
    resource_templates: list[ResourceTemplate] | None = None,
) -> Server:
    return Server(
        parameters=StdioServerParameters(command="echo", args=[]),
        initialize_result=InitializeResult(
            protocolVersion="2025-06-18",
            capabilities=ServerCapabilities(),
            serverInfo=Implementation(name="test-server", version="1.0.0"),
        ),
        tools=[],
        resources=resources or [],
        resource_templates=resource_templates or [],
        prompts=[],
    )


def test_extract_and_expand_uri_templates():
    assert extract_template_variables("file:///docs/{category}/{name}") == [
        "category",
        "name",
    ]
    assert (
        expand_uri_template(
            "file:///docs/{category}/{name}",
            {"category": "guides", "name": "getting started.md"},
        )
        == "file:///docs/guides/getting%20started.md"
    )
    assert (
        expand_uri_template(
            "docs://{+path}{?format,limit}",
            {"path": "a/b/c.md", "format": "raw"},
        )
        == "docs://a/b/c.md?format=raw"
    )
    assert (
        expand_uri_template(
            "items://list{/section,id}",
            {"section": "books", "id": 7},
        )
        == "items://list/books/7"
    )


def test_fetch_resources_success_and_error():
    uri_ok = AnyUrl("file:///readme.md")
    uri_bad = AnyUrl("file:///secret.md")
    resources = [
        Resource(name="readme", uri=uri_ok, mimeType="text/markdown"),
        Resource(name="secret", uri=uri_bad, mimeType="text/plain"),
    ]
    session = AsyncMock()
    session.read_resource.side_effect = [
        ReadResourceResult(
            contents=[
                TextResourceContents(
                    uri=uri_ok, mimeType="text/markdown", text="# Welcome"
                )
            ]
        ),
        RuntimeError("Permission denied"),
    ]

    fetched = asyncio.run(fetch_resources(session, resources))

    assert len(fetched) == 2
    assert fetched[0].uri == str(uri_ok)
    assert fetched[0].result is not None
    assert fetched[1].exception == "Permission denied"

    server = _make_server(resources=resources)
    scorecard = ServerScoreCard(
        **server.model_dump(),
        model="gpt-4.1",
        tool_scorecards=[],
        functional_test_scorecard=None,
        fetched_resources=fetched,
    )
    markdown = ResourcesReport(scorecard).build()
    assert "# Welcome" in markdown
    assert "Permission denied" in markdown


def test_fetch_resource_templates_uses_llm_for_parameterized_only():
    static_tpl = ResourceTemplate(
        name="health", uriTemplate="status://health", description="Static template"
    )
    param_tpl = ResourceTemplate(
        name="user_doc",
        uriTemplate="users://{user_id}/profile",
        description="User profile",
    )
    server = _make_server(resource_templates=[static_tpl, param_tpl])

    session = AsyncMock()
    session.read_resource.side_effect = [
        ReadResourceResult(
            contents=[TextResourceContents(uri=AnyUrl("status://health"), text="ok")]
        ),
        ReadResourceResult(
            contents=[
                TextResourceContents(
                    uri=AnyUrl("users://alice/profile"), text='{"name": "Alice"}'
                )
            ]
        ),
    ]

    plan = ResourceTemplateArgumentsPlan(
        templates=[
            ResourceTemplateArguments(
                uri_template="users://{user_id}/profile",
                arguments={"user_id": "alice"},
            )
        ]
    )

    with patch(
        "mcp_interviewer.interviewer.resource_fetching.prompts.generate_resource_template_arguments",
        new=AsyncMock(return_value=plan),
    ) as mock_gen:
        fetched = asyncio.run(
            fetch_resource_templates(AsyncMock(), "gpt-4.1", session, server)
        )

    mock_gen.assert_awaited_once()
    assert mock_gen.await_args is not None
    assert mock_gen.await_args.args[3] == [param_tpl]
    assert len(fetched) == 2
    assert fetched[0].uri == "status://health"
    assert fetched[0].result is not None
    assert fetched[1].uri == "users://alice/profile"
    assert fetched[1].arguments == {"user_id": "alice"}
    assert fetched[1].result is not None

    scorecard = ServerScoreCard(
        **server.model_dump(),
        model="gpt-4.1",
        tool_scorecards=[],
        functional_test_scorecard=None,
        fetched_resource_templates=fetched,
    )
    markdown = ResourceTemplatesReport(scorecard).build()
    assert "users://alice/profile" in markdown
    assert '"user_id": "alice"' in markdown
    assert '{"name": "Alice"}' in markdown


def test_fetch_resource_templates_handles_generation_failure():
    param_tpl = ResourceTemplate(name="doc", uriTemplate="docs://{slug}")
    server = _make_server(resource_templates=[param_tpl])
    session = AsyncMock()

    with patch(
        "mcp_interviewer.interviewer.resource_fetching.prompts.generate_resource_template_arguments",
        new=AsyncMock(side_effect=RuntimeError("LLM quota exceeded")),
    ):
        fetched = asyncio.run(
            fetch_resource_templates(AsyncMock(), "gpt-4.1", session, server)
        )

    session.read_resource.assert_not_awaited()
    assert len(fetched) == 1
    assert fetched[0].result is None
    assert fetched[0].exception is not None
    assert "LLM quota exceeded" in fetched[0].exception
