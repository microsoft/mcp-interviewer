"""Cross-provider (Anthropic, Google Gemini) compatibility constraints."""

from collections.abc import Generator

from pydantic import HttpUrl

from ..compatibility import (
    DEFAULT_PROVIDER_SPECS,
    ProviderCompatibilitySpec,
    evaluate_provider_compatibility,
)
from ..models import ServerScoreCard
from .base import Constraint, ConstraintViolation, Severity, SourceUrl


def _find_provider_spec(provider_prefix: str) -> ProviderCompatibilitySpec:
    for spec in DEFAULT_PROVIDER_SPECS:
        if spec.provider.startswith(provider_prefix):
            return spec
    raise RuntimeError(f"Missing provider spec starting with '{provider_prefix}'")


class _ProviderCompatibilityConstraint(Constraint):
    """Base constraint delegating static provider checks to compatibility.py."""

    _provider_prefix: str

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        spec = _find_provider_spec(cls._provider_prefix)
        return [HttpUrl(url) for url in spec.sources]

    def test(
        self, server: ServerScoreCard
    ) -> Generator[ConstraintViolation, None, None]:
        spec = _find_provider_spec(self._provider_prefix)
        result = evaluate_provider_compatibility(server, spec)

        for check in (result.tool_count, result.tool_names, result.tool_schemas):
            if check.status == "pass":
                continue
            severity = Severity.CRITICAL if check.status == "fail" else Severity.WARNING
            for detail in check.details:
                yield ConstraintViolation(self, detail, severity=severity)


class AnthropicCompatibilityConstraint(_ProviderCompatibilityConstraint):
    """Validates MCP server tool definitions against Anthropic (Claude) limits."""

    _provider_prefix = "Anthropic"

    @classmethod
    def cli_name(cls) -> str:
        return "anthropic"

    @classmethod
    def cli_code(cls) -> str:
        return "AN"


class GeminiCompatibilityConstraint(_ProviderCompatibilityConstraint):
    """Validates MCP server tool definitions against Google (Gemini) limits."""

    _provider_prefix = "Google"

    @classmethod
    def cli_name(cls) -> str:
        return "gemini"

    @classmethod
    def cli_code(cls) -> str:
        return "GM"
