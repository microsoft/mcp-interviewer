"""MCP specification compliance constraint."""

from collections import Counter
from collections.abc import Generator

from jsonschema import Draft202012Validator, SchemaError
from pydantic import HttpUrl

from ..models import ServerScoreCard
from .base import Constraint, ConstraintViolation, Severity, SourceUrl


class MCPSpecConstraint(Constraint):
    """Validates core MCP specification invariants for tools and deterministic test outputs."""

    @classmethod
    def cli_name(cls) -> str:
        return "mcp-spec"

    @classmethod
    def cli_code(cls) -> str:
        return "MS"

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        return [
            HttpUrl(
                "https://modelcontextprotocol.io/specification/2025-06-18/server/tools"
            )
        ]

    def test(
        self, server: ServerScoreCard
    ) -> Generator[ConstraintViolation, None, None]:
        name_counts = Counter(tool.name for tool in server.tools)
        for name, count in name_counts.items():
            if count > 1:
                yield ConstraintViolation(
                    self,
                    f"Duplicate tool name '{name}' advertised {count} times; tool names must be unique.",
                    severity=Severity.CRITICAL,
                )

        for tool in server.tools:
            if not tool.description or not tool.description.strip():
                yield ConstraintViolation(
                    self,
                    f"Tool '{tool.name}' is missing a description.",
                    severity=Severity.WARNING,
                )

            if (
                not isinstance(tool.input_schema, dict)
                or tool.input_schema.get("type") != "object"
            ):
                yield ConstraintViolation(
                    self,
                    f'Tool \'{tool.name}\': inputSchema must be a JSON Schema object with top-level "type": "object".',
                    severity=Severity.CRITICAL,
                )
            else:
                try:
                    Draft202012Validator.check_schema(tool.input_schema)
                except SchemaError as exc:
                    yield ConstraintViolation(
                        self,
                        f"Tool '{tool.name}': inputSchema is not a valid JSON Schema ({exc.message}).",
                        severity=Severity.CRITICAL,
                    )

            if tool.output_schema is not None:
                if (
                    not isinstance(tool.output_schema, dict)
                    or tool.output_schema.get("type") != "object"
                ):
                    yield ConstraintViolation(
                        self,
                        f'Tool \'{tool.name}\': outputSchema must have top-level "type": "object".',
                        severity=Severity.CRITICAL,
                    )
                else:
                    try:
                        Draft202012Validator.check_schema(tool.output_schema)
                    except SchemaError as exc:
                        yield ConstraintViolation(
                            self,
                            f"Tool '{tool.name}': outputSchema is not a valid JSON Schema ({exc.message}).",
                            severity=Severity.CRITICAL,
                        )

        if server.functional_test_scorecard is not None:
            for idx, step in enumerate(server.functional_test_scorecard.steps, 1):
                validation = step.output_schema_validation
                if validation is not None and not validation.valid:
                    details = "; ".join(validation.errors)
                    yield ConstraintViolation(
                        self,
                        f"Step {idx} ('{step.tool_name}'): tool output failed declared outputSchema validation ({details}).",
                        severity=Severity.CRITICAL,
                    )
