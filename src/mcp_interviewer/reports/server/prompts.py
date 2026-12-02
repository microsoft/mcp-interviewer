"""Prompts report generation."""

import json

from ...models import ServerScoreCard
from ..base import BaseReport
from ..utils import format_prompt_messages


class PromptsReport(BaseReport):
    """Report for prompts information."""

    @classmethod
    def cli_name(cls) -> str:
        return "prompts"

    @classmethod
    def cli_code(cls) -> str:
        return "P"

    def __init__(self, scorecard: ServerScoreCard):
        """Initialize and build the prompts report."""
        super().__init__(scorecard)
        self._build()

    def _build(self):
        """Build the prompts section."""
        self.add_title("Available Prompts", 2)
        self.start_collapsible("Toggle details")

        if not self._scorecard.prompts:
            self.add_text("_No prompts available_")
            self.add_blank_line()
            self.end_collapsible()
            return

        fetched_by_name = {
            fetched.name: fetched for fetched in self._scorecard.fetched_prompts
        }

        for prompt in self._scorecard.prompts:
            # Add anchor for linking (outside collapsible)
            self.add_text(f'<a id="prompt-{prompt.name}"></a>')
            self.add_title(f"{prompt.name}", 3)

            # Start collapsible for prompt details
            if self._options.use_collapsible:
                self.add_text("<details>")
                self.add_text("<summary>Toggle prompt details</summary>")
                self.add_blank_line()

            # Prompt description
            if prompt.description:
                self.add_text(f"**Description:** {prompt.description}")
                self.add_blank_line()

            # Arguments if present
            if prompt.arguments:
                self.add_text("**Arguments:**")
                for arg in prompt.arguments:
                    self.add_text(
                        f"- **{arg.name}**: {arg.description if arg.description else 'No description'}"
                    )
                    if arg.required:
                        self.add_text("  - Required: ✅")
                    else:
                        self.add_text("  - Required: ❌")
                self.add_blank_line()

            # Fetched prompt content if available
            fetched = fetched_by_name.get(prompt.name)
            if fetched is not None:
                if fetched.arguments:
                    self.add_text("**Generated Arguments (🤖):**")
                    self.add_code_block(json.dumps(fetched.arguments, indent=2), "json")
                    self.add_blank_line()
                if fetched.result is not None:
                    self.add_text("**Fetched Prompt:** ✅")
                    self.add_blank_line()
                    if (
                        fetched.result.description
                        and fetched.result.description != prompt.description
                    ):
                        self.add_text(
                            f"**Returned Description:** {fetched.result.description}"
                        )
                        self.add_blank_line()
                    for idx, (role, content_block) in enumerate(
                        format_prompt_messages(fetched.result), 1
                    ):
                        self.add_text(f"**Message {idx} (`{role}`):**")
                        self.add_code_block(content_block)
                        self.add_blank_line()
                elif fetched.exception is not None:
                    self.add_text("**Fetch Error:** ❌")
                    self.add_blank_line()
                    self.add_code_block(fetched.exception)
                    self.add_blank_line()

            # End collapsible for prompt details
            if self._options.use_collapsible:
                self.add_text("</details>")
                self.add_blank_line()

        self.end_collapsible()
