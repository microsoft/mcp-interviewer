"""Resources report generation."""

import json

from ...models import ServerScoreCard
from ..base import BaseReport
from ..utils import format_resource_contents


class ResourcesReport(BaseReport):
    """Report for resources information."""

    @classmethod
    def cli_name(cls) -> str:
        return "resources"

    @classmethod
    def cli_code(cls) -> str:
        return "R"

    def __init__(self, scorecard: ServerScoreCard):
        """Initialize and build the resources report."""
        super().__init__(scorecard)
        self._build()

    def _build(self):
        """Build the resources section."""
        self.add_title("Resources", 2)
        self.start_collapsible("Toggle details")

        if not self._scorecard.resources:
            self.add_text("_No resources available_")
            self.add_blank_line()
            self.end_collapsible()
            return

        fetched_by_uri = {
            fetched.uri: fetched for fetched in self._scorecard.fetched_resources
        }

        for resource in self._scorecard.resources:
            # Add anchor for linking (outside collapsible)
            self.add_text(f'<a id="resource-{resource.name}"></a>')
            self.add_title(f"{resource.name}", 3)

            # Start collapsible for resource details
            if self._options.use_collapsible:
                self.add_text("<details>")
                self.add_text("<summary>Toggle resource details</summary>")
                self.add_blank_line()

            # Resource URI
            self.add_text(f"**URI:** `{resource.uri}`")
            self.add_blank_line()

            # Resource description
            if resource.description:
                self.add_text(f"**Description:** {resource.description}")
                self.add_blank_line()

            # Resource mime type
            if resource.mime_type:
                self.add_text(f"**MIME Type:** {resource.mime_type}")
                self.add_blank_line()

            # Annotations if present
            if resource.annotations:
                self.add_text("**Annotations:**")
                annotations_json = (
                    resource.annotations.model_dump_json(
                        indent=2, exclude_none=True, by_alias=True
                    )
                    if hasattr(resource.annotations, "model_dump_json")
                    else json.dumps(resource.annotations, indent=2)
                )
                self.add_code_block(annotations_json, "json")
                self.add_blank_line()

            # Fetched content if available
            fetched = fetched_by_uri.get(str(resource.uri))
            if fetched is not None:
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

            # End collapsible for resource details
            if self._options.use_collapsible:
                self.add_text("</details>")
                self.add_blank_line()

        self.end_collapsible()
