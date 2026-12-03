"""Capabilities and feature counts report generation."""

from ...models import ServerScoreCard
from ..base import BaseReport


class CapabilitiesReport(BaseReport):
    """Report for server capabilities and feature counts."""

    @classmethod
    def cli_name(cls) -> str:
        return "capabilities"

    @classmethod
    def cli_code(cls) -> str:
        return "CAP"

    def __init__(self, scorecard: ServerScoreCard):
        """Initialize and build the capabilities report."""
        super().__init__(scorecard)
        self._build()

    def _build(self):
        """Build the capabilities section."""
        self.add_capabilities_table()

    def add_capabilities_table(self) -> "CapabilitiesReport":
        """Add capabilities summary table with counts."""
        # Never collapse this section - always show the table
        self.add_title("Server Capabilities", 2)

        capabilities = self._scorecard.capabilities

        self.add_table_header(["Feature", "Supported", "Count", "Additional Features"])

        # Tools capability
        if capabilities.tools:
            details = []
            if capabilities.tools.list_changed:
                details.append("listChanged")
            details_str = ", ".join(details) if details else ""
            self.add_table_row(
                ["Tools", "✅", str(len(self._scorecard.tools)), details_str]
            )
        else:
            self.add_table_row(["Tools", "❌", str(len(self._scorecard.tools)), ""])

        # Resources capability
        if capabilities.resources:
            details = []
            if capabilities.resources.subscribe:
                details.append("subscribe")
            if capabilities.resources.list_changed:
                details.append("listChanged")
            details_str = ", ".join(details) if details else ""
            self.add_table_row(
                ["Resources", "✅", str(len(self._scorecard.resources)), details_str]
            )
            self.add_table_row(
                [
                    "Resource Templates",
                    "✅",
                    str(len(self._scorecard.resource_templates)),
                    "",
                ]
            )
        else:
            self.add_table_row(
                ["Resources", "❌", str(len(self._scorecard.resources)), ""]
            )
            self.add_table_row(
                [
                    "Resource Templates",
                    "❌",
                    str(len(self._scorecard.resource_templates)),
                    "",
                ]
            )

        # Prompts capability
        if capabilities.prompts:
            details = []
            if capabilities.prompts.list_changed:
                details.append("listChanged")
            details_str = ", ".join(details) if details else ""
            self.add_table_row(
                ["Prompts", "✅", str(len(self._scorecard.prompts)), details_str]
            )
        else:
            self.add_table_row(["Prompts", "❌", str(len(self._scorecard.prompts)), ""])

        # Logging capability
        if capabilities.logging:
            self.add_table_row(["Logging", "✅", "", ""])
        else:
            self.add_table_row(["Logging", "❌", "", ""])

        # Completions capability
        if capabilities.completions:
            self.add_table_row(["Completions", "✅", "", ""])
        else:
            self.add_table_row(["Completions", "❌", "", ""])

        # Tasks capability (MCP Tasks extension)
        if capabilities.tasks:
            task_details: list[str] = []
            if capabilities.tasks.list:
                task_details.append("list")
            if capabilities.tasks.cancel:
                task_details.append("cancel")
            if capabilities.tasks.requests:
                task_details.append("requests")
            self.add_table_row(["Tasks", "✅", "", ", ".join(task_details)])

        # MCP Apps detection (ui:// resources, tool._meta.ui, or io.modelcontextprotocol/ui extension)
        ui_resources = [
            r for r in self._scorecard.resources if r.uri.startswith("ui://")
        ]
        ui_tools = [
            t
            for t in self._scorecard.tools
            if isinstance(t.meta, dict) and "ui" in t.meta
        ]
        has_ui_extension = bool(
            capabilities.extensions
            and any("ui" in ext_name.lower() for ext_name in capabilities.extensions)
        )
        if ui_resources or ui_tools or has_ui_extension:
            app_details: list[str] = []
            if ui_resources:
                app_details.append(f"{len(ui_resources)} ui:// resource(s)")
            if ui_tools:
                app_details.append(f"{len(ui_tools)} UI-linked tool(s)")
            self.add_table_row(
                ["MCP Apps (UI)", "✅", str(len(ui_resources)), ", ".join(app_details)]
            )

        # Declared protocol extensions
        if capabilities.extensions:
            for ext_name, ext_config in capabilities.extensions.items():
                details_str = (
                    ", ".join(str(k) for k in ext_config.keys())
                    if isinstance(ext_config, dict) and ext_config
                    else ""
                )
                self.add_table_row([f"Extension: {ext_name}", "✅", "", details_str])

        # Experimental features
        if capabilities.experimental:
            for feature, additional_features in capabilities.experimental.items():
                details_str = (
                    ", ".join(str(v) for v in additional_features.values())
                    if isinstance(additional_features, dict) and additional_features
                    else ""
                )
                self.add_table_row([f"{feature} (experimental)", "✅", "", details_str])

        self.add_blank_line()
        # No end_collapsible since we never start one
        return self
