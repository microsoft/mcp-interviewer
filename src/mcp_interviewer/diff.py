"""Baseline comparison (`diff`) between two MCP Interviewer JSON scorecards."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.types import Tool, ToolAnnotations
from pydantic import BaseModel, Field

from .models import ServerScoreCard
from .statistics.tool import compute_server_context_budget_tokens


class ToolChange(BaseModel):
    """A detected change on a tool present in both baseline and current scorecards."""

    tool_name: str
    change_type: str
    detail: str
    breaking: bool = False


class InterviewDiffResult(BaseModel):
    """Structured diff between a baseline and current MCP Interviewer scorecard."""

    baseline_server: str
    current_server: str
    baseline_protocol_version: str
    current_protocol_version: str
    added_tools: list[str] = Field(default_factory=list)
    removed_tools: list[str] = Field(default_factory=list)
    added_resources: list[str] = Field(default_factory=list)
    removed_resources: list[str] = Field(default_factory=list)
    added_prompts: list[str] = Field(default_factory=list)
    removed_prompts: list[str] = Field(default_factory=list)
    tool_changes: list[ToolChange] = Field(default_factory=list)
    baseline_context_tokens: int
    current_context_tokens: int
    context_tokens_delta: int

    @property
    def breaking_changes(self) -> list[str]:
        items = [f"Removed tool '{name}'" for name in self.removed_tools]
        items.extend(
            f"Tool '{change.tool_name}': {change.detail}"
            for change in self.tool_changes
            if change.breaking
        )
        return items

    @property
    def has_breaking_changes(self) -> bool:
        return bool(self.breaking_changes)


def _schema_properties(schema: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not isinstance(schema, dict):
        return {}
    props = schema.get("properties")
    if not isinstance(props, dict):
        return {}
    return {
        k: v for k, v in props.items() if isinstance(k, str) and isinstance(v, dict)
    }


def _schema_required(schema: dict[str, Any] | None) -> set[str]:
    if not isinstance(schema, dict):
        return set()
    req = schema.get("required")
    if not isinstance(req, list):
        return set()
    return {item for item in req if isinstance(item, str)}


def _compare_input_schema(
    tool_name: str, old_tool: Tool, new_tool: Tool
) -> list[ToolChange]:
    changes: list[ToolChange] = []
    old_props = _schema_properties(old_tool.input_schema)
    new_props = _schema_properties(new_tool.input_schema)
    old_req = _schema_required(old_tool.input_schema)
    new_req = _schema_required(new_tool.input_schema)

    for prop in sorted(set(old_props) - set(new_props)):
        changes.append(
            ToolChange(
                tool_name=tool_name,
                change_type="input_property_removed",
                detail=f"input property '{prop}' removed",
                breaking=True,
            )
        )

    for prop in sorted(set(new_props) - set(old_props)):
        is_req = prop in new_req
        changes.append(
            ToolChange(
                tool_name=tool_name,
                change_type="input_property_added",
                detail=(
                    f"required input property '{prop}' added"
                    if is_req
                    else f"optional input property '{prop}' added"
                ),
                breaking=is_req,
            )
        )

    for prop in sorted(set(old_props) & set(new_props)):
        old_type = old_props[prop].get("type")
        new_type = new_props[prop].get("type")
        if old_type != new_type:
            changes.append(
                ToolChange(
                    tool_name=tool_name,
                    change_type="input_property_type_changed",
                    detail=f"input property '{prop}' type changed ({old_type!r} -> {new_type!r})",
                    breaking=True,
                )
            )

        old_enum = old_props[prop].get("enum")
        new_enum = new_props[prop].get("enum")
        if isinstance(old_enum, list) and isinstance(new_enum, list):
            removed_vals = [v for v in old_enum if v not in new_enum]
            if removed_vals:
                changes.append(
                    ToolChange(
                        tool_name=tool_name,
                        change_type="input_enum_narrowed",
                        detail=f"input property '{prop}' removed enum values {removed_vals!r}",
                        breaking=True,
                    )
                )

        if prop not in old_req and prop in new_req:
            changes.append(
                ToolChange(
                    tool_name=tool_name,
                    change_type="input_property_made_required",
                    detail=f"input property '{prop}' became required",
                    breaking=True,
                )
            )
        elif prop in old_req and prop not in new_req:
            changes.append(
                ToolChange(
                    tool_name=tool_name,
                    change_type="input_property_made_optional",
                    detail=f"input property '{prop}' became optional",
                    breaking=False,
                )
            )

    return changes


def _compare_output_schema(
    tool_name: str, old_tool: Tool, new_tool: Tool
) -> list[ToolChange]:
    changes: list[ToolChange] = []
    if old_tool.output_schema is None and new_tool.output_schema is None:
        return changes
    if old_tool.output_schema is not None and new_tool.output_schema is None:
        return [
            ToolChange(
                tool_name=tool_name,
                change_type="output_schema_removed",
                detail="declared outputSchema was removed",
                breaking=True,
            )
        ]
    if old_tool.output_schema is None and new_tool.output_schema is not None:
        return [
            ToolChange(
                tool_name=tool_name,
                change_type="output_schema_added",
                detail="declared outputSchema was added",
                breaking=False,
            )
        ]

    old_props = _schema_properties(old_tool.output_schema)
    new_props = _schema_properties(new_tool.output_schema)

    for prop in sorted(set(old_props) - set(new_props)):
        changes.append(
            ToolChange(
                tool_name=tool_name,
                change_type="output_property_removed",
                detail=f"output property '{prop}' removed",
                breaking=True,
            )
        )
    for prop in sorted(set(old_props) & set(new_props)):
        old_type = old_props[prop].get("type")
        new_type = new_props[prop].get("type")
        if old_type != new_type:
            changes.append(
                ToolChange(
                    tool_name=tool_name,
                    change_type="output_property_type_changed",
                    detail=f"output property '{prop}' type changed ({old_type!r} -> {new_type!r})",
                    breaking=True,
                )
            )

    return changes


def _compare_annotations(
    tool_name: str,
    old_ann: ToolAnnotations | None,
    new_ann: ToolAnnotations | None,
) -> list[ToolChange]:
    changes: list[ToolChange] = []
    fields = (
        ("read_only_hint", "readOnlyHint"),
        ("destructive_hint", "destructiveHint"),
        ("idempotent_hint", "idempotentHint"),
        ("open_world_hint", "openWorldHint"),
    )
    for attr, label in fields:
        old_val = getattr(old_ann, attr, None) if old_ann is not None else None
        new_val = getattr(new_ann, attr, None) if new_ann is not None else None
        if old_val == new_val:
            continue
        breaking = (
            attr == "read_only_hint" and old_val is True and new_val is not True
        ) or (attr == "destructive_hint" and old_val is not True and new_val is True)
        changes.append(
            ToolChange(
                tool_name=tool_name,
                change_type="annotation_changed",
                detail=f"annotation {label} changed ({old_val!r} -> {new_val!r})",
                breaking=breaking,
            )
        )
    return changes


def diff_scorecards(
    baseline: ServerScoreCard, current: ServerScoreCard
) -> InterviewDiffResult:
    """Compute a structured diff between two ServerScoreCard snapshots."""
    old_tools = {t.name: t for t in baseline.tools}
    new_tools = {t.name: t for t in current.tools}

    added_tools = sorted(set(new_tools) - set(old_tools))
    removed_tools = sorted(set(old_tools) - set(new_tools))

    old_resources = {str(r.uri) for r in baseline.resources}
    new_resources = {str(r.uri) for r in current.resources}
    old_prompts = {p.name for p in baseline.prompts}
    new_prompts = {p.name for p in current.prompts}

    tool_changes: list[ToolChange] = []
    for name in sorted(set(old_tools) & set(new_tools)):
        old_tool = old_tools[name]
        new_tool = new_tools[name]
        tool_changes.extend(_compare_input_schema(name, old_tool, new_tool))
        tool_changes.extend(_compare_output_schema(name, old_tool, new_tool))
        tool_changes.extend(
            _compare_annotations(name, old_tool.annotations, new_tool.annotations)
        )

    baseline_tokens = compute_server_context_budget_tokens(baseline.tools)
    current_tokens = compute_server_context_budget_tokens(current.tools)

    baseline_server = (
        f"{baseline.server_info.name} {baseline.server_info.version}"
        if baseline.server_info is not None
        else "unknown"
    )
    current_server = (
        f"{current.server_info.name} {current.server_info.version}"
        if current.server_info is not None
        else "unknown"
    )

    return InterviewDiffResult(
        baseline_server=baseline_server,
        current_server=current_server,
        baseline_protocol_version=baseline.protocol_version or "unknown",
        current_protocol_version=current.protocol_version or "unknown",
        added_tools=added_tools,
        removed_tools=removed_tools,
        added_resources=sorted(new_resources - old_resources),
        removed_resources=sorted(old_resources - new_resources),
        added_prompts=sorted(new_prompts - old_prompts),
        removed_prompts=sorted(old_prompts - new_prompts),
        tool_changes=tool_changes,
        baseline_context_tokens=baseline_tokens,
        current_context_tokens=current_tokens,
        context_tokens_delta=current_tokens - baseline_tokens,
    )


def diff_scorecard_files(
    baseline_path: str | Path, current_path: str | Path
) -> InterviewDiffResult:
    """Load two JSON scorecard files and diff them."""
    b_path = Path(baseline_path)
    c_path = Path(current_path)
    if not b_path.is_file():
        raise ValueError(f"Baseline scorecard file not found: {b_path}")
    if not c_path.is_file():
        raise ValueError(f"Current scorecard file not found: {c_path}")

    baseline = ServerScoreCard.model_validate_json(b_path.read_text(encoding="utf-8"))
    current = ServerScoreCard.model_validate_json(c_path.read_text(encoding="utf-8"))
    return diff_scorecards(baseline, current)


def format_diff_markdown(diff: InterviewDiffResult) -> str:
    """Render an InterviewDiffResult as a human-readable Markdown summary."""
    lines = [
        "# MCP Interview Diff",
        "",
        f"- **Baseline:** {diff.baseline_server} (protocol `{diff.baseline_protocol_version}`)",
        f"- **Current:** {diff.current_server} (protocol `{diff.current_protocol_version}`)",
        f"- **Context Budget:** {diff.baseline_context_tokens:,} -> {diff.current_context_tokens:,} tokens ({diff.context_tokens_delta:+,})",
        f"- **Breaking Changes:** {len(diff.breaking_changes)}",
        "",
    ]

    if diff.breaking_changes:
        lines.append("## Breaking Changes")
        for item in diff.breaking_changes:
            lines.append(f"- ❌ {item}")
        lines.append("")

    if diff.added_tools:
        lines.append("## Added Tools")
        for name in diff.added_tools:
            lines.append(f"- ➕ `{name}`")
        lines.append("")

    if diff.removed_tools:
        lines.append("## Removed Tools")
        for name in diff.removed_tools:
            lines.append(f"- ➖ `{name}`")
        lines.append("")

    non_breaking = [c for c in diff.tool_changes if not c.breaking]
    if non_breaking:
        lines.append("## Non-Breaking Tool Changes")
        for change in non_breaking:
            lines.append(f"- `{change.tool_name}`: {change.detail}")
        lines.append("")

    if diff.added_resources or diff.removed_resources:
        lines.append("## Resource Changes")
        for uri in diff.added_resources:
            lines.append(f"- ➕ `{uri}`")
        for uri in diff.removed_resources:
            lines.append(f"- ➖ `{uri}`")
        lines.append("")

    if diff.added_prompts or diff.removed_prompts:
        lines.append("## Prompt Changes")
        for name in diff.added_prompts:
            lines.append(f"- ➕ `{name}`")
        for name in diff.removed_prompts:
            lines.append(f"- ➖ `{name}`")
        lines.append("")

    if (
        not diff.breaking_changes
        and not diff.added_tools
        and not diff.removed_tools
        and not diff.tool_changes
        and not diff.added_resources
        and not diff.removed_resources
        and not diff.added_prompts
        and not diff.removed_prompts
        and diff.baseline_protocol_version == diff.current_protocol_version
    ):
        lines.append("No tool, resource, prompt, or protocol changes detected.")

    return "\n".join(lines).rstrip() + "\n"
