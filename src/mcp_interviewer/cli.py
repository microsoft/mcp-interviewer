import argparse
import os
import re
import shlex
import sys

from .models import (
    ServerParameters,
    SseServerParameters,
    StdioServerParameters,
    StreamableHttpServerParameters,
)

_ENV_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _parse_env_args(env_args: list[str] | None) -> dict[str, str]:
    """Parse --env arguments in KEY=VALUE or KEY (inherit from os.environ) format."""
    env: dict[str, str] = {}
    if not env_args:
        return env
    for item in env_args:
        if "=" in item:
            key, value = item.split("=", 1)
            if not key:
                raise ValueError(f"Invalid --env entry (empty key): {item}")
            env[key] = value
        else:
            if item not in os.environ:
                raise ValueError(
                    f"Environment variable '{item}' specified via --env is not set in the current environment."
                )
            env[item] = os.environ[item]
    return env


def _parse_server_params(
    server_params_str: str,
    remote_connection_type: str = "streamable_http",
    headers: list[str] | None = None,
    timeout: int = 5,
    sse_read_timeout: int = 300,
    env_args: list[str] | None = None,
    cwd: str | None = None,
    oauth: bool = False,
    oauth_scope: str | None = None,
    oauth_callback_port: int = 0,
) -> ServerParameters:
    """Parse CLI server parameters into stdio, SSE, or streamable HTTP parameters."""
    if server_params_str.startswith(("http://", "https://")):
        parsed_headers: dict[str, str] = {}
        if headers:
            for header in headers:
                if "=" in header:
                    key, value = header.split("=", 1)
                    parsed_headers[key] = value
                else:
                    raise ValueError(
                        f"Header argument does not match expected KEY=VALUE format: {header}"
                    )

        if remote_connection_type == "sse":
            return SseServerParameters(
                url=server_params_str,
                headers=parsed_headers if parsed_headers else None,
                timeout=timeout,
                sse_read_timeout=sse_read_timeout,
                oauth=oauth,
                oauth_scope=oauth_scope,
                oauth_callback_port=oauth_callback_port,
            )
        return StreamableHttpServerParameters(
            url=server_params_str,
            headers=parsed_headers if parsed_headers else None,
            timeout=timeout,
            sse_read_timeout=sse_read_timeout,
            oauth=oauth,
            oauth_scope=oauth_scope,
            oauth_callback_port=oauth_callback_port,
        )

    if oauth or oauth_scope is not None or oauth_callback_port != 0:
        raise ValueError(
            "--oauth options are only supported for remote HTTP/HTTPS MCP servers."
        )

    params_list = shlex.split(server_params_str)
    env: dict[str, str] = {}
    idx = 0
    while idx < len(params_list) and _ENV_ASSIGNMENT_RE.match(params_list[idx]):
        key, value = params_list[idx].split("=", 1)
        env[key] = value
        idx += 1

    command_tokens = params_list[idx:]
    if not command_tokens:
        raise ValueError("Server command cannot be empty.")

    env.update(_parse_env_args(env_args))

    return StdioServerParameters(
        command=command_tokens[0],
        args=command_tokens[1:],
        env=env if env else None,
        cwd=cwd,
    )


def _build_diff_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-interviewer diff",
        description="Compare two MCP Interviewer JSON scorecards and detect breaking changes.",
    )
    parser.add_argument(
        "baseline",
        help="Path to the baseline mcp-interview.json file.",
    )
    parser.add_argument(
        "current",
        help="Path to the current mcp-interview.json file.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print structured diff output as JSON instead of Markdown.",
    )
    parser.add_argument(
        "--fail-on-breaking",
        action="store_true",
        help="Exit with code 1 if any breaking tool/schema/annotation changes are detected.",
    )
    return parser


