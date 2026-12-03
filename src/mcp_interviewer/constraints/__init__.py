"""Constraints package for MCP server validation.

This package provides a framework for defining and enforcing constraints
on MCP (Model Context Protocol) servers to ensure compatibility with
various AI providers and best practices.
"""

from .base import CompositeConstraint, Constraint
from .context_budget import ContextBudgetConstraint
from .mcp_spec import MCPSpecConstraint
from .openai import (
    OpenAIConstraints,
    OpenAIToolCountConstraint,
    OpenAIToolNameLengthConstraint,
    OpenAIToolNamePatternConstraint,
    OpenAIToolResultTokenLengthConstraint,
)
from .provider_compatibility import (
    AnthropicCompatibilityConstraint,
    GeminiCompatibilityConstraint,
)
from .tool_schema_flatness import ToolInputSchemaFlatnessConstraint
from .tool_security import ToolSecurityConstraint


class AllConstraints(CompositeConstraint):
    """Aggregates all available constraints for comprehensive validation.

    This class combines all provider-specific and general constraints
    to provide a complete validation suite for MCP servers.
    """

    def __init__(self):
        """Initialize with all available constraint sets."""
        super().__init__(
            OpenAIConstraints(),
            AnthropicCompatibilityConstraint(),
            GeminiCompatibilityConstraint(),
            ToolInputSchemaFlatnessConstraint(),
            ContextBudgetConstraint(),
            MCPSpecConstraint(),
            ToolSecurityConstraint(),
        )


# OpenAI constraint classes
OPENAI_CONSTRAINT_CLASSES: list[type[Constraint]] = [
    OpenAIToolCountConstraint,
    OpenAIToolNameLengthConstraint,
    OpenAIToolNamePatternConstraint,
    OpenAIToolResultTokenLengthConstraint,
]

# All available constraint classes
ALL_CONSTRAINT_CLASSES: list[type[Constraint]] = [
    *OPENAI_CONSTRAINT_CLASSES,
    AnthropicCompatibilityConstraint,
    GeminiCompatibilityConstraint,
    ToolInputSchemaFlatnessConstraint,
    ContextBudgetConstraint,
    MCPSpecConstraint,
    ToolSecurityConstraint,
]

# Create mappings for names and codes
CONSTRAINT_MAPPING: dict[str, type[Constraint]] = {
    cls.cli_name(): cls for cls in ALL_CONSTRAINT_CLASSES
}
SHORTHAND_MAPPING: dict[str, str] = {
    cls.cli_code(): cls.cli_name() for cls in ALL_CONSTRAINT_CLASSES
}

# Also add the composite constraint
CONSTRAINT_MAPPING[OpenAIConstraints.cli_name()] = OpenAIConstraints
SHORTHAND_MAPPING[OpenAIConstraints.cli_code()] = OpenAIConstraints.cli_name()


def get_selected_constraints(
    selected: list[str] | None = None,
) -> list[type[Constraint]]:
    """Get list of constraint classes based on selection.

    Args:
        selected: List of constraint names or codes to include (all if None)

    Returns:
        List of constraint classes to use

    Raises:
        ValueError: If any selected constraint name or code is unrecognized
    """
    if not selected:
        # Default to all individual constraints (not the composite)
        return list(ALL_CONSTRAINT_CLASSES)

    result: list[type[Constraint]] = []
    unknown: list[str] = []
    for item in selected:
        upper = item.upper()
        lower = item.lower()
        if upper in SHORTHAND_MAPPING:
            constraint_name = SHORTHAND_MAPPING[upper]
        elif lower in CONSTRAINT_MAPPING:
            constraint_name = lower
        else:
            unknown.append(item)
            continue

        constraint_class = CONSTRAINT_MAPPING[constraint_name]
        if constraint_class == OpenAIConstraints:
            result.extend(OPENAI_CONSTRAINT_CLASSES)
        else:
            result.append(constraint_class)

    if unknown:
        valid = ", ".join(
            f"{cls.cli_name()} ({cls.cli_code()})"
            for cls in [*ALL_CONSTRAINT_CLASSES, OpenAIConstraints]
        )
        raise ValueError(
            f"Unknown constraint(s): {', '.join(unknown)}. Valid options: {valid}"
        )

    # Remove duplicates while preserving order
    seen: set[type[Constraint]] = set()
    unique_result: list[type[Constraint]] = []
    for cls in result:
        if cls not in seen:
            seen.add(cls)
            unique_result.append(cls)

    return unique_result
