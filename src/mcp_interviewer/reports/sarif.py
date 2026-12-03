"""SARIF 2.1.0 report generator for MCP Interviewer constraint violations."""

from __future__ import annotations

import json
from typing import Any

from .._version import __version__
from ..constraints.base import Constraint, ConstraintViolation, Severity
from ..models import ServerScoreCard

SARIF_SCHEMA_URL = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_INFO_URI = "https://github.com/microsoft/mcp-interviewer"


def _severity_to_sarif_level(severity: Severity) -> str:
    if severity == Severity.CRITICAL:
        return "error"
    return "warning"


def _build_rule(constraint_cls: type[Constraint]) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "id": constraint_cls.cli_code(),
        "name": constraint_cls.cli_name(),
        "shortDescription": {"text": constraint_cls.cli_name()},
    }
    sources = constraint_cls.sources()
    if sources:
        rule["helpUri"] = str(sources[0])
    return rule


def build_sarif_report(
    scorecard: ServerScoreCard,
    violations: list[ConstraintViolation],
    constraint_classes: list[type[Constraint]] | None = None,
    artifact_uri: str = "mcp-interview.json",
) -> dict[str, Any]:
    """Build a SARIF 2.1.0 document from constraint violations."""
    rules_by_id: dict[str, dict[str, Any]] = {}
    for cls in constraint_classes or []:
        code = cls.cli_code()
        if code not in rules_by_id:
            rules_by_id[code] = _build_rule(cls)

    results: list[dict[str, Any]] = []
    server_name = (
        scorecard.server_info.name
        if scorecard.server_info is not None
        else "mcp-server"
    )
    for violation in violations:
        constraint_cls = type(violation.constraint)
        rule_id = constraint_cls.cli_code()
        if rule_id not in rules_by_id:
            rules_by_id[rule_id] = _build_rule(constraint_cls)

        results.append(
            {
                "ruleId": rule_id,
                "level": _severity_to_sarif_level(violation.severity),
                "message": {"text": violation.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": artifact_uri},
                        },
                        "logicalLocations": [
                            {
                                "name": server_name,
                                "kind": "module",
                            }
                        ],
                    }
                ],
            }
        )

    return {
        "$schema": SARIF_SCHEMA_URL,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "mcp-interviewer",
                        "version": __version__,
                        "informationUri": TOOL_INFO_URI,
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": results,
            }
        ],
    }


def serialize_sarif_report(
    scorecard: ServerScoreCard,
    violations: list[ConstraintViolation],
    constraint_classes: list[type[Constraint]] | None = None,
    artifact_uri: str = "mcp-interview.json",
) -> str:
    """Serialize a SARIF 2.1.0 report as formatted JSON."""
    payload = build_sarif_report(
        scorecard,
        violations,
        constraint_classes=constraint_classes,
        artifact_uri=artifact_uri,
    )
    return json.dumps(payload, indent=2) + "\n"
