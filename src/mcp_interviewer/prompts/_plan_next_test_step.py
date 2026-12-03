"""Prompt for selecting the next step in a multi-turn functional test."""

import json
from collections.abc import Sequence

from mcp.types import TextResourceContents, Tool
from openai.types.chat import ChatCompletionUserMessageParam

from ..models import (
    Client,
    FunctionalTestStep,
    FunctionalTestStepOutput,
    NextTestStepDecision,
    Server,
)
from .utils import create_typed_completion

_MAX_OUTPUT_CHARS = 1500


def _summarize_step_output(output: FunctionalTestStepOutput) -> str:
    """Produce a bounded text summary of a tool call outcome for the planner."""
    if output.skipped:
        return f"SKIPPED: {output.skip_reason or 'policy'}"
    if output.exception:
        return f"EXCEPTION: {output.exception[:_MAX_OUTPUT_CHARS]}"

    parts: list[str] = []
    if output.tool_output is not None:
        if output.tool_output.is_error:
            parts.append("isError=true")
        if output.tool_output.structured_content is not None:
            sc_text = json.dumps(output.tool_output.structured_content)
            parts.append(f"structuredContent={sc_text[:_MAX_OUTPUT_CHARS]}")
        for block in output.tool_output.content:
            if block.type == "text" and block.text:
                parts.append(block.text)
            elif (
                block.type == "resource"
                and isinstance(block.resource, TextResourceContents)
                and block.resource.text
            ):
                parts.append(f"[resource {block.resource.uri}]: {block.resource.text}")
            elif block.type == "resource_link":
                parts.append(f"[resource_link {block.uri}]")
            else:
                parts.append(f"[{block.type}]")

    if output.output_schema_validation is not None:
        if output.output_schema_validation.valid:
            parts.append("outputSchema=VALID")
        else:
            parts.append(
                f"outputSchema=INVALID ({'; '.join(output.output_schema_validation.errors)})"
            )

    summary = "\n".join(parts).strip() or "(empty output)"
    if len(summary) > _MAX_OUTPUT_CHARS:
        summary = summary[:_MAX_OUTPUT_CHARS] + "... (truncated)"
    return summary


async def plan_next_test_step(
    client: Client,
    model: str,
    server: Server,
    eligible_tools: Sequence[Tool],
    history: Sequence[tuple[FunctionalTestStep, FunctionalTestStepOutput]],
    *,
    max_steps: int,
    step_number: int,
) -> NextTestStepDecision:
    """Ask the LLM to decide the next tool call given prior execution observations."""
    tools_list = "\n\n".join(
        f"{i}. **{tool.name}**\n```json\n{tool.model_dump_json(exclude_none=True, exclude={'name'})}\n```"
        for i, tool in enumerate(eligible_tools, 1)
    )

    tested_names = sorted({step.tool_name for step, _ in history})
    untested_names = [t.name for t in eligible_tools if t.name not in tested_names]

    history_section = "No steps executed yet."
    if history:
        entries: list[str] = []
        for idx, (step, output) in enumerate(history, 1):
            entries.append(
                f"Step {idx}: `{step.tool_name}` args={json.dumps(step.tool_arguments)}\n"
                f"Result:\n{_summarize_step_output(output)}"
            )
        history_section = "\n\n".join(entries)

    resources_hint = ""
    if server.resources:
        uris = ", ".join(r.uri for r in server.resources[:10])
        resources_hint = f"\nAvailable Resources: {uris}"
    if server.instructions:
        resources_hint += f"\nServer Instructions: {server.instructions}"

    prompt = f"""
You are interactively testing an MCP (Model Context Protocol) server step by step.
Observe the results of previous tool calls and choose the single best next tool call, using real IDs, paths, or values discovered in earlier outputs when helpful.

Step {step_number} of {max_steps} maximum steps.
Server: {server.server_info.name if server.server_info else "unknown"} (protocol {server.protocol_version}){resources_hint}

Eligible Tools ({len(eligible_tools)} total):

{tools_list}

Untested Eligible Tools: {", ".join(untested_names) if untested_names else "None (all covered)"}

Previous Steps & Observed Outputs:
{history_section}

Guidelines:
- Only choose tools from the Eligible Tools list above.
- Prioritize covering untested eligible tools first, starting with simple/read-only discovery tools so their outputs can inform later calls.
- Reuse real values returned by earlier tool calls when chaining dependent tools.
- If a tool failed due to bad arguments, you may retry once with corrected arguments if helpful.
- Stop early (`"done": true`, `"step": null`) once all eligible tools have been meaningfully exercised or no further useful tests remain.

Respond with a JSON object matching this schema:
```json
{NextTestStepDecision.model_json_schema()}
```
""".strip()

    messages = [ChatCompletionUserMessageParam(role="user", content=prompt)]
    return await create_typed_completion(client, model, messages, NextTestStepDecision)
