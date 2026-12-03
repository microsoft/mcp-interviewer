"""Secret redaction utilities for server parameters and CLI arguments."""

import re
import shlex
from urllib.parse import urlsplit, urlunsplit

from .models import ServerParameters

REDACTED = "[REDACTED]"

_SENSITIVE_KWARG_KEY_RE = re.compile(
    r"(key|token|secret|password|passwd|pwd|auth|credential)", re.IGNORECASE
)
_ENV_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _redact_url_userinfo(url: str) -> str:
    """Replace embedded credentials (user:pass@) in a URL with [REDACTED]."""
    parts = urlsplit(url)
    if parts.username is None and parts.password is None:
        return url
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port is not None else ""
    return urlunsplit(
        (
            parts.scheme,
            f"{REDACTED}@{host}{port}",
            parts.path,
            parts.query,
            parts.fragment,
        )
    )


def redact_server_parameters(params: ServerParameters) -> ServerParameters:
    """Return a copy of ServerParameters with secret values replaced by [REDACTED]."""
    if params.connection_type == "stdio":
        if not params.env:
            return params
        return params.model_copy(update={"env": {key: REDACTED for key in params.env}})

    updates: dict[str, object] = {"url": _redact_url_userinfo(params.url)}
    if params.headers:
        updates["headers"] = {key: REDACTED for key in params.headers}
    return params.model_copy(update=updates)


def _redact_kv_value(token: str, only_sensitive_keys: bool = False) -> str:
    """Redact the value part of a KEY=VALUE token."""
    if "=" not in token:
        return token
    key, _ = token.split("=", 1)
    if only_sensitive_keys and not _SENSITIVE_KWARG_KEY_RE.search(key):
        return token
    return f"{key}={REDACTED}"


def _redact_stdio_command_string(command_str: str) -> str:
    """Redact leading KEY=VALUE environment variable values in a command string."""
    try:
        tokens = shlex.split(command_str)
    except ValueError:
        return command_str

    changed = False
    redacted_tokens: list[str] = []
    in_env_prefix = True
    for token in tokens:
        if in_env_prefix and _ENV_ASSIGNMENT_RE.match(token):
            redacted_tokens.append(_redact_kv_value(token))
            changed = True
        else:
            in_env_prefix = False
            redacted_tokens.append(token)

    return shlex.join(redacted_tokens) if changed else command_str


def redact_cli_args(argv: list[str]) -> str:
    """Format CLI arguments for display with sensitive values redacted."""
    redacted: list[str] = []
    active_multi_flag: str | None = None
    after_double_dash = False

    for arg in argv:
        if not after_double_dash and arg == "--":
            after_double_dash = True
            active_multi_flag = None
            redacted.append(arg)
            continue

        if not after_double_dash and arg.startswith("-"):
            active_multi_flag = None
            if "=" in arg:
                flag, value = arg.split("=", 1)
                if flag in ("--headers", "--env"):
                    redacted.append(f"{flag}={_redact_kv_value(value)}")
                elif flag == "--client-kwargs":
                    redacted.append(
                        f"{flag}={_redact_kv_value(value, only_sensitive_keys=True)}"
                    )
                else:
                    redacted.append(arg)
            else:
                if arg in ("--headers", "--env", "--client-kwargs"):
                    active_multi_flag = arg
                redacted.append(arg)
            continue

        if active_multi_flag in ("--headers", "--env"):
            redacted.append(_redact_kv_value(arg))
        elif active_multi_flag == "--client-kwargs":
            if " " in arg and _ENV_ASSIGNMENT_RE.match(arg):
                redacted.append(_redact_stdio_command_string(arg))
            else:
                redacted.append(_redact_kv_value(arg, only_sensitive_keys=True))
        elif arg.startswith(("http://", "https://")):
            redacted.append(_redact_url_userinfo(arg))
        else:
            redacted.append(_redact_stdio_command_string(arg))

    if not redacted:
        return "mcp-interviewer"
    return "mcp-interviewer " + " ".join(shlex.quote(arg) for arg in redacted)
