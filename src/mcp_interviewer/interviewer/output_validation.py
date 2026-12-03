"""Deterministic validation of tool outputs against MCP outputSchema."""

from jsonschema import Draft202012Validator, SchemaError
from mcp.types import CallToolResult, Tool

from ..models import OutputSchemaValidationResult


def validate_tool_output_schema(
    tool: Tool,
    result: CallToolResult,
) -> OutputSchemaValidationResult | None:
    """Validate a non-error CallToolResult against a tool's declared output_schema.

    Returns None when the tool declares no output_schema or when the tool returned an error.
    """
    if tool.output_schema is None or result.is_error:
        return None

    if result.structured_content is None:
        return OutputSchemaValidationResult(
            valid=False,
            errors=["Tool declared outputSchema but returned no structuredContent."],
            checked_structured_content=False,
        )

    try:
        Draft202012Validator.check_schema(tool.output_schema)
        validator = Draft202012Validator(tool.output_schema)
    except SchemaError as exc:
        return OutputSchemaValidationResult(
            valid=False,
            errors=[f"Tool outputSchema is not a valid JSON Schema: {exc.message}"],
            checked_structured_content=True,
        )

    errors: list[str] = []
    for err in sorted(validator.iter_errors(result.structured_content), key=str):
        path = ".".join(str(part) for part in err.absolute_path)
        prefix = f"{path}: " if path else ""
        errors.append(f"{prefix}{err.message}")

    return OutputSchemaValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        checked_structured_content=True,
    )
