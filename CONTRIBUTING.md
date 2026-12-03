# Contributing

This project welcomes contributions and suggestions. Most contributions require you to
agree to a Contributor License Agreement (CLA) declaring that you have the right to,
and actually do, grant us the rights to use your contribution. For details, visit
https://cla.microsoft.com.

When you submit a pull request, a CLA-bot will automatically determine whether you need
to provide a CLA and decorate the PR appropriately (e.g., label, comment). Simply follow the
instructions provided by the bot. You will only need to do this once across all repositories using our CLA.

This project has adopted the [Microsoft Open Source Code of Conduct](https://opensource.microsoft.com/codeofconduct/).
For more information see the [Code of Conduct FAQ](https://opensource.microsoft.com/codeofconduct/faq/)
or contact [opencode@microsoft.com](mailto:opencode@microsoft.com) with any additional questions or comments.

## Installation

```bash
git clone git@github.com:microsoft/mcp-interviewer.git
cd mcp-interviewer

uv venv
uv sync --all-extras --all-groups

pre-commit install
```

Before committing (or if pre-commit gives you ruff errors), you can format the code, fix auto-fixable lint issues, and run the full verification suite (format check, lint, pyright, pytest) via:

```bash
uv run poe fix
uv run poe check
```

## Project Structure

- `src/mcp_interviewer/cli.py`, `main.py`, `config.py`, `diff.py`, `summary.py`, `redaction.py`: CLI argument parsing, `mcp.json` loading, baseline diffing, stdout summary, and secret redaction
- `src/mcp_interviewer/interviewer/`: MCP SDK v2 client connection & OAuth 2.1 (`_interviewer.py`, `oauth.py`), adaptive multi-turn test runner (`test_runner.py`), `ToolAnnotations` safety (`tool_safety.py`), deterministic `outputSchema` validation (`output_validation.py`), and LLM-backed callbacks
- `src/mcp_interviewer/constraints/`: Pluggable server, tool, and tool-result constraints (`openai.py`, `provider_compatibility.py`, `context_budget.py`, `mcp_spec.py`, `tool_security.py`, `tool_schema_flatness.py`)
- `src/mcp_interviewer/statistics/`: Tokenization (`o200k_base`) and tool/test-step metrics
- `src/mcp_interviewer/reports/`: Markdown report sections and SARIF 2.1.0 export (`sarif.py`)

### Constraints

#### Contributing New Constraints

To add new constraint validation rules, create a new class in `src/mcp_interviewer/constraints/`:

1. Inherit from `Constraint` (or `ToolConstraint` / `ToolResultConstraint`)
2. Implement required classmethods: `cli_name()` and `cli_code()` (and optionally `sources()`)
3. Implement the `test()` method that yields `ConstraintViolation` instances
4. Set appropriate severity levels (`Severity.WARNING` or `Severity.CRITICAL`)
5. Register the class in `ALL_CONSTRAINT_CLASSES` in `src/mcp_interviewer/constraints/__init__.py`

Constraints can be selected via the CLI using either their full name or shorthand code.

### Statistics

#### Contributing New Statistics

To add new statistics to the MCP Interviewer, create new classes in `src/mcp_interviewer/statistics/`:

1. Inherit from `Statistic` base class (or `FunctionalTestStepStatistic` for test-specific stats)
2. Implement the `compute()` method that yields `StatisticValue` instances
3. Focus on data analysis and calculation logic
4. Return structured data that report classes can format for display
5. Let the report classes handle formatting and presentation

Statistics modules are responsible for data computation and aggregation, while report classes handle the visual formatting and markdown generation.

### Reports

#### Contributing New Reports

To add new report sections, create a new class in `src/mcp_interviewer/reports/`:

1. Inherit from `BaseReport`
2. Implement required classmethods: `cli_name()` and `cli_code()` 
3. Use the report building utilities (`add_title()`, `add_text()`, `start_collapsible()`, etc.)
4. Register the report in `src/mcp_interviewer/reports/__init__.py`
5. Reports are responsible for formatting and presentation, not data computation

Reports can be included in custom report compositions via the `--reports` CLI flag using either their full name or shorthand code.
