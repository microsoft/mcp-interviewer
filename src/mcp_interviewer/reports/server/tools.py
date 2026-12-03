"""Tools report generation."""

import json

from ...models import ServerScoreCard
from ..base import BaseReport


class ToolsReport(BaseReport):
    """Report for tools information."""

    @classmethod
    def cli_name(cls) -> str:
        return "tools"

    @classmethod
    def cli_code(cls) -> str:
        return "T"

    def __init__(self, scorecard: ServerScoreCard):
        """Initialize and build the tools report."""
        super().__init__(scorecard)
        self._build()

    def _build(self):
        """Build the tools section."""
        self.add_available_tools()

    def add_available_tools(self) -> "ToolsReport":
        """Add list of available tools with full details."""
        self.add_title("Tools", 2)
        self.start_collapsible("Toggle details")

        if not self._scorecard.tools:
            self.add_text("_No tools available_")
            self.add_blank_line()
            self.end_collapsible()
            return self

        for tool in self._scorecard.tools:
            # Add anchor for linking (outside collapsible)
            self.add_text(f'<a id="tool-{tool.name}"></a>')
            display_title = tool.title or (
                tool.annotations.title if tool.annotations else None
            )
            heading = (
                f"{tool.name} ({display_title})" if display_title else f"{tool.name}"
            )
            self.add_title(heading, 3)

            # Start collapsible for tool details
            if self._options.use_collapsible:
                self.add_text("<details>")
                self.add_text("<summary>Toggle tool details</summary>")
                self.add_blank_line()

            # Tool annotations
            if tool.annotations is not None:
                badges: list[str] = []
                if tool.annotations.read_only_hint is not None:
                    badges.append(
                        f"readOnlyHint=`{str(tool.annotations.read_only_hint).lower()}`"
                    )
                if tool.annotations.destructive_hint is not None:
                    badges.append(
                        f"destructiveHint=`{str(tool.annotations.destructive_hint).lower()}`"
                    )
                if tool.annotations.idempotent_hint is not None:
                    badges.append(
                        f"idempotentHint=`{str(tool.annotations.idempotent_hint).lower()}`"
                    )
                if tool.annotations.open_world_hint is not None:
                    badges.append(
                        f"openWorldHint=`{str(tool.annotations.open_world_hint).lower()}`"
                    )
                if badges:
                    self.add_text(f"**Annotations:** {', '.join(badges)}")
                    self.add_blank_line()

            if tool.execution is not None and tool.execution.task_support:
                self.add_text(f"**Task Support:** `{tool.execution.task_support}`")
                self.add_blank_line()

            if tool.icons:
                icon_srcs = ", ".join(f"`{icon.src}`" for icon in tool.icons)
                self.add_text(f"**Icons:** {icon_srcs}")
                self.add_blank_line()

            if isinstance(tool.meta, dict) and "ui" in tool.meta:
                self.add_text("**MCP App UI Metadata:**")
                self.add_code_block(json.dumps(tool.meta["ui"], indent=2), "json")

            # Tool description
            if tool.description:
                self.add_text("**Description:**")
                self.add_code_block(tool.description)

            # Input schema
            self.add_text("**Input Schema:**")
            if tool.input_schema:
                self.add_code_block(json.dumps(tool.input_schema, indent=2), "json")
            else:
                self.add_text("_No Input Schema_")

            # Output schema
            self.add_text("**Output Schema:**")
            if tool.output_schema:
                self.add_code_block(json.dumps(tool.output_schema, indent=2), "json")
            else:
                self.add_text("_No Output Schema_")

            # End collapsible for tool details
            if self._options.use_collapsible:
                self.add_text("</details>")
                self.add_blank_line()

        self.end_collapsible()
        return self
