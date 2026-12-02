from mcp.types import ResourceTemplate
from openai.types.chat import ChatCompletionUserMessageParam

from ..models import Client, ResourceTemplateArgumentsPlan, Server
from .utils import create_typed_completion


async def generate_resource_template_arguments(
    client: Client,
    model: str,
    server: Server,
    templates: list[ResourceTemplate],
) -> ResourceTemplateArgumentsPlan:
    templates_list = "\n\n".join(
        f"""
{i}. **{template.name}**
```json
{template.model_dump_json(exclude_none=True)}
```
""".strip()
        for i, template in enumerate(templates, 1)
    )

    server_instructions = server.initialize_result.instructions or "None"

    prompt = f"""
You are generating realistic URI template variable arguments to test resource templates on an MCP (Model Context Protocol) server.

Server Name: {server.initialize_result.serverInfo.name if server.initialize_result.serverInfo else "Unknown"}
Server Instructions: {server_instructions}

Resource Templates ({len(templates)} total):

{templates_list}

For each resource template, provide realistic values for every variable placeholder in its `uriTemplate` (for example, for `file:///docs/{{filename}}`, provide `{{"filename": "readme.md"}}`).
Use the exact `uriTemplate` string as `uri_template` in each entry.

Respond with a JSON object following this schema:
```json
{ResourceTemplateArgumentsPlan.model_json_schema()}
```
""".strip()

    messages = [ChatCompletionUserMessageParam(role="user", content=prompt)]

    return await create_typed_completion(
        client, model, messages, ResourceTemplateArgumentsPlan
    )