def _run_diff_cli(argv: list[str]) -> int:
    parser = _build_diff_parser()
    args = parser.parse_args(argv)

    from .diff import diff_scorecard_files, format_diff_markdown

    try:
        diff = diff_scorecard_files(args.baseline, args.current)
    except ValueError as e:
        parser.error(str(e))

    if args.as_json:
        print(diff.model_dump_json(indent=2))
    else:
        print(format_diff_markdown(diff), end="")

    if args.fail_on_breaking and diff.has_breaking_changes:
        return 1
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Inspect, lint, and functionally test an MCP server. "
            "Use `mcp-interviewer diff <baseline.json> <current.json>` to compare two JSON scorecards."
        )
    )

    parser.add_argument(
        "server_params",
        nargs="?",
        default=None,
        help="Either the shell command to execute, or the URL to connect to (omit when using --config).",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Path to an mcp.json file (supports VS Code `servers` and Claude/Cursor `mcpServers` schemas).",
    )
    parser.add_argument(
        "--server",
        default=None,
        help="Server name inside --config (optional when the config defines a single server).",
    )
    parser.add_argument(
        "--remote-connection-type",
        choices=["sse", "streamable_http"],
        default="streamable_http",
        help="If MCP server is remote, whether to use streamable_http or sse.",
    )
    parser.add_argument(
        "--model",
        help="Model name for LLM-based evaluation (required when using --test or --judge)",
    )
    parser.add_argument(
        "--client",
        default="openai.AsyncOpenAI",
        help="Import path to a callable that returns an OpenAI compatible object (default: openai.AsyncOpenAI). Arguments can be set via the --client-kwargs option.",
    )
    parser.add_argument(
        "--client-kwargs",
        default=[],
        nargs="+",
        help="key=value pairs of keyword arguments to the client constructor",
    )
    parser.add_argument("--out-dir", "-o", default=".")
    parser.add_argument(
        "--out-name",
        default="mcp-interview",
        help="Base filename (without extension) for generated .md and .json reports (default: mcp-interview)",
    )
    parser.add_argument(
        "--log-level", default="INFO", choices=["DEBUG", "INFO", "WARN", "ERROR"]
    )
    parser.add_argument(
        "--headers", nargs="*", help="Remote MCP connection headers in KEY=VALUE format"
    )
    parser.add_argument(
        "--oauth",
        action="store_true",
        help="Authenticate to a remote HTTP/HTTPS MCP server using OAuth 2.1 (PKCE loopback flow)",
    )
    parser.add_argument(
        "--oauth-scope",
        default=None,
        help="Optional OAuth scope string to request when using --oauth",
    )
    parser.add_argument(
        "--oauth-callback-port",
        default=0,
        type=int,
        help="Localhost port for OAuth redirect callback (default: 0 for an ephemeral port)",
    )
    parser.add_argument(
        "--env",
        nargs="*",
        help="Environment variables for stdio MCP server in KEY=VALUE format (or KEY to inherit from current environment)",
    )
    parser.add_argument(
        "--cwd",
        default=None,
        help="Working directory for stdio MCP server",
    )
    parser.add_argument(
        "--timeout", default=5, type=int, help="Remote MCP connection timeout"
    )
    parser.add_argument(
        "--sse-read-timeout",
        default=300,
        type=int,
        help="Remote MCP connection read timeout in seconds (default: 300)",
    )
    parser.add_argument(
        "--judge-tools",
        action="store_true",
        help="Enable experimental LLM judging of tools (generates evaluation scores)",
    )
    parser.add_argument(
        "--judge-test",
        action="store_true",
        help="Enable experimental LLM judging of functional tests (generates evaluation scores)",
    )
    parser.add_argument(
        "--judge",
        action="store_true",
        help="Enable all experimental LLM judging operations (equivalent to --judge-tools --judge-test)",
    )
    parser.add_argument(
        "--reports",
        nargs="+",
        help="Specify which reports to include (in order). Can use full names (e.g., interviewer-info, server-info, model-compatibility) or shorthand codes (e.g., II, SI, CAP, TS, TCS, FT, CV, MC, T, R, RT, P)",
    )
    parser.add_argument(
        "--no-collapse",
        action="store_true",
        help="Don't use collapsible sections in the report",
    )
    parser.add_argument(
        "--constraints",
        nargs="+",
        help="Specify which constraint violations to check (all enabled by default). Can use full names (e.g., openai-tool-count, anthropic, gemini, context-budget, mcp-spec, tool-security, tool-schema-flatness) or shorthand codes (e.g., OTC, ONL, ONP, OTL, OA, AN, GM, CB, MS, SEC, TSF)",
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Enable functional testing of the server",
    )
    parser.add_argument(
        "--max-test-steps",
        default=10,
        type=int,
        help="Maximum number of adaptive tool-call turns during --test (default: 10)",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="During --test, only execute tools annotated readOnlyHint=true",
    )
    parser.add_argument(
        "--allow-destructive",
        action="store_true",
        help="During --test, allow executing tools annotated destructiveHint=true (skipped by default)",
    )
    parser.add_argument(
        "--accept-risk",
        action="store_true",
        help="Bypass user confirmation of functional test risk.",
    )
    parser.add_argument(
        "--fail-on-warnings",
        action="store_true",
        help="Return non-zero exit code if any constraint violations with WARNING severity are encountered.",
    )
    parser.add_argument(
        "--sarif",
        action="store_true",
        help="Also write a SARIF 2.1.0 report (<out_name>.sarif) for GitHub Code Scanning / CI integrations.",
    )

    return parser


