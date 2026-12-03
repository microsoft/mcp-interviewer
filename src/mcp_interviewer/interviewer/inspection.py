"""Server inspection functionality."""

import logging

from mcp import Client as MCPClient

from ..models import Server, ServerParameters
from ..redaction import redact_server_parameters

logger = logging.getLogger(__name__)


async def inspect_server(server: ServerParameters, client: MCPClient) -> Server:
    """Inspect a connected MCP server to discover its capabilities and features.

    Supports both modern stateless 2026-07-28 servers (via ``server/discover``)
    and legacy 2025-era servers (via ``initialize``).

    Args:
        server: ServerParameters for launching or connecting to the server
        client: An already-entered MCP Client instance

    Returns:
        Server object containing all discovered features and capabilities
    """
    safe_server = redact_server_parameters(server)
    if safe_server.connection_type == "stdio":
        logger.info(
            f"Starting server inspection for: {safe_server.command} {' '.join(safe_server.args or [])}"
        )
    else:
        logger.info(f"Starting server inspection for: {safe_server.url}")
    logger.debug(f"Server parameters: {safe_server}")

    protocol_version = client.protocol_version
    capabilities = client.server_capabilities
    server_info = client.server_info
    instructions = client.instructions
    initialize_result = client.session.initialize_result

    logger.info(f"Connected with protocol version: {protocol_version}")
    logger.debug(f"Server capabilities: {capabilities}")

    tools = []
    resources = []
    resource_templates = []
    prompts = []

    if capabilities.tools is not None:
        logger.info("Server supports tools capability - fetching tools")
        try:
            result = await client.list_tools()
            logger.debug(f"Initial tools batch: {len(result.tools)} tools")

            while result.next_cursor:
                tools.extend(result.tools)
                logger.debug(
                    f"Fetching next batch of tools with cursor: {result.next_cursor}"
                )
                result = await client.list_tools(cursor=result.next_cursor)
                logger.debug(f"Retrieved {len(result.tools)} more tools")

            tools.extend(result.tools)
            logger.info(f"Successfully fetched {len(tools)} total tools")
            for tool in tools:
                logger.debug(f"Tool found: {tool.name}")
        except Exception as e:
            logger.warning(f"Failed to list tools: {e}", exc_info=True)
    else:
        logger.info("Server does not support tools capability")

    if capabilities.resources is not None:
        logger.info("Server supports resources capability - fetching resources")
        try:
            result = await client.list_resources()
            logger.debug(f"Initial resources batch: {len(result.resources)} resources")

            while result.next_cursor:
                resources.extend(result.resources)
                logger.debug(
                    f"Fetching next batch of resources with cursor: {result.next_cursor}"
                )
                result = await client.list_resources(cursor=result.next_cursor)
                logger.debug(f"Retrieved {len(result.resources)} more resources")

            resources.extend(result.resources)
            logger.info(f"Successfully fetched {len(resources)} total resources")
            for resource in resources:
                logger.debug(f"Resource found: {resource.name}")
        except Exception as e:
            logger.warning(f"Failed to list resources: {e}", exc_info=True)

        logger.info("Fetching resource templates")

        try:
            result = await client.list_resource_templates()
            logger.debug(
                f"Initial resource templates batch: {len(result.resource_templates)} templates"
            )

            while result.next_cursor:
                resource_templates.extend(result.resource_templates)
                logger.debug(
                    f"Fetching next batch of resource templates with cursor: {result.next_cursor}"
                )
                result = await client.list_resource_templates(cursor=result.next_cursor)
                logger.debug(
                    f"Retrieved {len(result.resource_templates)} more templates"
                )

            resource_templates.extend(result.resource_templates)
            logger.info(
                f"Successfully fetched {len(resource_templates)} total resource templates"
            )
            for template in resource_templates:
                logger.debug(f"Resource template found: {template.name}")
        except Exception as e:
            logger.warning(f"Failed to list resource templates: {e}", exc_info=True)
    else:
        logger.info("Server does not support resources capability")

    if capabilities.prompts is not None:
        logger.info("Server supports prompts capability - fetching prompts")
        try:
            result = await client.list_prompts()
            logger.debug(f"Initial prompts batch: {len(result.prompts)} prompts")

            while result.next_cursor:
                prompts.extend(result.prompts)
                logger.debug(
                    f"Fetching next batch of prompts with cursor: {result.next_cursor}"
                )
                result = await client.list_prompts(cursor=result.next_cursor)
                logger.debug(f"Retrieved {len(result.prompts)} more prompts")

            prompts.extend(result.prompts)
            logger.info(f"Successfully fetched {len(prompts)} total prompts")
            for prompt in prompts:
                logger.debug(f"Prompt found: {prompt.name}")
        except Exception as e:
            logger.warning(f"Failed to list prompts: {e}", exc_info=True)
    else:
        logger.info("Server does not support prompts capability")

    logger.info("Server inspection completed successfully")
    logger.info(
        f"Server summary: {len(tools)} tools, {len(resources)} resources, "
        f"{len(resource_templates)} resource templates, {len(prompts)} prompts"
    )

    server_obj = Server(
        parameters=safe_server,
        protocol_version=protocol_version,
        capabilities=capabilities,
        server_info=server_info,
        instructions=instructions,
        initialize_result=initialize_result,
        tools=tools,
        resources=resources,
        resource_templates=resource_templates,
        prompts=prompts,
    )
    logger.debug(f"Created Server object: {server_obj}")
    return server_obj
