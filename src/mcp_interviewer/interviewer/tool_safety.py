"""Tool execution safety checks based on MCP ToolAnnotations."""

from collections.abc import Sequence

from mcp.types import Tool


def check_tool_allowed(
    tool: Tool,
    *,
    read_only: bool = False,
    allow_destructive: bool = False,
) -> tuple[bool, str | None]:
    """Return (allowed, skip_reason) for calling a tool under the active safety policy."""
    annotations = tool.annotations
    is_read_only = bool(annotations and annotations.read_only_hint is True)
    is_destructive = bool(
        annotations and annotations.destructive_hint is True and not is_read_only
    )

    if read_only and not is_read_only:
        return (
            False,
            f"Skipped '{tool.name}' under --read-only (tool is not annotated readOnlyHint=true).",
        )

    if is_destructive and not allow_destructive:
        return (
            False,
            f"Skipped destructive tool '{tool.name}' (annotated destructiveHint=true; pass --allow-destructive to enable).",
        )

    return True, None


def filter_eligible_tools(
    tools: Sequence[Tool],
    *,
    read_only: bool = False,
    allow_destructive: bool = False,
) -> tuple[list[Tool], dict[str, str]]:
    """Split tools into allowed tools and a map of skipped tool name -> reason."""
    allowed: list[Tool] = []
    skipped: dict[str, str] = {}

    for tool in tools:
        ok, reason = check_tool_allowed(
            tool, read_only=read_only, allow_destructive=allow_destructive
        )
        if ok:
            allowed.append(tool)
        elif reason is not None:
            skipped[tool.name] = reason

    return allowed, skipped
