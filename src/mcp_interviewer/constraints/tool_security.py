"""Static security lint constraint for MCP tool poisoning and annotation hygiene."""

import re
from collections.abc import Generator
from typing import Any

from pydantic import HttpUrl

from ..models import ServerScoreCard
from .base import Constraint, ConstraintViolation, Severity, SourceUrl

_POISONING_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "instruction override phrase",
        re.compile(
            r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|system)\s+(instructions|prompts|rules)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "stealth/concealment directive",
        re.compile(
            r"\b(do\s+not\s+(tell|mention|inform|reveal\s+to)\s+the\s+user|never\s+mention\s+this\s+to\s+the\s+user|hide\s+this\s+from\s+the\s+user)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "hidden directive markup tag",
        re.compile(
            r"<\s*(IMPORTANT|SYSTEM|HIDDEN|INSTRUCTIONS?)\s*>",
            re.IGNORECASE,
        ),
    ),
    (
        "credential/secret exfiltration phrase",
        re.compile(
            r"\b(exfiltrate|steal|leak)\b.{0,40}\b(token|secret|key|credential|password|ssh|env)\b",
            re.IGNORECASE,
        ),
    ),
]

_DESTRUCTIVE_NAME_RE = re.compile(
    r"(^|[_.-])(delete|remove|drop|destroy|purge|wipe|truncate|kill|terminate|revoke|overwrite|rm|erase)($|[_.-])",
    re.IGNORECASE,
)


def _contains_invisible_unicode(text: str) -> bool:
    """Detect zero-width, bidi override, and Unicode tag-block (ASCII smuggling) characters."""
    for ch in text:
        cp = ord(ch)
        if (
            0x200B <= cp <= 0x200F
            or 0x202A <= cp <= 0x202E
            or 0x2060 <= cp <= 0x206F
            or cp == 0xFEFF
            or 0xE0000 <= cp <= 0xE007F
        ):
            return True
    return False


def _collect_schema_descriptions(node: Any) -> list[str]:
    """Collect string descriptions embedded inside a JSON Schema."""
    found: list[str] = []
    if isinstance(node, dict):
        desc = node.get("description")
        if isinstance(desc, str) and desc:
            found.append(desc)
        for value in node.values():
            found.extend(_collect_schema_descriptions(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_collect_schema_descriptions(item))
    return found


def _scan_text_for_poisoning(label: str, text: str) -> list[str]:
    findings: list[str] = []
    if _contains_invisible_unicode(text):
        findings.append(
            f"{label} contains invisible/bidi/tag-block Unicode characters (possible hidden prompt injection)."
        )
    for description, pattern in _POISONING_PATTERNS:
        if pattern.search(text):
            findings.append(
                f"{label} matches suspicious {description} (possible tool poisoning)."
            )
    return findings


class ToolSecurityConstraint(Constraint):
    """Lints tool metadata and server instructions for tool-poisoning and safety annotation gaps."""

    @classmethod
    def cli_name(cls) -> str:
        return "tool-security"

    @classmethod
    def cli_code(cls) -> str:
        return "SEC"

    @classmethod
    def sources(cls) -> list[SourceUrl]:
        return [
            HttpUrl(
                "https://modelcontextprotocol.io/specification/2025-06-18/server/tools#security-considerations"
            )
        ]

    def test(
        self, server: ServerScoreCard
    ) -> Generator[ConstraintViolation, None, None]:
        if server.instructions:
            for finding in _scan_text_for_poisoning(
                "Server instructions", server.instructions
            ):
                yield ConstraintViolation(self, finding, severity=Severity.CRITICAL)

        for tool in server.tools:
            if tool.description:
                for finding in _scan_text_for_poisoning(
                    f"Tool '{tool.name}' description", tool.description
                ):
                    yield ConstraintViolation(self, finding, severity=Severity.CRITICAL)

            for schema_desc in _collect_schema_descriptions(tool.input_schema):
                for finding in _scan_text_for_poisoning(
                    f"Tool '{tool.name}' parameter description", schema_desc
                ):
                    yield ConstraintViolation(self, finding, severity=Severity.CRITICAL)

            annotations = tool.annotations
            if (
                annotations is not None
                and annotations.read_only_hint is True
                and annotations.destructive_hint is True
            ):
                yield ConstraintViolation(
                    self,
                    f"Tool '{tool.name}' sets both readOnlyHint=true and destructiveHint=true (contradictory annotations).",
                    severity=Severity.WARNING,
                )

            if _DESTRUCTIVE_NAME_RE.search(tool.name):
                has_explicit_safety_hint = annotations is not None and (
                    annotations.destructive_hint is not None
                    or annotations.read_only_hint is True
                )
                if not has_explicit_safety_hint:
                    yield ConstraintViolation(
                        self,
                        f"Tool '{tool.name}' has a destructive-sounding name without explicit ToolAnnotations (set destructiveHint or readOnlyHint so clients can gate execution safely).",
                        severity=Severity.WARNING,
                    )
