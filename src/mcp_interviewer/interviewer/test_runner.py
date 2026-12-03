"""Multi-turn adaptive functional test runner."""

import logging

from mcp import Client as MCPClient

from .. import prompts
from ..models import (
    Client,
    FunctionalTest,
    FunctionalTestOutput,
    FunctionalTestStep,
    FunctionalTestStepOutput,
    Server,
)
from .test_execution import execute_functional_test_step
from .tool_safety import filter_eligible_tools

logger = logging.getLogger(__name__)


async def run_adaptive_functional_test(
    client: Client,
    model: str,
    session: MCPClient,
    server: Server,
    request_counters: dict[str, int],
    *,
    max_steps: int = 10,
    read_only: bool = False,
    allow_destructive: bool = False,
) -> tuple[FunctionalTest, FunctionalTestOutput, list[FunctionalTestStepOutput]]:
    """Run a bounded multi-turn observe-and-call functional test against the server."""
    if max_steps < 1:
        raise ValueError("max_steps must be at least 1")

    request_counters.update(
        {
            "sampling": 0,
            "elicitation": 0,
            "list_roots": 0,
            "logging": 0,
        }
    )

    eligible_tools, skipped_tools = filter_eligible_tools(
        server.tools,
        read_only=read_only,
        allow_destructive=allow_destructive,
    )

    for reason in skipped_tools.values():
        logger.info(reason)

    if not eligible_tools:
        plan = (
            "No eligible tools available to test under the active safety policy."
            if skipped_tools
            else "Server exposes no tools to test."
        )
        logger.info(plan)
        return (
            FunctionalTest(plan=plan, steps=[]),
            FunctionalTestOutput(),
            [],
        )

    tool_by_name = {tool.name: tool for tool in server.tools}
    steps: list[FunctionalTestStep] = []
    step_outputs: list[FunctionalTestStepOutput] = []
    history: list[tuple[FunctionalTestStep, FunctionalTestStepOutput]] = []
    last_summary = ""
    consecutive_skips = 0

    for step_number in range(1, max_steps + 1):
        decision = await prompts.plan_next_test_step(
            client,
            model,
            server,
            eligible_tools,
            history,
            max_steps=max_steps,
            step_number=step_number,
        )
        if decision.summary:
            last_summary = decision.summary

        if decision.done or decision.step is None:
            logger.info(
                f"Adaptive test completed after {len(steps)} step(s): {last_summary}"
            )
            break

        step = decision.step
        logger.info(f"Step {step_number}/{max_steps}: {step.tool_name}")

        tool = tool_by_name.get(step.tool_name)
        if tool is None:
            output = FunctionalTestStepOutput(
                tool_output=None,
                exception=None,
                skipped=True,
                skip_reason=f"Skipped unknown tool '{step.tool_name}' (not advertised by server).",
            )
        else:
            output = await execute_functional_test_step(
                session,
                step,
                request_counters,
                tool=tool,
                read_only=read_only,
                allow_destructive=allow_destructive,
            )

        steps.append(step)
        step_outputs.append(output)
        history.append((step, output))

        if output.skipped:
            consecutive_skips += 1
            if consecutive_skips >= 2:
                logger.warning(
                    "Stopping adaptive test after repeated skipped tool selections."
                )
                break
        else:
            consecutive_skips = 0

    plan_text = (
        last_summary
        or f"Adaptive multi-turn functional test across {len(eligible_tools)} eligible tool(s)."
    )
    if skipped_tools:
        plan_text += f" Skipped by safety policy: {', '.join(sorted(skipped_tools))}."

    return (
        FunctionalTest(plan=plan_text, steps=steps),
        FunctionalTestOutput(
            sampling_requests=request_counters["sampling"],
            elicitation_requests=request_counters["elicitation"],
            list_roots_requests=request_counters["list_roots"],
            logging_requests=request_counters["logging"],
        ),
        step_outputs,
    )
