"""Concise stdout summary renderer for completed MCP interviews."""

from __future__ import annotations

from pathlib import Path

from .constraints.base import ConstraintViolation, Severity
from .models import ServerScoreCard
from .statistics.tool import compute_server_context_budget_tokens


def format_terminal_summary(
    scorecard: ServerScoreCard,
    violations: list[ConstraintViolation],
    output_paths: list[Path],
) -> str:
    """Format a compact, scannable stdout summary of an interview run."""
    server_name = (
        scorecard.server_info.name if scorecard.server_info is not None else "unknown"
    )
    server_version = (
        scorecard.server_info.version
        if scorecard.server_info is not None
        else "unknown"
    )
    protocol = scorecard.protocol_version or "unknown"

    critical_count = sum(1 for v in violations if v.severity == Severity.CRITICAL)
    warning_count = sum(1 for v in violations if v.severity == Severity.WARNING)

    budget_tokens = compute_server_context_budget_tokens(scorecard.tools)
    pct_128k = (budget_tokens / 128_000) * 100
    pct_200k = (budget_tokens / 200_000) * 100

    lines = [
        f"MCP Interview Summary — {server_name} {server_version} (protocol {protocol})",
        (
            f"  Inventory:      {len(scorecard.tools)} tools, "
            f"{len(scorecard.resources)} resources, "
            f"{len(scorecard.resource_templates)} templates, "
            f"{len(scorecard.prompts)} prompts"
        ),
        (
            f"  Context budget: ~{budget_tokens:,} tokens "
            f"({pct_128k:.1f}% of 128k / {pct_200k:.1f}% of 200k)"
        ),
    ]

    if critical_count == 0 and warning_count == 0:
        lines.append("  Constraints:    PASS (0 critical, 0 warning)")
    else:
        status = "FAIL" if critical_count > 0 else "WARN"
        lines.append(
            f"  Constraints:    {status} ({critical_count} critical, {warning_count} warning)"
        )

    ft = scorecard.functional_test_scorecard
    if ft is not None:
        total_steps = len(ft.steps)
        succeeded = sum(
            1
            for s in ft.steps
            if s.exception is None
            and (s.tool_output is None or not s.tool_output.is_error)
        )
        schema_failures = sum(
            1
            for s in ft.steps
            if s.output_schema_validation is not None
            and not s.output_schema_validation.valid
        )
        ft_line = f"  Functional test:{' '}{succeeded}/{total_steps} steps succeeded"
        if schema_failures:
            ft_line += f" ({schema_failures} outputSchema validation failure(s))"
        lines.append(ft_line)

    if output_paths:
        formatted_paths = ", ".join(str(p) for p in output_paths)
        lines.append(f"  Reports:        {formatted_paths}")

    return "\n".join(lines)
