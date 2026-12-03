"""Load MCP server parameters from standard mcp.json configuration files.

Supports both VS Code (`{"servers": {...}}`) and Claude Desktop / Cursor
(`{"mcpServers": {...}}`) configuration schemas.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .models import (
    ServerParameters,
    SseServerParameters,
    StdioServerParameters,
    StreamableHttpServerParameters,
)

_ENV_PLACEHOLDER_RE = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env_placeholders(value: str) -> str:
    """Expand ${env:VAR} placeholders using os.environ."""

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        if var_name not in os.environ:
            raise ValueError(
                f"Environment variable '{var_name}' referenced in mcp.json (${{env:{var_name}}}) is not set."
            )
        return os.environ[var_name]

    return _ENV_PLACEHOLDER_RE.sub(_replace, value)


def _extract_servers_map(raw: Any, config_path: Path) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        raise ValueError(f"Config file '{config_path}' must contain a JSON object.")

    servers = raw.get("servers")
    if servers is None:
        servers = raw.get("mcpServers")

    if not isinstance(servers, dict) or not servers:
        raise ValueError(
            f"Config file '{config_path}' must define a non-empty 'servers' or 'mcpServers' object."
        )

    result: dict[str, dict[str, Any]] = {}
    for name, entry in servers.items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            raise ValueError(
                f"Invalid server entry '{name}' in '{config_path}': expected a JSON object."
            )
        result[name] = entry
    return result


def _parse_kv_overrides(
    items: list[str] | None, *, flag: str, allow_inherit: bool
) -> dict[str, str]:
    parsed: dict[str, str] = {}
    if not items:
        return parsed
    for item in items:
        if "=" in item:
            key, value = item.split("=", 1)
            if not key:
                raise ValueError(f"Invalid {flag} entry (empty key): {item}")
            parsed[key] = value
        elif allow_inherit:
            if item not in os.environ:
                raise ValueError(
                    f"Environment variable '{item}' specified via {flag} is not set in the current environment."
                )
            parsed[item] = os.environ[item]
        else:
            raise ValueError(
                f"{flag} argument does not match expected KEY=VALUE format: {item}"
            )
    return parsed


def load_server_params_from_config(
    config_path: str | Path,
    server_name: str | None = None,
    *,
    extra_headers: list[str] | None = None,
    extra_env: list[str] | None = None,
    cwd_override: str | None = None,
    timeout: int = 5,
    sse_read_timeout: int = 300,
    oauth: bool = False,
    oauth_scope: str | None = None,
    oauth_callback_port: int = 0,
) -> ServerParameters:
    """Resolve a single server entry from an mcp.json file into ServerParameters."""
    path = Path(config_path)
    if not path.is_file():
        raise ValueError(f"Config file not found: {path}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in config file '{path}': {exc}") from exc

    servers = _extract_servers_map(raw, path)
    available = ", ".join(sorted(servers.keys()))

    if server_name is None:
        if len(servers) > 1:
            raise ValueError(
                f"Config file '{path}' defines multiple servers ({available}). Specify one with --server <name>."
            )
        selected_name = next(iter(servers.keys()))
    else:
        if server_name not in servers:
            raise ValueError(
                f"Server '{server_name}' not found in '{path}'. Available servers: {available}"
            )
        selected_name = server_name

    entry = servers[selected_name]
    entry_type = str(entry.get("type", "")).strip().lower()

    if "url" in entry or entry_type in (
        "http",
        "streamable_http",
        "streamable-http",
        "sse",
    ):
        url = entry.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise ValueError(
                f"Remote server '{selected_name}' in '{path}' must specify a valid http(s) 'url'."
            )

        headers: dict[str, str] = {}
        raw_headers = entry.get("headers")
        if raw_headers is not None:
            if not isinstance(raw_headers, dict):
                raise ValueError(
                    f"Server '{selected_name}' field 'headers' must be a JSON object."
                )
            for k, v in raw_headers.items():
                headers[str(k)] = _expand_env_placeholders(str(v))
        headers.update(
            _parse_kv_overrides(extra_headers, flag="--headers", allow_inherit=False)
        )

        if entry_type == "sse":
            return SseServerParameters(
                url=url,
                headers=headers or None,
                timeout=timeout,
                sse_read_timeout=sse_read_timeout,
                oauth=oauth,
                oauth_scope=oauth_scope,
                oauth_callback_port=oauth_callback_port,
            )
        return StreamableHttpServerParameters(
            url=url,
            headers=headers or None,
            timeout=timeout,
            sse_read_timeout=sse_read_timeout,
            oauth=oauth,
            oauth_scope=oauth_scope,
            oauth_callback_port=oauth_callback_port,
        )

    if oauth or oauth_scope is not None or oauth_callback_port != 0:
        raise ValueError(
            "--oauth options are only supported for remote HTTP/HTTPS MCP servers."
        )

    command = entry.get("command")
    if not isinstance(command, str) or not command.strip():
        raise ValueError(
            f"Stdio server '{selected_name}' in '{path}' must specify a non-empty 'command'."
        )

    raw_args = entry.get("args", [])
    if not isinstance(raw_args, list):
        raise ValueError(f"Server '{selected_name}' field 'args' must be a JSON list.")
    args = [_expand_env_placeholders(str(a)) for a in raw_args]

    env: dict[str, str] = {}
    raw_env = entry.get("env")
    if raw_env is not None:
        if not isinstance(raw_env, dict):
            raise ValueError(
                f"Server '{selected_name}' field 'env' must be a JSON object."
            )
        for k, v in raw_env.items():
            env[str(k)] = _expand_env_placeholders(str(v))
    env.update(_parse_kv_overrides(extra_env, flag="--env", allow_inherit=True))

    cwd = cwd_override if cwd_override is not None else entry.get("cwd")
    if cwd is not None and not isinstance(cwd, str):
        raise ValueError(f"Server '{selected_name}' field 'cwd' must be a string.")

    return StdioServerParameters(
        command=command,
        args=args,
        env=env or None,
        cwd=cwd,
    )
