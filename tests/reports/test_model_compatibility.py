"""Tests for static model compatibility evaluation and chart report."""

from typing import Any

from mcp.types import Implementation, InitializeResult, ServerCapabilities, Tool

from mcp_interviewer.compatibility import evaluate_model_compatibility
from mcp_interviewer.models import ServerScoreCard, StdioServerParameters
from mcp_interviewer.reports import REPORT_MAPPING, SHORTHAND_REPORT_MAPPING
from mcp_interviewer.reports.custom import CustomReport
from mcp_interviewer.reports.full import FullReport
from mcp_interviewer.reports.interviewer import ModelCompatibilityReport


def _make_tool(
    name: str = "get_weather",
    description: str | None = "Retrieve current weather for a city.",
    input_schema: dict[str, Any] | None = None,
) -> Tool:
    return Tool(
        name=name,
        description=description,
        input_schema=input_schema
        if input_schema is not None
        else {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    )


def _make_scorecard(tools: list[Tool]) -> ServerScoreCard:
    return ServerScoreCard(
        parameters=StdioServerParameters(command="echo", args=[]),
        initialize_result=InitializeResult(
            protocol_version="2025-06-18",
            capabilities=ServerCapabilities(),
            server_info=Implementation(name="compat-test", version="1.0.0"),
        ),
        tools=tools,
        resources=[],
        resource_templates=[],
        prompts=[],
        model="N/A",
        tool_scorecards=[],
        functional_test_scorecard=None,
    )


def test_fully_compatible_server_passes_all_providers():
    scorecard = _make_scorecard(
        [
            _make_tool("get_weather", "Fetch current weather for a city."),
            _make_tool("list_cities", "List supported cities."),
        ]
    )

    results = evaluate_model_compatibility(scorecard)
    assert len(results) == 3
    for res in results:
        assert res.status == "pass"
        assert res.tool_count.status == "pass"
        assert res.tool_names.status == "pass"
        assert res.tool_schemas.status == "pass"
        assert res.tool_descriptions.status == "pass"
        assert res.spec.last_verified
        assert res.spec.sources


def test_provider_specific_tool_name_rules():
    # Dotted name: valid on Gemini, invalid on OpenAI & Anthropic
    dotted = _make_scorecard([_make_tool("files.read")])
    dotted_by_provider = {
        r.spec.provider: r for r in evaluate_model_compatibility(dotted)
    }
    assert dotted_by_provider["Google (Gemini)"].tool_names.status == "pass"
    assert dotted_by_provider["OpenAI"].tool_names.status == "fail"
    assert dotted_by_provider["Anthropic (Claude)"].tool_names.status == "fail"

    # 70-char name: valid on Anthropic (<=128), invalid on OpenAI & Gemini (<=64)
    long_name = _make_scorecard([_make_tool("a" * 70)])
    long_by_provider = {
        r.spec.provider: r for r in evaluate_model_compatibility(long_name)
    }
    assert long_by_provider["Anthropic (Claude)"].tool_names.status == "pass"
    assert long_by_provider["OpenAI"].tool_names.status == "fail"
    assert long_by_provider["Google (Gemini)"].tool_names.status == "fail"

    # Leading digit: valid on OpenAI & Anthropic, invalid on Gemini
    digit_start = _make_scorecard([_make_tool("1_fetch")])
    digit_by_provider = {
        r.spec.provider: r for r in evaluate_model_compatibility(digit_start)
    }
    assert digit_by_provider["OpenAI"].tool_names.status == "pass"
    assert digit_by_provider["Anthropic (Claude)"].tool_names.status == "pass"
    assert digit_by_provider["Google (Gemini)"].tool_names.status == "fail"


def test_tool_count_thresholds_across_providers():
    # 15 tools: OpenAI & Gemini pass (<=20), Anthropic warns (>10)
    fifteen = {
        r.spec.provider: r
        for r in evaluate_model_compatibility(
            _make_scorecard([_make_tool(f"tool_{i}") for i in range(15)])
        )
    }
    assert fifteen["OpenAI"].tool_count.status == "pass"
    assert fifteen["Google (Gemini)"].tool_count.status == "pass"
    assert fifteen["Anthropic (Claude)"].tool_count.status == "warning"

    # 130 tools: OpenAI & Gemini fail (>128), Anthropic warns (no hard ceiling)
    many = {
        r.spec.provider: r
        for r in evaluate_model_compatibility(
            _make_scorecard([_make_tool(f"tool_{i}") for i in range(130)])
        )
    }
    assert many["OpenAI"].tool_count.status == "fail"
    assert many["Google (Gemini)"].tool_count.status == "fail"
    assert many["Anthropic (Claude)"].tool_count.status == "warning"


def test_schema_nesting_cyclic_ref_and_missing_description():
    # Build an 11-level nested schema (exceeds OpenAI strict nesting limit of 10)
    deep_schema: dict[str, Any] = {"type": "string"}
    for level in range(11):
        deep_schema = {"type": "object", "properties": {f"level_{level}": deep_schema}}

    cyclic_schema: dict[str, Any] = {
        "type": "object",
        "$defs": {
            "Node": {
                "type": "object",
                "properties": {"next": {"$ref": "#/$defs/Node"}},
            }
        },
        "properties": {"root": {"$ref": "#/$defs/Node"}},
    }

    scorecard = _make_scorecard(
        [
            _make_tool(
                "deep_tool", description="Deep schema", input_schema=deep_schema
            ),
            _make_tool("cyclic_tool", description="", input_schema=cyclic_schema),
        ]
    )

    by_provider = {r.spec.provider: r for r in evaluate_model_compatibility(scorecard)}
    assert by_provider["OpenAI"].tool_schemas.status == "warning"
    assert by_provider["Anthropic (Claude)"].tool_schemas.status == "pass"
    assert by_provider["Google (Gemini)"].tool_schemas.status == "pass"
    for res in by_provider.values():
        assert res.tool_descriptions.status == "warning"
        assert res.status == "warning"


def test_model_compatibility_report_rendering_and_registration():
    assert REPORT_MAPPING["model-compatibility"] is ModelCompatibilityReport
    assert SHORTHAND_REPORT_MAPPING["MC"] == "model-compatibility"

    empty_md = ModelCompatibilityReport(_make_scorecard([])).build()
    assert "No tools available to evaluate model compatibility" in empty_md

    scorecard = _make_scorecard(
        [
            _make_tool("get_weather", "Get weather"),
            _make_tool("files.read", ""),
        ]
    )
    report_md = ModelCompatibilityReport(scorecard).build()
    assert "## Model Compatibility" in report_md
    assert (
        "| Provider | Overall | Tool Count | Tool Names | Tool Schemas | Descriptions | Last Verified |"
        in report_md
    )
    assert "OpenAI" in report_md
    assert "Anthropic (Claude)" in report_md
    assert "Google (Gemini)" in report_md
    assert "2026-12-01" in report_md
    assert "https://developers.openai.com/api/docs/guides/function-calling" in report_md
    assert "`files.read`" in report_md

    full_md = FullReport(scorecard).build()
    assert "## Model Compatibility" in full_md

    custom_md = CustomReport(scorecard, ["MC"]).build()
    assert "## Model Compatibility" in custom_md
