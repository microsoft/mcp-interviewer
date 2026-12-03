"""MCP client connection management."""

from contextlib import AsyncExitStack, asynccontextmanager

import httpx2
from mcp import stdio_client
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client

from ..models import ServerParameters
from .oauth import build_oauth_provider


@asynccontextmanager
async def mcp_client(params: ServerParameters):
    """Create an MCP transport based on the server connection type.

    Args:
        params: ServerParameters specifying the connection type and configuration

    Yields:
        Tuple of (read_stream, write_stream) for the MCP client connection
    """
    if params.connection_type == "stdio":
        async with stdio_client(params) as (read, write):
            yield read, write
    elif params.connection_type == "sse":
        async with AsyncExitStack() as stack:
            auth = None
            if params.oauth:
                auth = await stack.enter_async_context(
                    build_oauth_provider(
                        params.url,
                        scope=params.oauth_scope,
                        callback_port=params.oauth_callback_port,
                    )
                )
            read, write = await stack.enter_async_context(
                sse_client(
                    params.url,
                    headers=params.headers,
                    timeout=params.timeout,
                    sse_read_timeout=params.sse_read_timeout,
                    auth=auth,
                )
            )
            yield read, write
    elif params.connection_type == "streamable_http":
        async with AsyncExitStack() as stack:
            auth = None
            if params.oauth:
                auth = await stack.enter_async_context(
                    build_oauth_provider(
                        params.url,
                        scope=params.oauth_scope,
                        callback_port=params.oauth_callback_port,
                    )
                )
            http_client = await stack.enter_async_context(
                httpx2.AsyncClient(
                    headers=params.headers,
                    timeout=httpx2.Timeout(
                        params.timeout, read=params.sse_read_timeout
                    ),
                    auth=auth,
                )
            )
            read, write = await stack.enter_async_context(
                streamable_http_client(
                    params.url,
                    http_client=http_client,
                )
            )
            yield read, write
    else:
        raise ValueError(f"Unknown connection type: {params.connection_type}")
