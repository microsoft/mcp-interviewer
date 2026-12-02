"""Tests for fetching prompts with generated kwargs."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from mcp.types import (
    EmbeddedResource,
    GetPromptResult,
    Implementation,
    InitializeResult,
    Prompt,
    PromptArgument,
    PromptMessage,
    ServerCapabilities,
    TextContent,
    TextResourceContents,
)
from pydantic import AnyUrl

from mcp_interviewer.interviewer.prompt_fetching import fetch_prompts
from mcp_interviewer.models import (
    PromptArgumentsCall,
    PromptArgumentsPlan,
    Server,
    ServerScoreCard,
    StdioServerParameters,
)
from mcp_interviewer.reports.server.prompts import PromptsReport


def _make_server(prompts: list[Prompt] | None = None) -> Server:
    return Server(
        parameters=StdioServerParameters(command="echo", args=[]),
        initialize_result=InitializeResult(
            protocolVersion="2025-06-18",
            capabilities=ServerCapabilities(),
            serverInfo=Implementation(name="test-server", version="1.0.0"),
        ),
        tools=[],
        resources=[],
        resource_templates=[],
        prompts=prompts or [],
    )


def test_fetch_prompts_without_arguments_skips_llm():
    prompt_def = Prompt(name="welcome", description="Show welcome message")
    server = _make_server(prompts=[prompt_def])

    session = AsyncMock()
    session.get_prompt.return_value = GetPromptResult(
        description="Welcome prompt",
        messages=[
            PromptMessage(
                role="user",
                content=TextContent(type="text", text="Hello! How can I help?"),
            )
        ],
    )

    with patch(
        "mcp_interviewer.prompts.generate_prompt_arguments", new_callable=AsyncMock
    ) as mock_gen:
        fetched = asyncio.run(fetch_prompts(None, None, session, server))

    mock_gen.assert_not_awaited()
    session.get_prompt.assert_awaited_once_with("welcome", arguments=None)
    assert len(fetched) == 1
    assert fetched[0].name == "welcome"
    assert fetched[0].arguments == {}
    assert fetched[0].result is not None
    assert fetched[0].exception is None


def test_fetch_prompts_with_generated_arguments_and_errors():
    review_prompt = Prompt(
        name="code-review",
        description="Review a code snippet",
        arguments=[
            PromptArgument(name="language", description="Language", required=True),
            PromptArgument(name="code", description="Code snippet", required=True),
        ],
    )
    failing_prompt = Prompt(
        name="broken",
        description="Broken prompt",
        arguments=[PromptArgument(name="topic", required=True)],
    )
    server = _make_server(prompts=[review_prompt, failing_prompt])

    plan = PromptArgumentsPlan(
        prompts=[
            PromptArgumentsCall(
                prompt_name="code-review",
                arguments={"language": "python", "code": "print('hi')"},
            ),
            PromptArgumentsCall(
                prompt_name="broken",
                arguments={"topic": "testing"},
            ),
        ]
    )

    session = AsyncMock()
    session.get_prompt.side_effect = [
        GetPromptResult(
            messages=[
                PromptMessage(
                    role="user",
                    content=TextContent(
                        type="text", text="Please review this python code."
                    ),
                )
            ]
        ),
        RuntimeError("Unknown topic"),
    ]

    with patch(
        "mcp_interviewer.prompts.generate_prompt_arguments",
        new_callable=AsyncMock,
        return_value=plan,
    ) as mock_gen:
        fetched = asyncio.run(fetch_prompts(MagicMock(), "gpt-4o", session, server))

    mock_gen.assert_awaited_once()
    assert session.get_prompt.await_count == 2
    assert fetched[0].name == "code-review"
    assert fetched[0].arguments == {"language": "python", "code": "print('hi')"}
    assert fetched[0].result is not None
    assert fetched[0].exception is None
    assert fetched[1].name == "broken"
    assert fetched[1].arguments == {"topic": "testing"}
    assert fetched[1].result is None
    assert fetched[1].exception == "Unknown topic"


def test_fetch_prompts_handles_argument_generation_failure():
    static_prompt = Prompt(name="help", description="Static help prompt")
    param_prompt = Prompt(
        name="summarize",
        description="Summarize text",
        arguments=[PromptArgument(name="text", required=True)],
    )
    server = _make_server(prompts=[static_prompt, param_prompt])

    session = AsyncMock()
    session.get_prompt.return_value = GetPromptResult(
        messages=[
            PromptMessage(
                role="assistant",
                content=TextContent(type="text", text="Usage instructions."),
            )
        ]
    )

    with patch(
        "mcp_interviewer.prompts.generate_prompt_arguments",
        new_callable=AsyncMock,
        side_effect=RuntimeError("LLM unavailable"),
    ):
        fetched = asyncio.run(fetch_prompts(MagicMock(), "gpt-4o", session, server))

    session.get_prompt.assert_awaited_once_with("help", arguments=None)
    assert len(fetched) == 2
    assert fetched[0].result is not None
    assert fetched[1].result is None
    assert (
        fetched[1].exception == "Failed to generate prompt arguments: LLM unavailable"
    )


def test_prompts_report_renders_fetched_content_and_errors():
    ok_prompt = Prompt(
        name="explain",
        description="Explain a concept",
        arguments=[PromptArgument(name="concept", required=True)],
    )
    err_prompt = Prompt(name="broken", description="Broken prompt")
    server = _make_server(prompts=[ok_prompt, err_prompt])

    session = AsyncMock()
    session.get_prompt.side_effect = [
        GetPromptResult(
            description="Rendered explanation prompt",
            messages=[
                PromptMessage(
                    role="user",
                    content=TextContent(type="text", text="Explain MCP prompts."),
                ),
                PromptMessage(
                    role="assistant",
                    content=EmbeddedResource(
                        type="resource",
                        resource=TextResourceContents(
                            uri=AnyUrl("docs://mcp/prompts.md"),
                            mimeType="text/markdown",
                            text="# MCP Prompts",
                        ),
                    ),
                ),
            ],
        ),
        RuntimeError("Prompt rendering failed"),
    ]

    plan = PromptArgumentsPlan(
        prompts=[
            PromptArgumentsCall(
                prompt_name="explain",
                arguments={"concept": "MCP prompts"},
            )
        ]
    )

    with patch(
        "mcp_interviewer.prompts.generate_prompt_arguments",
        new_callable=AsyncMock,
        return_value=plan,
    ):
        fetched = asyncio.run(fetch_prompts(MagicMock(), "gpt-4o", session, server))

    scorecard = ServerScoreCard(
        **server.model_dump(),
        model="gpt-4o",
        tool_scorecards=[],
        functional_test_scorecard=None,
        fetched_prompts=fetched,
    )

    report = PromptsReport(scorecard).build()
    assert "**Generated Arguments (🤖):**" in report
    assert '"concept": "MCP prompts"' in report
    assert "**Fetched Prompt:** ✅" in report
    assert "**Returned Description:** Rendered explanation prompt" in report
    assert "**Message 1 (`user`):**" in report
    assert "Explain MCP prompts." in report
    assert "**Message 2 (`assistant`):**" in report
    assert "[Embedded Resource: docs://mcp/prompts.md]" in report
    assert "**Fetch Error:** ❌" in report
    assert "Prompt rendering failed" in report
