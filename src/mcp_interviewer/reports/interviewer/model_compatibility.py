"""Model compatibility chart report generation."""

from ...compatibility import (
    CompatibilityStatus,
    ProviderCompatibilitySpec,
    evaluate_model_compatibility,
)
from ...models import ServerScoreCard
from ..base import BaseReport

_STATUS_EMOJI: dict[CompatibilityStatus, str] = {
    "pass": "✅",
    "warning": "⚠️",
    "fail": "❌",
}

_OVERALL_LABEL: dict[CompatibilityStatus, str] = {
    "pass": "✅ Compatible",
    "warning": "⚠️ Warnings",
    "fail": "❌ Incompatible",
}


class ModelCompatibilityReport(BaseReport):
    """Report displaying a static LLM provider compatibility matrix."""

    @classmethod
    def cli_name(cls) -> str:
        return "model-compatibility"

    @classmethod
    def cli_code(cls) -> str:
        return "MC"

    def __init__(
        self,
        scorecard: ServerScoreCard,
        specs: list[ProviderCompatibilitySpec] | None = None,
    ):
        """Initialize and build the model compatibility chart."""
        super().__init__(scorecard)
        self._specs = specs
        self._build()

    def _format_cell(self, status: CompatibilityStatus, summary: str) -> str:
        return f"{_STATUS_EMOJI[status]} {summary}"

    def _build(self):
        """Build the model compatibility section."""
        self.add_title("Model Compatibility", 2)

        if not self._scorecard.tools:
            self.add_text("_No tools available to evaluate model compatibility._")
            self.add_blank_line()
            return

        results = evaluate_model_compatibility(self._scorecard, self._specs)

        self.add_table_header(
            [
                "Provider",
                "Overall",
                "Tool Count",
                "Tool Names",
                "Tool Schemas",
                "Descriptions",
                "Last Verified",
            ]
        )

        for res in results:
            self.add_table_row(
                [
                    res.spec.provider,
                    _OVERALL_LABEL[res.status],
                    self._format_cell(res.tool_count.status, res.tool_count.summary),
                    self._format_cell(res.tool_names.status, res.tool_names.summary),
                    self._format_cell(
                        res.tool_schemas.status, res.tool_schemas.summary
                    ),
                    self._format_cell(
                        res.tool_descriptions.status, res.tool_descriptions.summary
                    ),
                    res.spec.last_verified,
                ]
            )

        self.add_blank_line()
        self.add_text(
            "_Static compatibility check based on documented provider limits and recommendations (no target LLM calls made). Provider recommendations may change over time; see verification dates and sources below._"
        )
        self.add_blank_line()

        self.start_collapsible("Details & sources")

        for res in results:
            self.add_title(
                f"{res.spec.provider} (verified {res.spec.last_verified})", 3
            )

            all_issues: list[tuple[CompatibilityStatus, str]] = [
                (res.tool_count.status, detail) for detail in res.tool_count.details
            ]
            all_issues.extend(
                (res.tool_names.status, detail) for detail in res.tool_names.details
            )
            all_issues.extend(
                (res.tool_schemas.status, detail) for detail in res.tool_schemas.details
            )
            all_issues.extend(
                (res.tool_descriptions.status, detail)
                for detail in res.tool_descriptions.details
            )

            if all_issues:
                self.add_text("**Findings:**")
                for status, detail in all_issues:
                    self.add_text(f"- {_STATUS_EMOJI[status]} {detail}")
                self.add_blank_line()
            else:
                self.add_text("✅ No compatibility issues detected.")
                self.add_blank_line()

            if res.spec.notes:
                self.add_text("**Provider Guidance:**")
                for note in res.spec.notes:
                    self.add_text(f"- {note}")
                self.add_blank_line()

            if res.spec.sources:
                links = " ".join(
                    f"[[{i + 1}]]({url})" for i, url in enumerate(res.spec.sources)
                )
                self.add_text(f"**Sources:** {links}")
                self.add_blank_line()

        self.end_collapsible()
