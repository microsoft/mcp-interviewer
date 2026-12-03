"""OAuth 2.1 client helper with an ephemeral loopback callback server."""

import asyncio
import logging
import sys
import webbrowser
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

from mcp.client.auth import (
    AuthorizationCodeResult,
    OAuthClientProvider,
    OAuthFlowError,
    TokenStorage,
)
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyUrl

logger = logging.getLogger(__name__)

_CALLBACK_PATH = "/callback"
_SUCCESS_HTML = (
    "<!doctype html><html><body>"
    "<h2>MCP Interviewer authentication complete</h2>"
    "<p>You can close this browser tab and return to the terminal.</p>"
    "</body></html>"
)
_ERROR_HTML = (
    "<!doctype html><html><body>"
    "<h2>MCP Interviewer authentication failed</h2>"
    "<p>Check the terminal output for details.</p>"
    "</body></html>"
)


class InMemoryTokenStorage(TokenStorage):
    """Ephemeral in-memory token storage for a single interview session."""

    def __init__(self) -> None:
        self._tokens: OAuthToken | None = None
        self._client_info: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self._tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self._client_info

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._client_info = client_info


class LoopbackOAuthCallbackServer:
    """Minimal asyncio HTTP server on 127.0.0.1 for OAuth authorization callbacks."""

    def __init__(self, port: int = 0) -> None:
        self._requested_port = port
        self._server: asyncio.AbstractServer | None = None
        self._bound_port: int | None = None
        self._result_future: asyncio.Future[AuthorizationCodeResult] | None = None

    @property
    def redirect_uri(self) -> str:
        if self._bound_port is None:
            raise RuntimeError("Callback server has not been started")
        return f"http://127.0.0.1:{self._bound_port}{_CALLBACK_PATH}"

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._result_future = loop.create_future()
        self._server = await asyncio.start_server(
            self._handle_connection,
            host="127.0.0.1",
            port=self._requested_port,
        )
        sockets = self._server.sockets
        if not sockets:
            raise RuntimeError("Failed to bind OAuth callback server socket")
        self._bound_port = int(sockets[0].getsockname()[1])

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def wait_for_code(self, timeout: float = 300.0) -> AuthorizationCodeResult:
        if self._result_future is None:
            raise RuntimeError("Callback server has not been started")
        return await asyncio.wait_for(self._result_future, timeout=timeout)

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            request_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if not request_line:
                return
            parts = request_line.decode("utf-8", errors="replace").strip().split(" ")
            if len(parts) < 2:
                await self._write_response(writer, 400, "Bad Request", _ERROR_HTML)
                return

            parsed = urlsplit(parts[1])
            if parsed.path != _CALLBACK_PATH:
                await self._write_response(writer, 404, "Not Found", _ERROR_HTML)
                return

            params = parse_qs(parsed.query)
            error = params.get("error", [None])[0]
            if error:
                description = params.get("error_description", [""])[0]
                message = f"OAuth authorization error: {error}" + (
                    f" ({description})" if description else ""
                )
                if self._result_future is not None and not self._result_future.done():
                    self._result_future.set_exception(OAuthFlowError(message))
                await self._write_response(writer, 400, "Bad Request", _ERROR_HTML)
                return

            code = params.get("code", [None])[0]
            if not code:
                await self._write_response(writer, 400, "Bad Request", _ERROR_HTML)
                return

            state = params.get("state", [None])[0]
            iss = params.get("iss", [None])[0]
            if self._result_future is not None and not self._result_future.done():
                self._result_future.set_result(
                    AuthorizationCodeResult(code=code, state=state, iss=iss)
                )
            await self._write_response(writer, 200, "OK", _SUCCESS_HTML)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    @staticmethod
    async def _write_response(
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        body: str,
    ) -> None:
        encoded = body.encode("utf-8")
        response = (
            f"HTTP/1.1 {status} {reason}\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            f"Content-Length: {len(encoded)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii") + encoded
        writer.write(response)
        await writer.drain()


@asynccontextmanager
async def build_oauth_provider(
    server_url: str,
    *,
    scope: str | None = None,
    callback_port: int = 0,
    open_browser: bool = True,
) -> AsyncIterator[OAuthClientProvider]:
    """Create an OAuthClientProvider backed by an ephemeral localhost callback server."""
    callback_server = LoopbackOAuthCallbackServer(port=callback_port)
    await callback_server.start()
    try:
        metadata = OAuthClientMetadata(
            client_name="mcp-interviewer",
            redirect_uris=[AnyUrl(callback_server.redirect_uri)],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope=scope,
        )

        async def _redirect_handler(auth_url: str) -> None:
            print(
                f"\nOpen this URL in your browser to authenticate:\n{auth_url}\n",
                file=sys.stderr,
                flush=True,
            )
            if open_browser:
                try:
                    webbrowser.open(auth_url)
                except Exception as exc:
                    logger.debug(f"Could not auto-open browser for OAuth URL: {exc}")

        provider = OAuthClientProvider(
            server_url=server_url,
            client_metadata=metadata,
            storage=InMemoryTokenStorage(),
            redirect_handler=_redirect_handler,
            callback_handler=callback_server.wait_for_code,
        )
        yield provider
    finally:
        await callback_server.close()
