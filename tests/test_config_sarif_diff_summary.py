"""Tests for mcp.json config loading, SARIF 2.1.0 output, diff subcommand, and terminal summary."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from mcp.types import Implementation, ServerCapabilities, Tool, ToolAnnotations

from mcp_interviewer.cli import _run_diff_cli, cli
from mcp_interviewer.config import load_server_params_from_config
from mcp_interviewer.constraints.base import ConstraintViolation, Severity
from mcp_interviewer.constraints.mcp_spec import MCPSpecConstraint
from mcp_interviewer.constraints.tool_security import ToolSecurityConstraint
from mcp_interviewer.diff import diff_scorecards, format_diff_markdown
from mcp_interviewer.main import amain
from mcp_interviewer.models import (
    ServerScoreCard,
    SseServerParameters,
    StdioServerParameters,
    StreamableHttpServerParameters,
)
from mcp_interviewer.reports.sarif import build_sarif_report
from mcp_interviewer.summary import format_terminal_summary


def _make_scorecard(
    tools: list[Tool] | None = None,
    *,
    protocol_version: str = "2026-07-28",
    version: str = "1.0.0",
    params: StdioServerParameters | StreamableHttpServerParameters | None = None,
) -> ServerScoreCard:
    return ServerScoreCard(
        parameters=params or StdioServerParameters(command="echo", args=[]),
        protocol_version=protocol_version,
        capabilities=ServerCapabilities(),
        server_info=Implementation(name="demo-srv", version=version),
        tools=tools or [],
        resources=[],
        resource_templates=[],
        prompts=[],
        model="N/A",
        tool_scorecards=[],
        functional_test_scorecard=None,
    )


def test_load_vscode_and_claude_mcp_json_configs(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DEMO_API_TOKEN", "secret-xyz")

    vscode_cfg = tmp_path / "vscode-mcp.json"
    vscode_cfg.write_text(
        json.dumps(
            {
                "servers": {
                    "local": {
                        "type": "stdio",
                        "command": "uvx",
                        "args": ["mcp-server-fetch"],
                        "env": {"API_KEY": "${env:DEMO_API_TOKEN}"},
                        "cwd": "/tmp",
                    },
                    "remote": {
                        "type": "http",
                        "url": "https://mcp.example.com/mcp",
                        "headers": {"Authorization": "Bearer ${env:DEMO_API_TOKEN}"},
                    },
                    "legacy-sse": {
                        "type": "sse",
                        "url": "https://mcp.example.com/sse",
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="multiple servers"):
        load_server_params_from_config(vscode_cfg)

    local = load_server_params_from_config(
        vscode_cfg, "local", extra_env=["EXTRA=1"], cwd_override="/work"
    )
    assert isinstance(local, StdioServerParameters)
    assert local.command == "uvx"
    assert local.args == ["mcp-server-fetch"]
    assert local.env == {"API_KEY": "secret-xyz", "EXTRA": "1"}
    assert local.cwd == "/work"

    remote = load_server_params_from_config(
        vscode_cfg, "remote", extra_headers=["X-Test=yes"], oauth=True
    )
    assert isinstance(remote, StreamableHttpServerParameters)
    assert remote.headers == {
        "Authorization": "Bearer secret-xyz",
        "X-Test": "yes",
    }
    assert remote.oauth is True

    sse = load_server_params_from_config(vscode_cfg, "legacy-sse")
    assert isinstance(sse, SseServerParameters)

    # Single-server Claude Desktop / Cursor format auto-selects without --server
    claude_cfg = tmp_path / "claude.json"
    claude_cfg.write_text(
        json.dumps(
            {"mcpServers": {"only-one": {"command": "npx", "args": ["-y", "demo-mcp"]}}}
        ),
        encoding="utf-8",
    )
    only = load_server_params_from_config(claude_cfg)
    assert isinstance(only, StdioServerParameters)
    assert only.command == "npx"
    assert only.args == ["-y", "demo-mcp"]


def test_load_config_errors_on_missing_env_or_stdio_oauth(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("MISSING_VAR_XYZ", raising=False)
    cfg = tmp_path / "mcp.json"
    cfg.write_text(
        json.dumps(
            {
                "servers": {
                    "srv": {
                        "command": "echo",
                        "env": {"TOKEN": "${env:MISSING_VAR_XYZ}"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="MISSING_VAR_XYZ"):
        load_server_params_from_config(cfg)

    cfg.write_text(
        json.dumps({"servers": {"srv": {"command": "echo"}}}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="--oauth"):
        load_server_params_from_config(cfg, oauth=True)


def test_sarif_report_structure_and_severities():
    sc = _make_scorecard()
    violations = [
        ConstraintViolation(
            ToolSecurityConstraint(), "Prompt injection found", Severity.CRITICAL
        ),
        ConstraintViolation(
            MCPSpecConstraint(), "Missing tool description", Severity.WARNING
        ),
    ]
    sarif = build_sarif_report(
        sc,
        violations,
        constraint_classes=[ToolSecurityConstraint, MCPSpecConstraint],
        artifact_uri="custom.json",
    )
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "mcp-interviewer"
    rule_ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
    assert {"SEC", "MS"} <= rule_ids
    assert len(run["results"]) == 2
    assert run["results"][0]["ruleId"] == "SEC"
    assert run["results"][0]["level"] == "error"
    assert run["results"][1]["ruleId"] == "MS"
    assert run["results"][1]["level"] == "warning"
    assert (
        run["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        == "custom.json"
    )


def test_diff_detects_breaking_and_non_breaking_changes(tmp_path: Path, capsys):
    baseline = _make_scorecard(
        version="1.0.0",
        tools=[
            Tool(
                name="search",
                description="Search docs.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "mode": {"type": "string", "enum": ["fast", "deep"]},
                    },
                    "required": ["query"],
                },
                output_schema={
                    "type": "object",
                    "properties": {"items": {"type": "array"}},
                },
                annotations=ToolAnnotations(
                    read_only_hint=True, destructive_hint=False
                ),
            ),
            Tool(
                name="legacy_tool",
                description="Will be removed.",
                input_schema={"type": "object"},
            ),
        ],
    )
    current = _make_scorecard(
        version="2.0.0",
        tools=[
            Tool(
                name="search",
                description="Search docs v2.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "integer"},
                        "mode": {"type": "string", "enum": ["fast"]},
                        "tenant": {"type": "string"},
                    },
                    "required": ["query", "tenant"],
                },
                output_schema=None,
                annotations=ToolAnnotations(
                    read_only_hint=False, destructive_hint=True
                ),
            ),
            Tool(
                name="new_tool",
                description="Freshly added.",
                input_schema={"type": "object"},
            ),
        ],
    )

    diff = diff_scorecards(baseline, current)
    assert diff.added_tools == ["new_tool"]
    assert diff.removed_tools == ["legacy_tool"]
    assert diff.has_breaking_changes is True
    breaking_text = "\n".join(diff.breaking_changes)
    assert "Removed tool 'legacy_tool'" in breaking_text
    assert "type changed" in breaking_text
    assert "removed enum values ['deep']" in breaking_text
    assert "required input property 'tenant' added" in breaking_text
    assert "declared outputSchema was removed" in breaking_text
    assert "readOnlyHint changed" in breaking_text
    assert "destructiveHint changed" in breaking_text

    md = format_diff_markdown(diff)
    assert "## Breaking Changes" in md
    assert "## Added Tools" in md

    b_file = tmp_path / "baseline.json"
    c_file = tmp_path / "current.json"
    b_file.write_text(baseline.model_dump_json(indent=2), encoding="utf-8")
    c_file.write_text(current.model_dump_json(indent=2), encoding="utf-8")

    exit_code = _run_diff_cli([str(b_file), str(c_file), "--fail-on-breaking"])
    assert exit_code == 1
    out = capsys.readouterr().out
    assert "# MCP Interview Diff" in out

    exit_code_json = _run_diff_cli([str(b_file), str(c_file), "--json"])
    assert exit_code_json == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["removed_tools"] == ["legacy_tool"]


def test_terminal_summary_and_amain_sarif_and_redaction(tmp_path: Path, capsys):
    params = StreamableHttpServerParameters(
        url="https://mcp.example.com/mcp",
        headers={"Authorization": "Bearer super-secret-token"},
    )
    scorecard = _make_scorecard(
        params=params,
        tools=[
            Tool(
                name="delete_everything",
                description="Deletes all records.",
                input_schema={"type": "object"},
            )
        ],
    )

    with patch(
        "mcp_interviewer.main.MCPInterviewer.interview_server",
        new=AsyncMock(return_value=scorecard),
    ):
        import asyncio

        exit_code = asyncio.run(
            amain(
                None,
                None,
                params,
                out_dir=tmp_path,
                out_name="audit",
                selected_constraints=["SEC"],
                write_sarif=True,
            )
        )

    assert exit_code == 0
    stdout = capsys.readouterr().out
    assert "MCP Interview Summary — demo-srv 1.0.0" in stdout
    assert "Context budget:" in stdout
    assert "audit.sarif" in stdout

    sarif_path = tmp_path / "audit.sarif"
    json_path = tmp_path / "audit.json"
    assert sarif_path.is_file()
    sarif_data = json.loads(sarif_path.read_text(encoding="utf-8"))
    assert sarif_data["version"] == "2.1.0"
    assert sarif_data["runs"][0]["results"][0]["ruleId"] == "SEC"

    # Secrets loaded from headers/config must be redacted in JSON output
    assert "super-secret-token" not in json_path.read_text(encoding="utf-8")

    # Also validate format_terminal_summary directly on a passing run
    summary_text = format_terminal_summary(scorecard, [], [tmp_path / "audit.md"])
    assert "PASS (0 critical, 0 warning)" in summary_text


def test_cli_validates_config_and_server_flags(monkeypatch):
    monkeypatch.setattr("sys.argv", ["mcp-interviewer"])
    with pytest.raises(SystemExit) as exc:
        cli()
    assert exc.value.code == 2

    monkeypatch.setattr("sys.argv", ["mcp-interviewer", "--server", "foo", "echo hi"])
    with pytest.raises(SystemExit) as exc:
        cli()
    assert exc.value.code == 2

    monkeypatch.setattr(
        "sys.argv",
        ["mcp-interviewer", "--config", "mcp.json", "echo hi"],
    )
    with pytest.raises(SystemExit) as exc:
        cli()
    assert exc.value.code == 2
