"""Context-budget constraint for upfront MCP tool definition token cost."""

from collections.abc import Generator

from pydantic import HttpUrl

from ..models import ServerScoreCard
from ..statistics.tool import compute_server_context_budget_tokens
from .base import Constraint, ConstraintViolation, Severity, SourceUrl


class ContextBudgetConstraint(Constraint):
    """Checks total upfront context-window token footprint of tool definitions and instructions."""

    WARNING_TOKENS = 10_000
    CRITICAL_TOKENS = 50_000

    @classmethod
    def cli_name(cls) -> str:
        return "context-budget"

    @classmethod
    def cli_code(cls) -> str:
        return "CB"

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        return [
            HttpUrl(
                "https://platform.claude.com/docs/en/agents-and-tools/tool-use/manage-tool-context"
            ),
            HttpUrl("https://developers.openai.com/api/docs/guides/function-calling"),
        ]

    def test(
        self, server: ServerScoreCard
    ) -> Generator[ConstraintViolation, None, None]:
        total_tokens = compute_server_context_budget_tokens(
            server.tools, server.instructions
        )
        if total_tokens > self.CRITICAL_TOKENS:
            yield ConstraintViolation(
                self,
                f"Server upfront tool definitions and instructions consume {total_tokens:,} tokens (exceeds {self.CRITICAL_TOKENS:,} token critical budget). Consider splitting tools, trimming schemas/descriptions, or using deferred tool loading.",
                severity=Severity.CRITICAL,
            )
        elif total_tokens > self.WARNING_TOKENS:
            yield ConstraintViolation(
                self,
                f"Server upfront tool definitions and instructions consume {total_tokens:,} tokens (exceeds {self.WARNING_TOKENS:,} token warning budget). Consider leaner descriptions or deferred tool loading.",
                severity=Severity.WARNING,
            )
