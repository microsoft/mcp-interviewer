"""Static model compatibility evaluation against documented LLM provider limits."""

import re
from typing import Any, Literal

from mcp.types import Tool
from pydantic import BaseModel, Field

from .models import ServerScoreCard

CompatibilityStatus = Literal["pass", "warning", "fail"]


class ProviderCompatibilitySpec(BaseModel):
    """Documented tool-calling limits and recommendations for an LLM provider."""

    provider: str
    last_verified: str
    """ISO date (YYYY-MM-DD) when these limits and recommendations were verified."""
    max_tools: int | None = None
    recommended_max_tools: int | None = None
    max_tool_name_length: int
    tool_name_pattern: str
    tool_name_pattern_description: str
    max_strict_schema_nesting: int | None = None
    max_strict_schema_properties: int | None = None
    max_strict_tools: int | None = None
    sources: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CompatibilityCheck(BaseModel):
    """Result of a single compatibility dimension check."""

    status: CompatibilityStatus
    summary: str
    details: list[str] = Field(default_factory=list)


class ProviderCompatibilityResult(BaseModel):
    """Compatibility evaluation result for one LLM provider."""

    spec: ProviderCompatibilitySpec
    status: CompatibilityStatus
    tool_count: CompatibilityCheck
    tool_names: CompatibilityCheck
    tool_schemas: CompatibilityCheck
    tool_descriptions: CompatibilityCheck


DEFAULT_PROVIDER_SPECS: list[ProviderCompatibilitySpec] = [
    ProviderCompatibilitySpec(
        provider="OpenAI",
        last_verified="2026-12-01",
        max_tools=128,
        recommended_max_tools=20,
        max_tool_name_length=64,
        tool_name_pattern=r"^[a-zA-Z0-9_-]{1,64}$",
        tool_name_pattern_description="1–64 chars of a-z, A-Z, 0-9, underscores, or hyphens",
        max_strict_schema_nesting=10,
        max_strict_schema_properties=5000,
        sources=[
            "https://developers.openai.com/api/docs/guides/function-calling",
            "https://developers.openai.com/api/docs/guides/structured-outputs",
        ],
        notes=[
            "Hard limit of 128 tools per request; keep active tools ≤ 20 or use deferred loading (`tool_search`) for larger sets.",
            "Strict mode (`strict: true`) enforces ≤ 10 levels of schema nesting and ≤ 5,000 total object properties.",
        ],
    ),
    ProviderCompatibilitySpec(
        provider="Anthropic (Claude)",
        last_verified="2026-12-01",
        max_tools=None,
        recommended_max_tools=10,
        max_tool_name_length=128,
        tool_name_pattern=r"^[a-zA-Z0-9_-]{1,128}$",
        tool_name_pattern_description="1–128 chars of a-z, A-Z, 0-9, underscores, or hyphens",
        max_strict_tools=20,
        sources=[
            "https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools",
            "https://platform.claude.com/docs/en/agents-and-tools/tool-use/manage-tool-context",
            "https://platform.claude.com/docs/en/build-with-claude/structured-outputs",
        ],
        notes=[
            "No fixed tool count ceiling (bounded by context window), but Anthropic recommends deferred loading (tool search) once you have > 10 tools.",
            "Strict tool use (`strict: true`) is capped at 20 strict tools per request.",
            "Anthropic recommends detailed tool descriptions (3–4+ sentences for non-trivial tools).",
        ],
    ),
    ProviderCompatibilitySpec(
        provider="Google (Gemini)",
        last_verified="2026-12-01",
        max_tools=128,
        recommended_max_tools=20,
        max_tool_name_length=64,
        tool_name_pattern=r"^[a-zA-Z_][a-zA-Z0-9_.-]{0,63}$",
        tool_name_pattern_description="1–64 chars starting with a letter or underscore; allows letters, digits, underscores, dots, or hyphens",
        sources=[
            "https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/models/function-calling",
            "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/tools/function-calling",
        ],
        notes=[
            "Maximum of 128 function declarations per request; Google recommends keeping the active set to 10–20 tools.",
            "Function names must start with a letter or underscore (leading digits are rejected).",
        ],
    ),
]


