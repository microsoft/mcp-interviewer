"""Resource templates report generation."""

import json

from ...models import ServerScoreCard
from ..base import BaseReport
from ..utils import format_resource_contents


class ResourceTemplatesReport(BaseReport):
    """Report for resource templates information."""

    @classmethod
    def cli_name(cls) -> str:
        return "resource-templates"

    @classmethod
    def cli_code(cls) -> str:
        return "RT"

    def __init__(self, scorecard: ServerScoreCard):
        """Initialize and build the resource templates report."""
        super().__init__(scorecard)
        self._build()

    def _build(self):
        """Build the resource templates section."""
        self.add_title("Resource Templates", 2)
        self.start_collapsible("Toggle details")

        if not self._scorecard.resource_templates:
            self.add_text("_No resource templates available_")
            self.add_blank_line()
            self.end_collapsible()
            return

        fetched_by_template = {
            (fetched.name, fetched.uri_template): fetched
            for fetched in self._scorecard.fetched_resource_templates
        }

        for template in self._scorecard.resource_templates:
            # Add anchor for linking (outside collapsible)
            self.add_text(f'<a id="resource-template-{template.name}"></a>')
            self.add_title(f"{template.name}", 3)

            # Start collapsible for template details
            if self._options.use_collapsible:
                self.add_text("<details>")
                self.add_text("<summary>Toggle template details</summary>")
                self.add_blank_line()

            # Template URI pattern
            self.add_text(f"**URI Template:** `{template.uri_template}`")
            self.add_blank_line()

            # Template description
            if template.description:
                self.add_text(f"**Description:** {template.description}")
                self.add_blank_line()

            # MIME type
            if template.mime_type:
                self.add_text(f"**MIME Type:** {template.mime_type}")
                self.add_blank_line()

            # Annotations if present
            if template.annotations:
                self.add_text("**Annotations:**")
                annotations_json = (
                    template.annotations.model_dump_json(
                        indent=2, exclude_none=True, by_alias=True
                    )
                    if hasattr(template.annotations, "model_dump_json")
                    else json.dumps(template.annotations, indent=2)
                )
                self.add_code_block(annotations_json, "json")
                self.add_blank_line()

            # Fetched template content if available
            fetched = fetched_by_template.get((template.name, template.uri_template))
            if fetched is not None:
                if fetched.arguments:
                    self.add_text("**Generated Arguments (🤖):**")
                    self.add_code_block(json.dumps(fetched.arguments, indent=2), "json")
                    self.add_blank_line()
                self.add_text(f"**Resolved URI:** `{fetched.uri}`")
                self.add_blank_line()
                if fetched.result is not None:
                    self.add_text("**Fetched Content:** ✅")
                    self.add_blank_line()
                    for block in format_resource_contents(fetched.result):
                        self.add_code_block(block)
                        self.add_blank_line()
                elif fetched.exception is not None:
                    self.add_text("**Fetch Error:** ❌")
                    self.add_blank_line()
                    self.add_code_block(fetched.exception)
                    self.add_blank_line()

            # End collapsible for template details
            if self._options.use_collapsible:
                self.add_text("</details>")
                self.add_blank_line()

        self.end_collapsible()