def cli():
    if len(sys.argv) > 1 and sys.argv[1] == "diff":
        sys.exit(_run_diff_cli(sys.argv[2:]))

    parser = _build_parser()
    args = parser.parse_args()

    import logging

    logging.basicConfig(level=getattr(logging, args.log_level))

    from .config import load_server_params_from_config
    from .constraints import get_selected_constraints
    from .reports import resolve_report_names

    try:
        if args.constraints:
            get_selected_constraints(args.constraints)
        if args.reports:
            resolve_report_names(args.reports)
        if not args.out_name or "/" in args.out_name or "\\" in args.out_name:
            raise ValueError(
                "--out-name must be a non-empty filename without path separators."
            )
        if args.config and args.server_params:
            raise ValueError(
                "Specify either positional server_params or --config, not both."
            )
        if args.server and not args.config:
            raise ValueError("--server requires --config.")
        if not args.config and not args.server_params:
            raise ValueError(
                "You must provide either a server command/URL or --config <mcp.json>."
            )

        if args.config:
            params = load_server_params_from_config(
                args.config,
                server_name=args.server,
                extra_headers=args.headers,
                extra_env=args.env,
                cwd_override=args.cwd,
                timeout=args.timeout,
                sse_read_timeout=args.sse_read_timeout,
                oauth=args.oauth,
                oauth_scope=args.oauth_scope,
                oauth_callback_port=args.oauth_callback_port,
            )
        else:
            params = _parse_server_params(
                args.server_params,
                remote_connection_type=args.remote_connection_type,
                headers=args.headers,
                timeout=args.timeout,
                sse_read_timeout=args.sse_read_timeout,
                env_args=args.env,
                cwd=args.cwd,
                oauth=args.oauth,
                oauth_scope=args.oauth_scope,
                oauth_callback_port=args.oauth_callback_port,
            )
    except ValueError as e:
        parser.error(str(e))

    # Handle the --judge flag which enables experimental judging operations (disabled by default)
    should_judge_tool = args.judge or args.judge_tools
    should_judge_functional_test = args.judge or args.judge_test

    if args.judge_test and not args.test:
        parser.error("--judge-test requires --test")
    if args.max_test_steps < 1:
        parser.error("--max-test-steps must be at least 1")
    if args.read_only and args.allow_destructive:
        parser.error("--read-only cannot be combined with --allow-destructive")

    # Check if model is required but not provided
    requires_llm = args.test or should_judge_tool or should_judge_functional_test
    if requires_llm and not args.model:
        parser.error(
            "--model is required when using --test, --judge, --judge-tools, or --judge-test"
        )

    # Parse client kwargs before prompting for risk confirmation
    client_kwargs: dict[str, object] = {}
    if requires_llm:
        for kwarg in args.client_kwargs:
            if "=" not in kwarg:
                parser.error(f"Client kwarg must be in key=value format: {kwarg}")
            key, value = kwarg.split("=", 1)
            if value.lower() in ("true", "false"):
                parsed_value: object = value.lower() == "true"
            elif value.isdigit():
                parsed_value = int(value)
            elif value.count(".") == 1 and value.replace(".", "", 1).isdigit():
                parsed_value = float(value)
            else:
                parsed_value = value
            client_kwargs[key] = parsed_value

    if args.test:
        print(
            "🚨 MCP Interviewer will make tool call requests to your MCP server. Depending on the server's capabilities this can lead to irreversible outcomes (e.g. deleting files)."
        )
        accept_risk = args.accept_risk
        while not accept_risk:
            input_str = input("Do you accept this risk? (y|[n]): ").strip().lower()
            if not input_str or input_str == "n":
                sys.exit(1)
            else:
                accept_risk = input_str == "y"

    # Only initialize client if LLM features are needed
    if requires_llm:
        import importlib

        if "." not in args.client:
            parser.error(
                f"--client must be a dotted import path (e.g., openai.AsyncOpenAI): {args.client}"
            )
        module_name, client_name = args.client.rsplit(".", 1)
        module = importlib.import_module(module_name)
        client_cls = getattr(module, client_name)
        client = client_cls(**client_kwargs)
    else:
        client = None

    from .main import main

    exit_code = main(
        client,
        args.model,
        params,
        out_dir=args.out_dir,
        should_judge_tool=should_judge_tool,
        should_judge_functional_test=should_judge_functional_test,
        should_run_functional_test=args.test,
        custom_reports=args.reports,
        no_collapse=args.no_collapse,
        selected_constraints=args.constraints,
        fail_on_warnings=args.fail_on_warnings,
        out_name=args.out_name,
        max_test_steps=args.max_test_steps,
        read_only=args.read_only,
        allow_destructive=args.allow_destructive,
        write_sarif=args.sarif,
    )

    sys.exit(exit_code)


if __name__ == "__main__":
    cli()
