"""Prompt fetching functionality."""

import logging

from mcp import Client as MCPClient

from .. import prompts
from ..models import Client, FetchedPrompt, Server

logger = logging.getLogger(__name__)


async def fetch_prompts(
    client: Client | None,
    model: str | None,
    session: MCPClient,
    server: Server,
) -> list[FetchedPrompt]:
    """Generate arguments for parameterized prompts and fetch all server prompts."""
    prompt_defs = server.prompts
    if not prompt_defs:
        return []

    parameterized = [p for p in prompt_defs if p.arguments]

    args_by_prompt: dict[str, dict[str, str]] = {}
    generation_error: str | None = None
    if parameterized:
        if client is None or model is None:
            raise ValueError(
                "Client and model are required to generate arguments for parameterized prompts"
            )
        try:
            plan = await prompts.generate_prompt_arguments(
                client, model, server, parameterized
            )
            for entry in plan.prompts:
                args_by_prompt[entry.prompt_name] = {
                    str(k): str(v) for k, v in entry.arguments.items() if v is not None
                }
        except Exception as e:
            logger.error(f"Failed to generate prompt arguments: {e}", exc_info=True)
            generation_error = str(e)

    fetched: list[FetchedPrompt] = []
    for prompt_def in prompt_defs:
        has_args = bool(prompt_def.arguments)
        if has_args and generation_error is not None:
            fetched.append(
                FetchedPrompt(
                    name=prompt_def.name,
                    arguments={},
                    exception=f"Failed to generate prompt arguments: {generation_error}",
                )
            )
            continue

        arguments = args_by_prompt.get(prompt_def.name, {}) if has_args else {}

        try:
            logger.debug(
                f"Fetching prompt '{prompt_def.name}' with arguments: {arguments}"
            )
            prompt_result = await session.get_prompt(
                prompt_def.name, arguments=arguments if arguments else None
            )
            fetched.append(
                FetchedPrompt(
                    name=prompt_def.name,
                    arguments=arguments,
                    result=prompt_result,
                )
            )
        except Exception as e:
            logger.warning(
                f"Failed to fetch prompt '{prompt_def.name}': {e}", exc_info=True
            )
            fetched.append(
                FetchedPrompt(
                    name=prompt_def.name,
                    arguments=arguments,
                    exception=str(e),
                )
            )

    return fetched
