"""Utility functions for report generation."""

from typing import Any

from mcp.types import (
    AudioContent,
    ContentBlock,
    EmbeddedResource,
    GetPromptResult,
    ImageContent,
    ReadResourceResult,
    ResourceLink,
    TextContent,
    TextResourceContents,
)
from pydantic import BaseModel

from ..models import PassFailScoreCard, ServerScoreCard


def _truncate_text(text: str, max_chars: int) -> str:
    if len(text) > max_chars:
        truncated_chars = len(text) - max_chars
        return text[:max_chars] + f"\n... ({truncated_chars} chars truncated)"
    return text


def format_resource_contents(
    result: ReadResourceResult, max_chars: int = 500
) -> list[str]:
    """Format ReadResourceResult contents into truncated display blocks."""
    blocks: list[str] = []
    for item in result.contents:
        text = f"[Resource: {item.uri}]"
        if item.mime_type:
            text += f"\n\tMIME type: {item.mime_type}"

        if isinstance(item, TextResourceContents):
            text += "\n\n" + item.text
        else:
            text += f"\n\tBlob size: {len(item.blob)} bytes (base64)"

        blocks.append(_truncate_text(text, max_chars))
    return blocks


def format_content_block(content: ContentBlock, max_chars: int = 500) -> str:
    """Format a single MCP ContentBlock into a truncated display string."""
    if isinstance(content, TextContent):
        text = content.text
    elif isinstance(content, ImageContent):
        text = (
            f"[Image: {content.mime_type}]\n\tSize: {len(content.data)} bytes (base64)"
        )
    elif isinstance(content, AudioContent):
        text = (
            f"[Audio: {content.mime_type}]\n\tSize: {len(content.data)} bytes (base64)"
        )
    elif isinstance(content, ResourceLink):
        text = f"[Resource Link: {content.uri}]"
        if content.mime_type:
            text += f"\n\tMIME type: {content.mime_type}"
        if content.description:
            text += f"\n\tDescription: {content.description}"
    elif isinstance(content, EmbeddedResource):
        resource = content.resource
        text = f"[Embedded Resource: {resource.uri}]"
        if resource.mime_type:
            text += f"\n\tMIME type: {resource.mime_type}"
        if isinstance(resource, TextResourceContents):
            text += "\n\n" + resource.text
        else:
            text += f"\n\tBlob size: {len(resource.blob)} bytes (base64)"
    else:
        text = str(content)
    return _truncate_text(text, max_chars)


def format_prompt_messages(
    result: GetPromptResult, max_chars: int = 500
) -> list[tuple[str, str]]:
    """Format GetPromptResult messages into (role, content_block) pairs."""
    return [
        (message.role, format_content_block(message.content, max_chars=max_chars))
        for message in result.messages
    ]


def format_score(score: str) -> str:
    """Format a score with appropriate emoji."""
    if score == "pass":
        return "✅"
    elif score == "fail":
        return "❌"
    elif score == "N/A":
        return "⚪"
    else:
        return score


def count_scores(obj: Any, path: str = "") -> tuple[int, int]:
    """Recursively count pass/fail scores. Returns (passes, total)."""
    passes = 0
    total = 0

    if isinstance(obj, PassFailScoreCard):
        if obj.score != "N/A":
            total += 1
            if obj.score == "pass":
                passes += 1
    elif isinstance(obj, BaseModel):
        for field_name in obj.model_fields_set:
            field_value = getattr(obj, field_name)
            p, t = count_scores(field_value, f"{path}.{field_name}")
            passes += p
            total += t
    elif isinstance(obj, dict):
        for key, value in obj.items():
            p, t = count_scores(value, f"{path}.{key}")
            passes += p
            total += t
    elif isinstance(obj, list):
        for item in obj:
            p, t = count_scores(item, path)
            passes += p
            total += t

    return passes, total


def get_server_info(scorecard: ServerScoreCard) -> dict[str, Any]:
    """Extract server information from scorecard."""
    info: dict[str, Any] = {
        "title": None,
        "name": None,
        "version": None,
        "description": None,
        "website_url": None,
        "icons": [],
        "protocol_version": None,
        "instructions": None,
        "oauth": False,
    }

    if scorecard.server_info:
        server_info = scorecard.server_info
        info["title"] = server_info.title
        info["name"] = server_info.name
        info["version"] = server_info.version
        info["description"] = server_info.description
        info["website_url"] = server_info.website_url
        info["icons"] = list(server_info.icons or [])

    if scorecard.parameters.connection_type != "stdio":
        info["oauth"] = bool(scorecard.parameters.oauth)

    # Fallback title from parameters if not found
    if not info["title"]:
        if scorecard.parameters.connection_type == "stdio":
            info["title"] = str(scorecard.parameters.command)
            if scorecard.parameters.args:
                info["title"] += " " + " ".join(
                    str(arg) for arg in scorecard.parameters.args
                )
        else:
            # For SSE and StreamableHttp, use the URL as title
            info["title"] = str(scorecard.parameters.url)

    info["protocol_version"] = str(scorecard.protocol_version)
    info["instructions"] = scorecard.instructions

    return info
