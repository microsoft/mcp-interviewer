from mcp.types import Prompt
from openai.types.chat import ChatCompletionUserMessageParam

from ..models import Client, PromptArgumentsPlan, Server
from .utils import create_typed_completion


async def generate_prompt_arguments(
    client: Client,
    model: str,
    server: Server,
    prompt_defs: list[Prompt],
) -> PromptArgumentsPlan:
    prompts_list = "\n\n".join(
        f"""
{i}. **{prompt_def.name}**
```json
{prompt_def.model_dump_json(exclude_none=True)}
```
""".strip()
        for i, prompt_def in enumerate(prompt_defs, 1)
    )

    server_instructions = server.initialize_result.instructions or "None"

    prompt = f"""
You are generating realistic argument values to test prompts on an MCP (Model Context Protocol) server.

Server Name: {server.initialize_result.serverInfo.name if server.initialize_result.serverInfo else "Unknown"}
Server Instructions: {server_instructions}

Parameterized Prompts ({len(prompt_defs)} total):

{prompts_list}

For each prompt, provide realistic string values for all required arguments (and helpful optional arguments where appropriate).
Use the exact prompt `name` as `prompt_name` in each entry. All argument values must be strings.

Respond with a JSON object following this schema:
```json
{PromptArgumentsPlan.model_json_schema()}
```
""".strip()

    messages = [ChatCompletionUserMessageParam(role="user", content=prompt)]

    return await create_typed_completion(client, model, messages, PromptArgumentsPlan)
