import asyncio
import logging
from pathlib import Path

from .constraints import get_selected_constraints
from .constraints.base import Severity
from .interviewer import MCPInterviewer
from .models import Client, ServerParameters
from .redaction import redact_server_parameters
from .reports import FullReport, resolve_report_names
from .reports.base import BaseReportOptions
from .reports.custom import CustomReport
from .reports.sarif import serialize_sarif_report
from .summary import format_terminal_summary

logger = logging.getLogger(__name__)


async def amain(
    client: Client | None,
    model: str | None,
    params: ServerParameters,
    out_dir: str | Path = Path("."),
    should_judge_tool: bool = False,
    should_judge_functional_test: bool = False,
    should_run_functional_test: bool = False,
    custom_reports: list[str] | None = None,
    no_collapse: bool = False,
    selected_constraints: list[str] | None = None,
    fail_on_warnings: bool = False,
    out_name: str = "mcp-interview",
    max_test_steps: int = 10,
    read_only: bool = False,
    allow_destructive: bool = False,
    write_sarif: bool = False,
) -> int:
    """Asynchronous main function to evaluate an MCP server and generate reports.

    Performs a complete server evaluation and saves the results in multiple formats:
    - Full markdown report (<out_name>.md) or custom report based on options
    - Raw redacted JSON data (<out_name>.json)
    - Optional SARIF 2.1.0 report (<out_name>.sarif) when write_sarif=True

    Args:
        client: OpenAI-compatible client (sync or async) for LLM-based evaluation
        model: Model name to use for evaluation (e.g., "gpt-6-luna")
        params: ServerParameters for the MCP server to evaluate
        out_dir: Directory to save output files (default: current directory)
        should_judge_tool: Whether to perform expensive experimental LLM judging of tools (default: False)
        should_judge_functional_test: Whether to perform expensive experimental LLM judging of functional tests (default: False)
        should_run_functional_test: Whether to run functional tests (default: False)
        custom_reports: List of specific report names to include
        no_collapse: If True, don't use collapsible sections in the report (default: False)
        selected_constraints: List of constraint names or codes to check (all if None)
        fail_on_warnings: Return a non-zero exit code if any constraint violations with WARNING severity are encountered. (default: False)
        out_name: Base filename (without extension) for output .md, .json, and .sarif files (default: "mcp-interview")
        max_test_steps: Maximum adaptive tool-call turns during functional testing (default: 10)
        read_only: Only execute tools annotated readOnlyHint=true during functional testing (default: False)
        allow_destructive: Allow executing tools annotated destructiveHint=true during functional testing (default: False)
        write_sarif: Write a SARIF 2.1.0 report alongside Markdown and JSON (default: False)
    """
    exit_code = 0

    # Validate selections before connecting to the server
    constraint_classes = get_selected_constraints(selected_constraints)
    if custom_reports:
        resolve_report_names(custom_reports)

    # Only create interviewer with client/model if LLM features are needed
    if should_run_functional_test or should_judge_tool or should_judge_functional_test:
        if client is None or model is None:
            raise ValueError("Client and model are required for LLM-based features")
        interviewer = MCPInterviewer(
            client,
            model,
            should_run_functional_test,
            should_judge_tool,
            should_judge_functional_test,
            max_test_steps=max_test_steps,
            read_only=read_only,
            allow_destructive=allow_destructive,
        )
    else:
        # Create a minimal interviewer that only does server inspection
        interviewer = MCPInterviewer(
            None,
            None,
            False,
            False,
            False,
        )
    interview = await interviewer.interview_server(params)

    # Get constraint violations based on selected constraints
    logger.info("=" * 60)
    logger.info("PHASE 4: Constraint Checking")
    logger.info("=" * 60)
    violations = []
    for constraint_class in constraint_classes:
        constraint = constraint_class()
        violations.extend(list(constraint.test(interview)))

    if violations:
        for violation in violations:
            if violation.severity == Severity.WARNING:
                exit_code = 1 if fail_on_warnings else exit_code
                logger.warning(
                    f"{type(violation.constraint).__name__}: {violation.message}"
                )
            elif violation.severity == Severity.CRITICAL:
                exit_code = 1
                logger.critical(
                    f"{type(violation.constraint).__name__}: {violation.message}"
                )
    else:
        logger.info("All constraints passed successfully")

    # Create report options
    options = BaseReportOptions(
        use_collapsible=not no_collapse,
        score_tools=should_judge_tool,
        score_functional_test=should_judge_functional_test,
    )

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # Generate the appropriate report based on options
    md_path = out_path / f"{out_name}.md"
    if custom_reports:
        logger.info(
            f"Saving custom interview with reports: {', '.join(custom_reports)} to {md_path}"
        )
        with open(md_path, "w") as fd:
            report = CustomReport(
                interview, custom_reports, violations, options, selected_constraints
            )
            fd.write(report.build())
    else:
        logger.info(f"Saving full interview to {md_path}")
        with open(md_path, "w") as fd:
            report = FullReport(interview, violations, options, selected_constraints)
            fd.write(report.build())

    json_path = out_path / f"{out_name}.json"
    logger.info(f"Saving interview json data to {json_path}")
    safe_interview = interview.model_copy(
        update={"parameters": redact_server_parameters(interview.parameters)}
    )
    with open(json_path, "w") as fd:
        fd.write(safe_interview.model_dump_json(indent=2))

    output_paths = [md_path, json_path]
    if write_sarif:
        sarif_path = out_path / f"{out_name}.sarif"
        logger.info(f"Saving SARIF 2.1.0 report to {sarif_path}")
        sarif_content = serialize_sarif_report(
            safe_interview,
            violations,
            constraint_classes=constraint_classes,
            artifact_uri=json_path.name,
        )
        with open(sarif_path, "w") as fd:
            fd.write(sarif_content)
        output_paths.append(sarif_path)

    print(format_terminal_summary(safe_interview, violations, output_paths))

    return exit_code


def main(
    client: Client | None,
    model: str | None,
    params: ServerParameters,
    out_dir: str | Path = Path("."),
    should_judge_tool: bool = False,
    should_judge_functional_test: bool = False,
    should_run_functional_test: bool = False,
    custom_reports: list[str] | None = None,
    no_collapse: bool = False,
    selected_constraints: list[str] | None = None,
    fail_on_warnings: bool = False,
    out_name: str = "mcp-interview",
    max_test_steps: int = 10,
    read_only: bool = False,
    allow_destructive: bool = False,
    write_sarif: bool = False,
) -> int:
    """Synchronous wrapper for the main evaluation function."""
    return asyncio.run(
        amain(
            client,
            model,
            params,
            out_dir,
            should_judge_tool,
            should_judge_functional_test,
            should_run_functional_test,
            custom_reports,
            no_collapse,
            selected_constraints,
            fail_on_warnings,
            out_name,
            max_test_steps=max_test_steps,
            read_only=read_only,
            allow_destructive=allow_destructive,
            write_sarif=write_sarif,
        )
    )
