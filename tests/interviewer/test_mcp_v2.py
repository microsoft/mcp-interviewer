"""Tests for MCP v2 dual-era (2026-07-28 stateless & legacy) support and OAuth 2.1 helpers."""

import asyncio
from urllib.parse import urlsplit

import httpx2
import pytest
from mcp import Client as MCPClient
from mcp.client.auth import OAuthFlowError
from mcp.server import MCPServer
from mcp.shared.auth import OAuthToken

from mcp_interviewer.cli import _parse_server_params
from mcp_interviewer.interviewer import MCPInterviewer
from mcp_interviewer.interviewer.oauth import (
    InMemoryTokenStorage,
    LoopbackOAuthCallbackServer,
    build_oauth_provider,
)
from mcp_interviewer.models import (
    Server,
    ServerScoreCard,
    StdioServerParameters,
    StreamableHttpServerParameters,
)
from mcp_interviewer.reports.full import FullReport


def _build_demo_server() -> MCPServer:
    mcp_server = MCPServer("DemoV2", instructions="Use greet for greetings.")

    @mcp_server.tool()
    def greet(name: str) -> str:
        """Greet a user by name."""
        return f"Hello, {name}!"

    @mcp_server.resource("demo://info")
    def get_info() -> str:
        """Static server info resource."""
        return "demo-info"

    @mcp_server.resource("demo://items/{item_id}")
    def get_item(item_id: str) -> str:
        """Item resource template."""
        return f"item:{item_id}"

    @mcp_server.prompt()
    def welcome(user: str) -> str:
        """Welcome prompt."""
        return f"Welcome {user}!"

    return mcp_server


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_interview_in_memory_mcp_v2_server(mode: str):
    demo_server = _build_demo_server()
    params = StdioServerParameters(command="in-memory-demo", args=[])
    interviewer = MCPInterviewer(client=None, model=None)

    async def _run() -> ServerScoreCard:
        async with MCPClient(demo_server, mode=mode) as mcp_client:
            return await interviewer.interview_connected_client(params, mcp_client)

    scorecard = asyncio.run(_run())

    if mode == "auto":
        assert scorecard.protocol_version == "2026-07-28"
        assert scorecard.initialize_result is None
    else:
        assert scorecard.initialize_result is not None

    assert [t.name for t in scorecard.tools] == ["greet"]
    assert [r.uri for r in scorecard.resources] == ["demo://info"]
    assert [rt.uri_template for rt in scorecard.resource_templates] == [
        "demo://items/{item_id}"
    ]
    assert [p.name for p in scorecard.prompts] == ["welcome"]
    assert scorecard.instructions == "Use greet for greetings."

    report_md = FullReport(scorecard).build()
    assert scorecard.protocol_version in report_md
    assert "greet" in report_md
    assert "Use greet for greetings." in report_md


def test_server_model_backfills_from_legacy_camelcase_json():
    legacy_payload = {
        "parameters": {"connection_type": "stdio", "command": "echo", "args": []},
        "initialize_result": {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {"listChanged": True}},
            "serverInfo": {"name": "legacy-srv", "version": "0.1.0"},
            "instructions": "Legacy instructions",
        },
        "tools": [
            {
                "name": "ping",
                "description": "Ping server",
                "inputSchema": {"type": "object", "properties": {}},
            }
        ],
        "resources": [],
        "resource_templates": [],
        "prompts": [],
    }
    server = Server.model_validate(legacy_payload)
    assert server.protocol_version == "2025-06-18"
    assert server.server_info is not None
    assert server.server_info.name == "legacy-srv"
    assert server.instructions == "Legacy instructions"
    assert server.capabilities.tools is not None
    assert server.capabilities.tools.list_changed is True
    assert server.tools[0].input_schema == {"type": "object", "properties": {}}


def test_oauth_token_storage_and_loopback_callback():
    async def _run():
        storage = InMemoryTokenStorage()
        assert await storage.get_tokens() is None
        token = OAuthToken(access_token="tok-123", token_type="Bearer")
        await storage.set_tokens(token)
        stored = await storage.get_tokens()
        assert stored is not None
        assert stored.access_token == "tok-123"

        server = LoopbackOAuthCallbackServer(port=0)
        await server.start()
        try:
            redirect = server.redirect_uri
            parsed = urlsplit(redirect)
            assert parsed.hostname == "127.0.0.1"
            assert parsed.path == "/callback"

            async with httpx2.AsyncClient() as http:
                wait_task = asyncio.create_task(server.wait_for_code(timeout=5.0))
                resp = await http.get(
                    f"{redirect}?code=abc123&state=xyz&iss=https://auth.example.com"
                )
                assert resp.status_code == 200
                result = await wait_task
                assert result.code == "abc123"
                assert result.state == "xyz"
                assert result.iss == "https://auth.example.com"
        finally:
            await server.close()

        # Verify error query param raises OAuthFlowError
        err_server = LoopbackOAuthCallbackServer(port=0)
        await err_server.start()
        try:
            async with httpx2.AsyncClient() as http:
                wait_task = asyncio.create_task(err_server.wait_for_code(timeout=5.0))
                resp = await http.get(
                    f"{err_server.redirect_uri}?error=access_denied&error_description=User+denied"
                )
                assert resp.status_code == 400
                with pytest.raises(OAuthFlowError, match="access_denied"):
                    await wait_task
        finally:
            await err_server.close()

        # Verify build_oauth_provider wires metadata cleanly
        async with build_oauth_provider(
            "https://mcp.example.com/mcp",
            scope="read:tools",
            open_browser=False,
        ) as provider:
            assert provider.context.server_url == "https://mcp.example.com/mcp"
            assert provider.context.client_metadata.scope == "read:tools"
            assert provider.context.client_metadata.redirect_uris

    asyncio.run(_run())


def test_cli_oauth_flags_validation():
    remote = _parse_server_params(
        "https://mcp.example.com/mcp",
        oauth=True,
        oauth_scope="tools:read",
        oauth_callback_port=8765,
    )
    assert isinstance(remote, StreamableHttpServerParameters)
    assert remote.oauth is True
    assert remote.oauth_scope == "tools:read"
    assert remote.oauth_callback_port == 8765

    with pytest.raises(ValueError, match="--oauth"):
        _parse_server_params("npx server", oauth=True)
