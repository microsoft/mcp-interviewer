"""Tests for modernized LLM layer, outputSchema validation, tool safety, adaptive runner, and callbacks."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from mcp import Client as MCPClient
from mcp.server import MCPServer
from mcp.types import (
    CallToolResult,
    CreateMessageRequestParams,
    ElicitRequestFormParams,
    ElicitRequestURLParams,
    SamplingMessage,
    ServerCapabilities,
    TextContent,
    Tool,
    ToolAnnotations,
)
from openai import BadRequestError
from openai.types.chat import ChatCompletionUserMessageParam
from pydantic import BaseModel

from mcp_interviewer.cli import _build_parser
from mcp_interviewer.interviewer import MCPInterviewer
from mcp_interviewer.interviewer.callbacks import (
    create_request_counters,
    elicitation_callback,
    sampling_callback,
)
from mcp_interviewer.interviewer.output_validation import validate_tool_output_schema
from mcp_interviewer.interviewer.test_execution import execute_functional_test_step
from mcp_interviewer.interviewer.test_runner import run_adaptive_functional_test
from mcp_interviewer.interviewer.tool_safety import (
    check_tool_allowed,
    filter_eligible_tools,
)
from mcp_interviewer.models import (
    ErrorType,
    FunctionalTestStep,
    FunctionalTestStepScoreCard,
    NextTestStepDecision,
    PassFailScoreCard,
    ScoreCard,
    ServerScoreCard,
    StdioServerParameters,
)
from mcp_interviewer.prompts.utils import (
    create_typed_completion,
    supports_strict_structured_outputs,
)
from mcp_interviewer.reports.functional_test.test_step import TestStepReport


class _StrictModel(BaseModel):
    status: str
    count: int


class _OpenDictModel(BaseModel):
    name: str
    args: dict[str, Any]


def _make_fake_bad_request() -> BadRequestError:
    response = MagicMock()
    response.status_code = 400
    response.headers = {}
    return BadRequestError("unsupported", response=response, body=None)


def test_create_typed_completion_uses_strict_parse_and_omits_temperature():
    assert supports_strict_structured_outputs(_StrictModel) is True
    assert supports_strict_structured_outputs(_OpenDictModel) is False

    parsed_instance = _StrictModel(status="ok", count=3)
    parse_mock = AsyncMock(
        return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed_instance))]
        )
    )
    create_mock = AsyncMock()
    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(parse=parse_mock, create=create_mock)
        )
    )

    result = asyncio.run(
        create_typed_completion(
            client,  # type: ignore[arg-type]
            "gpt-5-mini",
            [ChatCompletionUserMessageParam(role="user", content="Return JSON")],
            _StrictModel,
        )
    )

    assert result == parsed_instance
    parse_mock.assert_awaited_once()
    assert parse_mock.await_args is not None
    assert "temperature" not in parse_mock.await_args.kwargs
    create_mock.assert_not_awaited()


def test_create_typed_completion_falls_back_from_json_mode_for_open_dict_models():
    create_mock = AsyncMock(
        side_effect=[
            _make_fake_bad_request(),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='```json\n{"name": "run", "args": {"x": 1}}\n```'
                        )
                    )
                ]
            ),
        ]
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create_mock))
    )

    result = asyncio.run(
        create_typed_completion(
            client,  # type: ignore[arg-type]
            "o3-mini",
            [ChatCompletionUserMessageParam(role="user", content="Return JSON")],
            _OpenDictModel,
        )
    )

    assert result == _OpenDictModel(name="run", args={"x": 1})
    assert create_mock.await_count == 2
    for call in create_mock.await_args_list:
        assert "temperature" not in call.kwargs


def test_validate_tool_output_schema_cases():
    tool = Tool(
        name="get_user",
        input_schema={"type": "object"},
        output_schema={
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "name": {"type": "string"},
            },
            "required": ["id", "name"],
        },
    )

    ok_res = CallToolResult(
        content=[TextContent(type="text", text='{"id": 1, "name": "Ada"}')],
        structured_content={"id": 1, "name": "Ada"},
    )
    v_ok = validate_tool_output_schema(tool, ok_res)
    assert v_ok is not None and v_ok.valid is True and v_ok.errors == []

    bad_res = CallToolResult(
        content=[TextContent(type="text", text='{"id": "wrong"}')],
        structured_content={"id": "wrong"},
    )
    v_bad = validate_tool_output_schema(tool, bad_res)
    assert v_bad is not None and v_bad.valid is False
    assert any("name" in e or "integer" in e for e in v_bad.errors)

    missing_sc = CallToolResult(
        content=[TextContent(type="text", text='{"id": 1, "name": "Ada"}')],
    )
    v_missing = validate_tool_output_schema(tool, missing_sc)
    assert v_missing is not None and v_missing.valid is False
    assert v_missing.checked_structured_content is False

    err_res = CallToolResult(
        content=[TextContent(type="text", text="not found")],
        is_error=True,
    )
    assert validate_tool_output_schema(tool, err_res) is None

    # Render invalid validation in TestStepReport and verify has_failures
    na = PassFailScoreCard(justification="No score generated", score="N/A")
    na_err = ScoreCard[ErrorType](justification="No score generated", score="N/A")
    step_sc = FunctionalTestStepScoreCard(
        justification="test",
        expected_output="user",
        tool_name="get_user",
        tool_arguments={},
        tool_output=bad_res,
        exception=None,
        output_schema_validation=v_bad,
        error_handling=na,
        error_type=na_err,
        no_silent_error=na,
        output_relevance=na,
        output_quality=na,
        schema_compliance=na,
        meets_expectations=na,
    )
    scorecard = ServerScoreCard(
        parameters=StdioServerParameters(command="echo", args=[]),
        protocol_version="2026-07-28",
        capabilities=ServerCapabilities(),
        tools=[tool],
        resources=[],
        resource_templates=[],
        prompts=[],
        model="gpt-5-mini",
        tool_scorecards=[],
        functional_test_scorecard=None,
    )
    report = TestStepReport(scorecard, step_sc, 0)
    assert report.has_failures is True
    md = report.build()
    assert "Output Schema Validation" in md
    assert "Failed against declared `outputSchema`" in md


def test_tool_safety_policy_and_execution_gate():
    ro_tool = Tool(
        name="list_items",
        input_schema={"type": "object"},
        annotations=ToolAnnotations(read_only_hint=True),
    )
    unannotated_tool = Tool(
        name="ping",
        input_schema={"type": "object"},
    )
    destructive_tool = Tool(
        name="delete_all",
        input_schema={"type": "object"},
        annotations=ToolAnnotations(destructive_hint=True),
    )

    # Default policy skips explicitly destructive tools
    allowed, skipped = filter_eligible_tools(
        [ro_tool, unannotated_tool, destructive_tool]
    )
    assert [t.name for t in allowed] == ["list_items", "ping"]
    assert "delete_all" in skipped

    # --read-only allows ONLY read_only_hint=True
    allowed_ro, skipped_ro = filter_eligible_tools(
        [ro_tool, unannotated_tool, destructive_tool], read_only=True
    )
    assert [t.name for t in allowed_ro] == ["list_items"]
    assert set(skipped_ro.keys()) == {"ping", "delete_all"}

    # --allow-destructive allows destructive tools
    assert check_tool_allowed(destructive_tool, allow_destructive=True) == (True, None)

    # Hard gate at execution time prevents calling disallowed tool
    session = AsyncMock()
    step = FunctionalTestStep(
        justification="try delete",
        expected_output="deleted",
        tool_name="delete_all",
        tool_arguments={},
    )
    output = asyncio.run(
        execute_functional_test_step(
            session,
            step,
            create_request_counters(),
            tool=destructive_tool,
            allow_destructive=False,
        )
    )
    assert output.skipped is True
    assert output.skip_reason is not None
    session.call_tool.assert_not_awaited()


def test_adaptive_multi_turn_runner_observes_prior_outputs_in_memory():
    mcp_server = MCPServer("StatefulTest")
    store: dict[str, str] = {}

    @mcp_server.tool(annotations=ToolAnnotations(read_only_hint=False))
    def create_note(title: str) -> dict[str, str]:
        """Create a note and return its ID."""
        note_id = f"note-{len(store) + 1}"
        store[note_id] = title
        return {"id": note_id, "title": title}

    @mcp_server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_note(note_id: str) -> dict[str, str]:
        """Fetch a note by ID."""
        return {"id": note_id, "title": store.get(note_id, "missing")}

    @mcp_server.tool(annotations=ToolAnnotations(destructive_hint=True))
    def wipe_notes() -> str:
        """Delete all notes."""
        store.clear()
        return "wiped"

    observed_histories: list[int] = []

    async def fake_plan_next(
        client,
        model,
        server,
        eligible_tools,
        history,
        *,
        max_steps,
        step_number,
    ) -> NextTestStepDecision:
        observed_histories.append(len(history))
        eligible_names = [t.name for t in eligible_tools]
        assert "wipe_notes" not in eligible_names

        if step_number == 1:
            return NextTestStepDecision(
                done=False,
                summary="Create a note first.",
                step=FunctionalTestStep(
                    justification="Create note to get a real ID",
                    expected_output="Returns note-1",
                    tool_name="create_note",
                    tool_arguments={"title": "Hello"},
                ),
            )
        if step_number == 2:
            # Verify prior output was observed and extract the returned note ID
            prev_out = history[0][1].tool_output
            assert prev_out is not None
            assert prev_out.structured_content is not None
            note_id = prev_out.structured_content["id"]
            return NextTestStepDecision(
                done=False,
                summary="Fetch created note by observed ID.",
                step=FunctionalTestStep(
                    justification="Verify note lookup using returned ID",
                    expected_output="Returns Hello",
                    tool_name="get_note",
                    tool_arguments={"note_id": note_id},
                ),
            )
        return NextTestStepDecision(
            done=True,
            summary="Verified create_note and get_note end to end.",
            step=None,
        )

    async def _run():
        interviewer = MCPInterviewer(
            client=AsyncMock(),
            model="gpt-5-mini",
            should_run_functional_test=True,
            max_test_steps=5,
        )
        with patch(
            "mcp_interviewer.interviewer.test_runner.prompts.plan_next_test_step",
            side_effect=fake_plan_next,
        ):
            async with MCPClient(mcp_server, mode="auto") as client:
                server = await interviewer.inspect_server(
                    StdioServerParameters(command="mem", args=[]), client
                )
                return await run_adaptive_functional_test(
                    AsyncMock(),
                    "gpt-5-mini",
                    client,
                    server,
                    create_request_counters(),
                    max_steps=5,
                )

    test, test_out, step_outputs = asyncio.run(_run())
    assert observed_histories == [0, 1, 2]
    assert [s.tool_name for s in test.steps] == ["create_note", "get_note"]
    assert len(step_outputs) == 2
    assert step_outputs[0].output_schema_validation is not None
    assert step_outputs[0].output_schema_validation.valid is True
    assert step_outputs[1].tool_output is not None
    assert step_outputs[1].tool_output.structured_content == {
        "id": "note-1",
        "title": "Hello",
    }
    assert "wipe_notes" in test.plan


def test_llm_backed_sampling_and_elicitation_callbacks():
    async def _run():
        counters = create_request_counters()
        ctx = MagicMock()

        # Sampling without LLM falls back to dummy
        params = CreateMessageRequestParams(
            messages=[
                SamplingMessage(
                    role="user", content=TextContent(type="text", text="Say hi")
                )
            ],
            max_tokens=50,
        )
        dummy_res = await sampling_callback(counters, ctx, params)
        assert isinstance(dummy_res.content, TextContent)
        assert dummy_res.content.text == "Dummy content"

        # Sampling with LLM returns real completion
        llm_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=AsyncMock(
                        return_value=SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    message=SimpleNamespace(content="Hello from LLM")
                                )
                            ]
                        )
                    )
                )
            )
        )
        real_res = await sampling_callback(
            counters,
            ctx,
            params,
            client=llm_client,  # type: ignore[arg-type]
            model="gpt-5-mini",
        )
        assert isinstance(real_res.content, TextContent)
        assert real_res.content.text == "Hello from LLM"
        assert counters["sampling"] == 2

        # Form elicitation with LLM returns validated accept payload
        form_params = ElicitRequestFormParams(
            message="Provide username",
            requested_schema={
                "type": "object",
                "properties": {"username": {"type": "string"}},
                "required": ["username"],
            },
        )
        form_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=AsyncMock(
                        return_value=SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    message=SimpleNamespace(
                                        content=json.dumps({"username": "alice"})
                                    )
                                )
                            ]
                        )
                    )
                )
            )
        )
        accepted = await elicitation_callback(
            counters,
            ctx,
            form_params,
            client=form_client,  # type: ignore[arg-type]
            model="gpt-5-mini",
        )
        assert accepted.action == "accept"
        assert accepted.content == {"username": "alice"}

        # URL elicitation is always cancelled safely
        url_params = ElicitRequestURLParams(
            message="Open external URL",
            url="https://example.com/auth",
            elicitation_id="elicit-1",
        )
        cancelled = await elicitation_callback(
            counters,
            ctx,
            url_params,
            client=form_client,  # type: ignore[arg-type]
            model="gpt-5-mini",
        )
        assert cancelled.action == "cancel"
        assert counters["elicitation"] == 2

    asyncio.run(_run())


def test_cli_defaults_and_safety_flags():
    parser = _build_parser()
    args = parser.parse_args(["npx some-server"])
    assert args.client == "openai.AsyncOpenAI"
    assert args.max_test_steps == 10
    assert args.read_only is False
    assert args.allow_destructive is False

    args_ro = parser.parse_args(
        ["--test", "--read-only", "--max-test-steps", "4", "npx some-server"]
    )
    assert args_ro.read_only is True
    assert args_ro.max_test_steps == 4


def test_cli_rejects_invalid_test_flags():
    from mcp_interviewer.cli import cli

    with patch(
        "sys.argv",
        ["mcp-interviewer", "--test", "--read-only", "--allow-destructive", "echo hi"],
    ):
        with pytest.raises(SystemExit) as exc:
            cli()
        assert exc.value.code == 2

    with patch(
        "sys.argv",
        ["mcp-interviewer", "--test", "--max-test-steps", "0", "echo hi"],
    ):
        with pytest.raises(SystemExit) as exc:
            cli()
        assert exc.value.code == 2
