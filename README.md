<div align="center">

<h1>MCP Interviewer</h1>
<div>
<i>
A Python CLI tool that helps you catch MCP server issues before your agents do.
</i>
</div>
<a href="https://pypi.org/project/mcp-interviewer/">PyPi</a> | <a href="https://www.microsoft.com/en-us/research/blog/tool-space-interference-in-the-mcp-era-designing-for-agent-compatibility-at-scale/">Blog</a> | <a href="./mcp-interview.md">Example</a>
</div>

---

## Table of Contents

- [How it works](#how-it-works)
  - [🔎 Constraint checking](#-constraint-checking)
  - [🛠️ Functional testing](#️-functional-testing)
  - [🤖 LLM evaluation](#-llm-evaluation)
  - [📋 Report generation & CI integrations](#-report-generation--ci-integrations)
- [Quick Start](#quick-start)
- [Installation](#installation)
- [Example](#example)
- [Usage](#usage)
  - [CLI](#cli)
  - [Bring Your Own Models](#bring-your-own-models)
  - [Python](#python)
- [Limitations](#limitations)
- [Contributing](#contributing)
- [Trademarks](#trademarks)

## How it works

### 🔎 Constraint checking

The MCP Interviewer helps catch MCP specification issues, tool-poisoning / prompt-injection patterns, context-budget bloat, and cross-provider compatibility limits before your agents do.

<details>

<summary>View all supported constraints</summary>

Use `--constraints [CODE ...]` to customize output (all enabled by default).

| Constraint Code | CLI Name | Description |
|------------|----------|-------------|
| `OTC` | `openai-tool-count` | OpenAI tool count limit (≤128 tools; warns >20) |
| `ONL` | `openai-name-length` | OpenAI tool name length (≤64 chars) |
| `ONP` | `openai-name-pattern` | OpenAI tool name pattern (`a-zA-Z0-9_-`) |
| `OTL` | `openai-token-length` | Tool result token length against modern OpenAI context windows (`o200k_base`) |
| `OA` | `openai-all` | All OpenAI constraints |
| `AN` | `anthropic` | Anthropic Claude tool count, name pattern, and length compatibility |
| `GM` | `gemini` | Google Gemini tool count, name pattern, and length compatibility |
| `CB` | `context-budget` | Upfront server tool-definition token budget (`o200k_base`; warns >10k, critical >50k) |
| `MS` | `mcp-spec` | MCP spec checks: duplicate tool names, JSON Schema validity, missing descriptions, deterministic `outputSchema` validation |
| `SEC` | `tool-security` | Static security lint: prompt-injection/tool-poisoning patterns, invisible Unicode smuggling, unannotated destructive-sounding tools, contradictory annotations |
| `TSF` | `tool-schema-flatness` | Tool input schema flatness (warns on deeply nested objects/arrays) |

</details>

### 🛠️ Functional testing

MCP servers are intended to be used by LLM agents, so the interviewer can optionally test them with an adaptive multi-turn LLM runner. When enabled with `--test`, the interviewer observes each tool result before deciding the next tool call (bounded by `--max-test-steps`, default `10`), deterministically validates `structuredContent` against any declared `outputSchema`, and respects MCP `ToolAnnotations` safety hints (skipping `destructiveHint=true` tools unless `--allow-destructive` is set, or restricting strictly to `readOnlyHint=true` tools with `--read-only`).

### 🤖 LLM evaluation

***Note: this is an experimental feature. All LLM generated evaluations should be manually inspected for errors.***

The interviewer can also use your specified LLM (with native OpenAI Structured Outputs when supported and automatic JSON fallback) to provide structured and natural language evaluations of the server's tools and functional test runs.


### 📋 Report generation & CI integrations

The interviewer generates a Markdown report (`<out_name>.md`), raw redacted JSON scorecard (`<out_name>.json`), an optional SARIF 2.1.0 report (`--sarif` -> `<out_name>.sarif` for GitHub Code Scanning), and prints a concise terminal summary. You can also compare two JSON scorecards for breaking changes using `mcp-interviewer diff`.

<details>
<summary>View all supported reports</summary>

Use `--reports [CODE ...]` to customize output.

| Report Code | Description |
|-------------|-------------|
| `II` | Interviewer Info (model, parameters) |
| `SI` | Server Info (name, version, capabilities) |
| `CAP` | Capabilities (supported features) |
| `TS` | Tool Statistics (counts, patterns) |
| `TCS` | Tool Call Statistics (performance metrics) |
| `FT` | Functional Tests (tool execution results) |
| `CV` | Constraint Violations |
| `MC` | Model Compatibility (provider limits & recommendations) |
| `T` | Tools |
| `R` | Resources |
| `RT` | Resource Templates |
| `P` | Prompts |


</details>

## Installation

### As a CLI tool

```bash
# Via pip
pip install mcp-interviewer

# Or via uv
uv tool install mcp-interviewer

# Then,
mcp-interviewer <your mcp server command>
```

Read more about [CLI usage](./README.md#cli).

### As a dependency

Via `uv`

```bash
uv add mcp-interviewer
```

Via `pip`

```bash
pip install mcp-interviewer
```

Read more about [Python usage](./README.md#python).

## Quick Start

⚠️ ***mcp-interviewer executes the provided MCP server command in a child process. Whenever possible, run your server in a container like in the examples below to isolate the server from your host system.***

First, [install](./README.md#as-a-cli-tool) `mcp-interviewer` as a CLI tool.

```bash
# Command to run npx safely inside a Docker container
NPX_CONTAINER="docker run -i --rm node:lts npx"

# Interview the MCP reference server
mcp-interviewer \
  "$NPX_CONTAINER -y @modelcontextprotocol/server-everything"
```

Generates a report Markdown `mcp-interview.md` and corresponding JSON data `mcp-interview.json`.

## Example

To interview the MCP reference server with constraint checking and functional testing you can run the following command:

```bash
NPX_CONTAINER="docker run -i --rm node:lts npx"

mcp-interviewer --test --model gpt-6-luna "$NPX_CONTAINER -y @modelcontextprotocol/server-everything"
```

Which will generate a report like [this](./mcp-interview.md).

## Usage

### CLI

**Key Flags:**

- `--config PATH` / `--server NAME`: Load a server directly from a VS Code (`.vscode/mcp.json` `servers`) or Claude Desktop / Cursor (`mcpServers`) config file (expands `${env:VAR}` placeholders)
- `--oauth`, `--oauth-scope SCOPE`, `--oauth-callback-port PORT`: Authenticate to remote HTTP/HTTPS MCP servers using OAuth 2.1 (PKCE localhost callback)
- `--constraints [CODE ...]`: Customize which constraints to check (`OTC`, `ONL`, `ONP`, `OTL`, `OA`, `AN`, `GM`, `CB`, `MS`, `SEC`, `TSF`)
- `--reports [CODE ...]`: Customize which report sections to include
- `--out-dir / -o DIR`, `--out-name NAME`, `--sarif`: Control output directory (auto-created), base filename, and optional SARIF 2.1.0 output
- `--env [KEY=VALUE | KEY ...]`, `--cwd DIR`: Pass environment variables (or inherit by name) and working directory to stdio servers
- `--test`: Enable adaptive multi-turn functional testing. 🚨 ***This option causes mcp-interviewer to invoke the server's tools. Be careful to limit the server's access to your host system, sensitive data, etc before using these options.***
- `--max-test-steps N`, `--read-only`, `--allow-destructive`: Control test-step budget and MCP `ToolAnnotations` safety enforcement during `--test`
- `--judge-tools`: Enable experimental LLM evaluation of tools
- `--judge-test`: Enable experimental LLM evaluation of functional tests (requires `--test`)
- `--judge`: Enable all LLM evaluation (equivalent to `--judge-tools --judge-test`)
- `--fail-on-warnings`: Return non-zero exit code on `WARNING` violations (in addition to `CRITICAL`)

```bash
# Docker command to run uvx inside a container
UVX_CONTAINER="docker run -i --rm ghcr.io/astral-sh/uv:python3.13-alpine uvx"

# Basic constraint checking, server inspection, and report generation (no --model needed)
mcp-interviewer "$UVX_CONTAINER mcp-server-fetch"

# Interview a server defined in VS Code or Claude Desktop mcp.json
mcp-interviewer --config .vscode/mcp.json --server my-server

# Add safe read-only functional testing with --test (requires --model)
mcp-interviewer --model gpt-6-luna --test --read-only --max-test-steps 8 "$UVX_CONTAINER mcp-server-fetch"

# Add all LLM evaluation with --judge (requires --model and --test)
mcp-interviewer --model gpt-6-luna --test --judge "$UVX_CONTAINER mcp-server-fetch"

# Customize report sections and constraints, and emit SARIF 2.1.0 for CI / Code Scanning
mcp-interviewer --reports SI CAP TS CV --constraints MS SEC CB --sarif --fail-on-warnings "$UVX_CONTAINER mcp-server-fetch"

# Test remote Streamable HTTP or SSE servers (including OAuth 2.1)
mcp-interviewer --oauth "https://my-mcp-server.com/mcp"
mcp-interviewer --remote-connection-type sse "https://my-mcp-server.com/sse"

# Diff two interview JSON scorecards in CI and fail on breaking schema/annotation regressions
mcp-interviewer diff baseline.json mcp-interview.json --fail-on-breaking
```

### Bring Your Own Models

MCP Interviewer defaults to `openai.AsyncOpenAI` and accepts any sync or async Python object that follows the OpenAI Chat Completions API (including reasoning models such as `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-6.1-terra`, and `gpt-6-luna`).

The CLI provides two ways of customizing your model client:

1. `openai.AsyncOpenAI` keyword arguments

    You can provide keyword arguments to the OpenAI client constructor via the `--client-kwargs` CLI option. For example, to connect to a local Ollama endpoint for LLM features:

    ```bash
    mcp-interviewer \
      --client-kwargs \
      "base_url=http://localhost:11434/v1" \
      "api_key=ollama" \
      --model "gpt-oss:20b" \
      --test \
      "docker run -i --rm node:lts npx -y @modelcontextprotocol/server-everything"
    ```

2. Import a custom OpenAI-compatible callable

    Define a parameterless callable that returns an `AsyncOpenAI` (or sync `OpenAI`)-compatible client, then specify its import path via `--client`:
    ```python
    # my_client.py
    from openai import AsyncAzureOpenAI

    def azure_client():
        return AsyncAzureOpenAI(azure_endpoint=..., azure_ad_token_provider=...)
    ```

    ```bash
    mcp-interviewer \
      --client "my_client.azure_client" \
      --model "gpt-6-luna" \
      --test \
      "docker run -i --rm node:lts npx -y @modelcontextprotocol/server-everything"
    ```


### Python

**Basic usage (constraint checking and server inspection only):**

```python
from mcp_interviewer import MCPInterviewer, StdioServerParameters

params = StdioServerParameters(
    command="docker",
    args=["run", "-i", "--rm", "node:lts", "npx", "-y", "@modelcontextprotocol/server-everything"]
)

# No client or model needed for basic functionality
interviewer = MCPInterviewer(None, None)
interview = await interviewer.interview_server(params)
```

**With LLM features (functional testing and evaluation):**

```python
from openai import AsyncOpenAI
from mcp_interviewer import MCPInterviewer, StdioServerParameters

# Any sync or async OpenAI Chat Completions client works
client = AsyncOpenAI()
params = StdioServerParameters(
    command="docker",
    args=["run", "-i", "--rm", "node:lts", "npx", "-y", "@modelcontextprotocol/server-everything"]
)

interviewer = MCPInterviewer(client, "gpt-6-luna", should_run_functional_test=True, read_only=True)
interview = await interviewer.interview_server(params)
```

**Using the main function directly (includes constraint checking and report generation):**

```python
from mcp_interviewer import main, StdioServerParameters

params = StdioServerParameters(
    command="docker",
    args=["run", "-i", "--rm", "node:lts", "npx", "-y", "@modelcontextprotocol/server-everything"]
)

# Basic usage - no client or model needed
exit_code = main(None, None, params, write_sarif=True)

# With LLM features
from openai import AsyncOpenAI
client = AsyncOpenAI()
exit_code = main(client, "gpt-6-luna", params, should_run_functional_test=True)
```

## Limitations

MCP Interviewer was developed for research and experimental purposes. Further testing and validation are needed before considering its application in commercial or real-world scenarios. 

The MCP Python SDK executes arbitrary commands on the host machine, so users should run server commands in isolated containers and use external security tools to validate MCP server safety before running MCP Interviewer. 

Additionally, MCP Servers may have malicious or misleading tool metadata that may cause inaccurate MCP Interviewer outputs. Users should manually examine MCP Interviewer outputs for signs of malicious manipulation.

See [TRANSPARENCY.md](./TRANSPARENCY.md) for more information.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on adding new statistics, constraints, and reports.

## Trademarks 

This project may contain trademarks or logos for projects, products, or services. Authorized use of Microsoft trademarks or logos is subject to and must follow Microsoft’s Trademark & Brand Guidelines. Use of Microsoft trademarks or logos in modified versions of this project must not cause confusion or imply Microsoft sponsorship. Any use of third-party trademarks or logos are subject to those third-party’s policies.