"""OpenAI-specific constraints for MCP server validation.

This module implements constraints based on OpenAI's requirements
and recommendations for tools that will be used with OpenAI models.
These constraints help ensure MCP servers are compatible with
OpenAI's API limits and best practices.
"""

import json
import re
from collections.abc import Generator

from mcp.types import CallToolResult, TextResourceContents, Tool
from pydantic import HttpUrl

from ..statistics.tool import get_o200k_encoding
from .base import (
    Constraint,
    ConstraintViolation,
    ServerScoreCard,
    Severity,
    SourceUrl,
    ToolConstraint,
    ToolResultConstraint,
)


class OpenAIToolCountConstraint(Constraint):
    """Validates the total number of tools exposed by the server.

    OpenAI has limits on the number of tools that can be used:
    - Hard limit: 128 tools maximum
    - Recommended: Less than 20 tools for optimal performance
    """

    @classmethod
    def cli_name(cls) -> str:
        """Return the CLI-friendly name for this constraint."""
        return "openai-tool-count"

    @classmethod
    def cli_code(cls) -> str:
        """Return the shorthand code for this constraint."""
        return "OTC"

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        return [
            HttpUrl(
                "https://platform.openai.com/docs/guides/function-calling#best-practices-for-defining-functions"
            )
        ]

    def test(
        self, server: ServerScoreCard
    ) -> Generator[ConstraintViolation, None, None]:
        """Test if the server has an acceptable number of tools.

        Args:
            server: The server scorecard to validate

        Yields:
            ConstraintViolation: Critical if > 128 tools, warning if >= 20 tools
        """
        if len(server.tools) > 128:
            yield ConstraintViolation(
                self,
                "server must contain at most 128 tools.",
                severity=Severity.CRITICAL,
            )
        elif len(server.tools) >= 20:
            yield ConstraintViolation(
                self,
                "server should contain less than 20 tools.",
                severity=Severity.WARNING,
            )


class OpenAIToolNameLengthConstraint(ToolConstraint):
    """Validates that tool names meet OpenAI's length requirements.

    OpenAI requires tool names to be at most 64 characters long.
    """

    @classmethod
    def cli_name(cls) -> str:
        """Return the CLI-friendly name for this constraint."""
        return "openai-name-length"

    @classmethod
    def cli_code(cls) -> str:
        """Return the shorthand code for this constraint."""
        return "ONL"

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        return [
            HttpUrl(
                "https://github.com/openai/openai-python/blob/e5f93f5daee9f3fc7646833ac235b1693f192a56/src/openai/types/shared_params/function_definition.py#L17-L18"
            )
        ]

    def test_tool(self, tool: Tool) -> Generator[ConstraintViolation, None, None]:
        """Test if the tool name meets length requirements.

        Args:
            tool: The tool to validate

        Yields:
            ConstraintViolation: Critical if name exceeds 64 characters
        """
        if len(tool.name) > 64:
            yield ConstraintViolation(
                self, "name must be at most 64 characters.", severity=Severity.CRITICAL
            )


class OpenAIToolNamePatternConstraint(ToolConstraint):
    """Validates that tool names follow OpenAI's naming pattern requirements.

    OpenAI requires tool names to contain only ASCII letters, digits,
    underscores, and hyphens (a-z, A-Z, 0-9, _, -), and be at least 1 character long.
    """

    @classmethod
    def cli_name(cls) -> str:
        """Return the CLI-friendly name for this constraint."""
        return "openai-name-pattern"

    @classmethod
    def cli_code(cls) -> str:
        """Return the shorthand code for this constraint."""
        return "ONP"

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        return [
            HttpUrl("https://developers.openai.com/api/docs/guides/function-calling")
        ]

    pattern = re.compile(r"^[a-zA-Z0-9_-]+$")

    def test_tool(self, tool: Tool) -> Generator[ConstraintViolation, None, None]:
        """Test if the tool name follows the required pattern.

        Args:
            tool: The tool to validate

        Yields:
            ConstraintViolation: Critical if name doesn't match pattern
        """
        if not self.pattern.fullmatch(tool.name):
            yield ConstraintViolation(
                self,
                "name must contain only a-z, A-Z, 0-9, underscores, and hyphens.",
                severity=Severity.CRITICAL,
            )


class OpenAIToolResultTokenLengthConstraint(ToolResultConstraint):
    """Validates that tool results don't exceed token limits for OpenAI models.

    Different OpenAI models have different context window limits.
    This constraint checks that tool results fit within these limits
    for various model families.
    """

    @classmethod
    def cli_name(cls) -> str:
        """Return the CLI-friendly name for this constraint."""
        return "openai-token-length"

    @classmethod
    def cli_code(cls) -> str:
        """Return the shorthand code for this constraint."""
        return "OTL"

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        return [HttpUrl("https://platform.openai.com/docs/models/compare")]

    @staticmethod
    def _serialize_tool_result_text(result: CallToolResult) -> str:
        """Extract text/structured payload from CallToolResult without inflating binary blobs."""
        parts: list[str] = []
        if result.structured_content is not None:
            parts.append(json.dumps(result.structured_content, separators=(",", ":")))
        for block in result.content:
            if block.type == "text" and block.text:
                parts.append(block.text)
            elif (
                block.type == "resource"
                and isinstance(block.resource, TextResourceContents)
                and block.resource.text
            ):
                parts.append(block.resource.text)
            elif block.type == "resource_link":
                parts.append(str(block.uri))
        return "\n".join(parts)

    def test_tool_result(
        self, result: CallToolResult
    ) -> Generator[ConstraintViolation, None, None]:
        """Test if tool result fits within token limits for modern OpenAI models."""
        result_str = self._serialize_tool_result_text(result)
        if not result_str:
            return

        token_count = len(get_o200k_encoding().encode(result_str))

        for model, max_length in [
            ("128k context models", 128_000),
            ("o3 / o4-mini", 200_000),
            ("gpt-5", 400_000),
            ("1M context models", 1_000_000),
        ]:
            if token_count > max_length:
                yield ConstraintViolation(
                    self,
                    f"tool call result ({token_count:,} tokens) exceeds max context length {max_length:,} for model family {model}",
                    severity=Severity.CRITICAL,
                )


class OpenAIConstraints(Constraint):
    """Composite constraint that aggregates all OpenAI-specific constraints.

    This class provides a convenient way to apply all OpenAI-related
    constraints at once when validating an MCP server for OpenAI compatibility.
    """

    @classmethod
    def cli_name(cls) -> str:
        """Return the CLI-friendly name for all OpenAI constraints."""
        return "openai-all"

    @classmethod
    def cli_code(cls) -> str:
        """Return the shorthand code for all OpenAI constraints."""
        return "OA"

    def __init__(self):
        """Initialize with all OpenAI-specific constraints."""
        self.constraints: list[Constraint] = [
            OpenAIToolCountConstraint(),
            OpenAIToolNameLengthConstraint(),
            OpenAIToolNamePatternConstraint(),
            OpenAIToolResultTokenLengthConstraint(),
        ]

    def test(
        self, server: ServerScoreCard
    ) -> Generator[ConstraintViolation, None, None]:
        """Test all OpenAI constraints against the server.

        Args:
            server: The server scorecard to validate

        Yields:
            ConstraintViolation: Any violations from all OpenAI constraints
        """
        for constraint in self.constraints:
            yield from constraint.test(server)