def _resolve_local_ref(root: dict[str, Any], ref: str) -> dict[str, Any] | None:
    """Resolve an internal JSON Pointer `#/...` within a JSON Schema document."""
    if not ref.startswith("#/"):
        return None
    target: Any = root
    for token in ref[2:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(target, dict) and key in target:
            target = target[key]
        else:
            return None
    return target if isinstance(target, dict) else None


def _schema_metrics(schema: dict[str, Any]) -> tuple[int, int]:
    """Compute (max_nesting_depth, total_object_properties) for a JSON Schema."""

    def _walk(
        node: Any,
        depth: int,
        visited_refs: frozenset[str],
    ) -> tuple[int, int]:
        if not isinstance(node, dict):
            return depth, 0

        if "$ref" in node and isinstance(node["$ref"], str):
            ref = node["$ref"]
            if ref in visited_refs:
                return depth, 0
            resolved = _resolve_local_ref(schema, ref)
            if resolved is not None:
                return _walk(resolved, depth, visited_refs | {ref})

        max_depth = depth
        prop_count = 0

        props = node.get("properties")
        if isinstance(props, dict):
            prop_count += len(props)
            for prop_schema in props.values():
                child_depth, child_props = _walk(prop_schema, depth + 1, visited_refs)
                max_depth = max(max_depth, child_depth)
                prop_count += child_props

        items = node.get("items")
        if isinstance(items, dict):
            child_depth, child_props = _walk(items, depth + 1, visited_refs)
            max_depth = max(max_depth, child_depth)
            prop_count += child_props
        elif isinstance(items, list):
            for item_schema in items:
                child_depth, child_props = _walk(item_schema, depth + 1, visited_refs)
                max_depth = max(max_depth, child_depth)
                prop_count += child_props

        additional = node.get("additionalProperties")
        if isinstance(additional, dict):
            child_depth, child_props = _walk(additional, depth + 1, visited_refs)
            max_depth = max(max_depth, child_depth)
            prop_count += child_props

        for combinator in ("anyOf", "oneOf", "allOf"):
            branches = node.get(combinator)
            if isinstance(branches, list):
                for branch in branches:
                    child_depth, child_props = _walk(branch, depth, visited_refs)
                    max_depth = max(max_depth, child_depth)
                    prop_count += child_props

        return max_depth, prop_count

    return _walk(schema, 0, frozenset())


def _check_tool_count(
    tools: list[Tool], spec: ProviderCompatibilitySpec
) -> CompatibilityCheck:
    count = len(tools)
    limits_parts: list[str] = []
    if spec.recommended_max_tools is not None:
        limits_parts.append(f"≤ {spec.recommended_max_tools} rec.")
    if spec.max_tools is not None:
        limits_parts.append(f"≤ {spec.max_tools} max")
    limits_hint = f" ({', '.join(limits_parts)})" if limits_parts else ""

    details: list[str] = []
    if spec.max_tools is not None and count > spec.max_tools:
        details.append(
            f"Server exposes {count} tools, exceeding {spec.provider}'s hard limit of {spec.max_tools} tools per request."
        )
        return CompatibilityCheck(
            status="fail",
            summary=f"{count}{limits_hint}",
            details=details,
        )

    if spec.recommended_max_tools is not None and count > spec.recommended_max_tools:
        details.append(
            f"Server exposes {count} tools, exceeding {spec.provider}'s recommended limit of {spec.recommended_max_tools} upfront tools."
        )
    if spec.max_strict_tools is not None and count > spec.max_strict_tools:
        details.append(
            f"Server exposes {count} tools, exceeding {spec.provider}'s strict tool use cap of {spec.max_strict_tools} strict tools per request."
        )

    if details:
        return CompatibilityCheck(
            status="warning",
            summary=f"{count}{limits_hint}",
            details=details,
        )

    return CompatibilityCheck(status="pass", summary=f"{count}{limits_hint}")


def _check_tool_names(
    tools: list[Tool], spec: ProviderCompatibilitySpec
) -> CompatibilityCheck:
    pattern = re.compile(spec.tool_name_pattern)
    invalid: list[str] = []
    for tool in tools:
        reasons: list[str] = []
        if len(tool.name) > spec.max_tool_name_length:
            reasons.append(
                f"length {len(tool.name)} exceeds max {spec.max_tool_name_length}"
            )
        if not pattern.fullmatch(tool.name):
            reasons.append(
                f"does not match pattern `{spec.tool_name_pattern}` ({spec.tool_name_pattern_description})"
            )
        if reasons:
            invalid.append(f"`{tool.name}`: {'; '.join(reasons)}")

    total = len(tools)
    if invalid:
        return CompatibilityCheck(
            status="fail",
            summary=f"{len(invalid)}/{total} invalid",
            details=invalid,
        )

    return CompatibilityCheck(status="pass", summary=f"{total}/{total} valid")


def _check_tool_schemas(
    tools: list[Tool], spec: ProviderCompatibilitySpec
) -> CompatibilityCheck:
    failures: list[str] = []
    warnings: list[str] = []

    for tool in tools:
        schema = tool.input_schema
        if not isinstance(schema, dict) or schema.get("type") != "object":
            failures.append(
                f'`{tool.name}`: top-level `inputSchema` must have `"type": "object"`.'
            )
            continue

        depth, prop_count = _schema_metrics(schema)
        if (
            spec.max_strict_schema_nesting is not None
            and depth > spec.max_strict_schema_nesting
        ):
            warnings.append(
                f"`{tool.name}`: inputSchema nesting depth is {depth} (exceeds {spec.provider} strict mode limit of {spec.max_strict_schema_nesting})."
            )
        if (
            spec.max_strict_schema_properties is not None
            and prop_count > spec.max_strict_schema_properties
        ):
            warnings.append(
                f"`{tool.name}`: inputSchema defines {prop_count:,} object properties (exceeds {spec.provider} strict mode limit of {spec.max_strict_schema_properties:,})."
            )

    if failures:
        return CompatibilityCheck(
            status="fail",
            summary=f"{len(failures)} invalid",
            details=failures + warnings,
        )
    if warnings:
        return CompatibilityCheck(
            status="warning",
            summary=f"{len(warnings)} strict-mode warning(s)",
            details=warnings,
        )

    return CompatibilityCheck(status="pass", summary="Valid")


def _check_tool_descriptions(tools: list[Tool]) -> CompatibilityCheck:
    missing = [
        f"`{tool.name}`: missing tool description."
        for tool in tools
        if not tool.description or not tool.description.strip()
    ]
    total = len(tools)
    if missing:
        return CompatibilityCheck(
            status="warning",
            summary=f"{len(missing)}/{total} missing",
            details=missing,
        )
    return CompatibilityCheck(status="pass", summary=f"{total}/{total} present")


def _combine_statuses(*statuses: CompatibilityStatus) -> CompatibilityStatus:
    if "fail" in statuses:
        return "fail"
    if "warning" in statuses:
        return "warning"
    return "pass"


def evaluate_provider_compatibility(
    scorecard: ServerScoreCard,
    spec: ProviderCompatibilitySpec,
) -> ProviderCompatibilityResult:
    """Evaluate a server scorecard against a single provider's compatibility spec."""
    tools = scorecard.tools
    tool_count = _check_tool_count(tools, spec)
    tool_names = _check_tool_names(tools, spec)
    tool_schemas = _check_tool_schemas(tools, spec)
    tool_descriptions = _check_tool_descriptions(tools)

    overall = _combine_statuses(
        tool_count.status,
        tool_names.status,
        tool_schemas.status,
        tool_descriptions.status,
    )

    return ProviderCompatibilityResult(
        spec=spec,
        status=overall,
        tool_count=tool_count,
        tool_names=tool_names,
        tool_schemas=tool_schemas,
        tool_descriptions=tool_descriptions,
    )


def evaluate_model_compatibility(
    scorecard: ServerScoreCard,
    specs: list[ProviderCompatibilitySpec] | None = None,
) -> list[ProviderCompatibilityResult]:
    """Evaluate a server scorecard across all configured LLM provider specs."""
    active_specs = DEFAULT_PROVIDER_SPECS if specs is None else specs
    return [evaluate_provider_compatibility(scorecard, spec) for spec in active_specs]
