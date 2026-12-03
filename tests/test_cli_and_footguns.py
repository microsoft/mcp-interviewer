"""Tests for CLI ergonomics, secret redaction, constraint fixes, and exit codes."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from mcp.types import Implementation, InitializeResult, ServerCapabilities, Tool

from mcp_interviewer.cli import _build_parser, _parse_server_params
from mcp_interviewer.constraints import (
    OPENAI_CONSTRAINT_CLASSES,
    ToolInputSchemaFlatnessConstraint,
    get_selected_constraints,
)
from mcp_interviewer.constraints.openai import OpenAIToolNamePatternConstraint
from mcp_interviewer.main import main
from mcp_interviewer.models import (
    ServerScoreCard,
    SseServerParameters,
    StdioServerParameters,
    StreamableHttpServerParameters,
)
from mcp_interviewer.redaction import (
    REDACTED,
    redact_cli_args,
    redact_server_parameters,
)
from mcp_interviewer.reports import resolve_report_names
from mcp_interviewer.reports.custom import CustomReport
from mcp_interviewer.reports.interviewer.interviewer_info import InterviewerInfoReport


def _make_scorecard(
    params=None,
    tools: list[Tool] | None = None,
) -> ServerScoreCard:
    return ServerScoreCard(
        parameters=params or StdioServerParameters(command="echo", args=[]),
        initialize_result=InitializeResult(
            protocol_version="2025-06-18",
            capabilities=ServerCapabilities(),
            server_info=Implementation(name="test-server", version="1.0.0"),
        ),
        tools=tools or [],
        resources=[],
        resource_templates=[],
        prompts=[],
        model="N/A",
        tool_scorecards=[],
        functional_test_scorecard=None,
    )


def test_main_forwards_fail_on_warnings_and_creates_out_dir(tmp_path: Path):
    # A tool with nested properties triggers a WARNING from ToolInputSchemaFlatnessConstraint
    nested_tool = Tool(
        name="create-user",
        description="Create user",
        input_schema={
            "type": "object",
            "properties": {
                "profile": {
                    "type": "object",
                    "properties": {"email": {"type": "string"}},
                }
            },
        },
    )
    params = StreamableHttpServerParameters(
        url="https://user:supersecret@example.com/mcp",
        headers={"Authorization": "Bearer top-secret-token"},
    )
    scorecard = _make_scorecard(params=params, tools=[nested_tool])
    nested_out_dir = tmp_path / "nested" / "reports"

    with patch(
        "mcp_interviewer.main.MCPInterviewer.interview_server",
        new_callable=AsyncMock,
        return_value=scorecard,
    ):
        rc_default = main(
            None,
            None,
            params,
            out_dir=str(nested_out_dir),
            fail_on_warnings=False,
            out_name="custom-run",
        )
        rc_strict = main(
            None,
            None,
            params,
            out_dir=nested_out_dir,
            fail_on_warnings=True,
            out_name="custom-run",
        )

    assert rc_default == 0
    assert rc_strict == 1

    md_path = nested_out_dir / "custom-run.md"
    json_path = nested_out_dir / "custom-run.json"
    assert md_path.exists()
    assert json_path.exists()

    md_text = md_path.read_text()
    json_text = json_path.read_text()
    assert "top-secret-token" not in md_text
    assert "top-secret-token" not in json_text
    assert "supersecret" not in md_text
    assert "supersecret" not in json_text

    parsed_json = json.loads(json_text)
    assert parsed_json["parameters"]["headers"] == {"Authorization": REDACTED}
    assert parsed_json["parameters"]["url"] == f"https://{REDACTED}@example.com/mcp"


def test_secret_redaction_for_parameters_and_cli_argv(monkeypatch: pytest.MonkeyPatch):
    stdio_params = StdioServerParameters(
        command="npx", args=["server"], env={"API_KEY": "sk-live-123"}
    )
    safe_stdio = redact_server_parameters(stdio_params)
    assert isinstance(safe_stdio, StdioServerParameters)
    assert safe_stdio.env == {"API_KEY": REDACTED}
    # Original object is untouched
    assert stdio_params.env == {"API_KEY": "sk-live-123"}

    redacted_cmd = redact_cli_args(
        [
            "--headers",
            "Authorization=Bearer secret-hdr",
            "-o",
            "reports-dir",
            "--env",
            "TOKEN=secret-env",
            "INHERITED_VAR",
            "--client-kwargs",
            "base_url=http://localhost:11434/v1",
            "api_key=sk-secret-key",
            "--",
            "FOO=inline-secret npx -y my-server",
        ]
    )
    assert redacted_cmd.startswith("mcp-interviewer ")
    assert "secret-hdr" not in redacted_cmd
    assert "secret-env" not in redacted_cmd
    assert "sk-secret-key" not in redacted_cmd
    assert "inline-secret" not in redacted_cmd
    assert "reports-dir" in redacted_cmd
    assert "http://localhost:11434/v1" in redacted_cmd
    assert "INHERITED_VAR" in redacted_cmd

    monkeypatch.setattr(
        "sys.argv",
        ["mcp-interviewer", "--headers", "X-Api-Key=secret123", "https://example.com"],
    )
    report_md = InterviewerInfoReport(
        _make_scorecard(
            params=SseServerParameters(
                url="https://example.com", headers={"X-Api-Key": "secret123"}
            )
        )
    ).build()
    assert "secret123" not in report_md
    assert "mcp-interviewer --headers" in report_md


def test_openai_tool_name_pattern_allows_hyphens_and_digits():
    constraint = OpenAIToolNamePatternConstraint()
    for valid_name in ("get-weather", "get_weather", "1_fetch", "A-Z_09"):
        tool = Tool(name=valid_name, input_schema={"type": "object"})
        assert list(constraint.test_tool(tool)) == []

    for invalid_name in ("files.read", "my tool", "foo/bar", ""):
        tool = Tool(name=invalid_name, input_schema={"type": "object"})
        violations = list(constraint.test_tool(tool))
        assert len(violations) == 1


def test_constraint_and_report_selection_validation():
    oa_constraints = get_selected_constraints(["OA"])
    assert oa_constraints == OPENAI_CONSTRAINT_CLASSES
    assert ToolInputSchemaFlatnessConstraint not in oa_constraints

    assert get_selected_constraints(["otc", "tsf"]) == [
        OPENAI_CONSTRAINT_CLASSES[0],
        ToolInputSchemaFlatnessConstraint,
    ]

    with pytest.raises(ValueError, match="Unknown constraint"):
        get_selected_constraints(["OTC", "NO_SUCH_CONSTRAINT"])

    assert resolve_report_names(["si", "MC"]) == ["server-info", "model-compatibility"]

    with pytest.raises(ValueError, match="Unknown report"):
        resolve_report_names(["SI", "BOGUS"])

    with pytest.raises(ValueError, match="Unknown report"):
        CustomReport(_make_scorecard(), ["BOGUS"])


def test_cli_server_params_env_cwd_and_defaults(monkeypatch: pytest.MonkeyPatch):
    parser = _build_parser()
    defaults = parser.parse_args(["https://example.com/mcp"])
    assert defaults.sse_read_timeout == 300
    assert defaults.out_name == "mcp-interview"

    monkeypatch.setenv("FROM_HOST", "host-val")
    stdio_params = _parse_server_params(
        "INLINE=1 OVERRIDE=old npx -y @mcp/server",
        env_args=["OVERRIDE=new", "FROM_HOST"],
        cwd="/tmp/work",
    )
    assert isinstance(stdio_params, StdioServerParameters)
    assert stdio_params.command == "npx"
    assert stdio_params.args == ["-y", "@mcp/server"]
    assert stdio_params.env == {
        "INLINE": "1",
        "OVERRIDE": "new",
        "FROM_HOST": "host-val",
    }
    assert stdio_params.cwd == "/tmp/work"

    with pytest.raises(ValueError, match="not set"):
        _parse_server_params("npx server", env_args=["DEFINITELY_UNSET_VAR_XYZ"])

    with pytest.raises(ValueError, match="cannot be empty"):
        _parse_server_params("FOO=bar")

    with pytest.raises(ValueError, match="KEY=VALUE"):
        _parse_server_params("https://example.com/mcp", headers=["BadHeader"])
