"""Resource and resource template fetching functionality."""

import logging
import re
from typing import Any
from urllib.parse import quote

from mcp import ClientSession
from mcp.types import Resource, ResourceTemplate
from pydantic import AnyUrl

from .. import prompts
from ..models import (
    Client,
    FetchedResource,
    FetchedResourceTemplate,
    Server,
)

logger = logging.getLogger(__name__)

_TEMPLATE_EXPR_RE = re.compile(r"\{([+#./;?&]?)([^}]+)\}")
_RESERVED_SAFE = ":/?#[]@!$&'()*+,;=-._~"


def extract_template_variables(uri_template: str) -> list[str]:
    """Extract variable names from an RFC 6570 URI template."""
    variables: list[str] = []
    for _, expr in _TEMPLATE_EXPR_RE.findall(uri_template):
        for spec in expr.split(","):
            name = spec.strip().rstrip("*").split(":", 1)[0]
            if name and name not in variables:
                variables.append(name)
    return variables


def expand_uri_template(uri_template: str, arguments: dict[str, Any]) -> str:
    """Expand common RFC 6570 URI template expressions with the provided arguments."""

    def _replace(match: re.Match[str]) -> str:
        operator, expr = match.group(1), match.group(2)
        safe = _RESERVED_SAFE if operator in ("+", "#") else ""
        var_names = [
            spec.strip().rstrip("*").split(":", 1)[0] for spec in expr.split(",")
        ]

        if operator in ("?", "&"):
            pairs = [
                f"{name}={quote(str(arguments[name]), safe='')}"
                for name in var_names
                if name in arguments and arguments[name] is not None
            ]
            if not pairs:
                return ""
            return operator + "&".join(pairs)

        values = [
            quote(str(arguments[name]), safe=safe)
            for name in var_names
            if name in arguments and arguments[name] is not None
        ]
        if not values:
            return ""

        if operator in ("/", "."):
            return operator + operator.join(values)
        if operator == "#":
            return "#" + ",".join(values)
        return ",".join(values)

    return _TEMPLATE_EXPR_RE.sub(_replace, uri_template)


async def fetch_resources(
    session: ClientSession,
    resources: list[Resource],
) -> list[FetchedResource]:
    """Fetch each static resource exposed by the server."""
    fetched: list[FetchedResource] = []
    for resource in resources:
        uri_str = str(resource.uri)
        try:
            logger.debug(f"Fetching resource '{uri_str}'")
            read_result = await session.read_resource(resource.uri)
            fetched.append(FetchedResource(uri=uri_str, result=read_result))
        except Exception as e:
            logger.warning(f"Failed to fetch resource '{uri_str}': {e}", exc_info=True)
            fetched.append(FetchedResource(uri=uri_str, exception=str(e)))
    return fetched


async def fetch_resource_templates(
    client: Client,
    model: str,
    session: ClientSession,
    server: Server,
) -> list[FetchedResourceTemplate]:
    """Generate arguments for each resource template and fetch the expanded URI."""
    templates = server.resource_templates
    if not templates:
        return []

    parameterized: list[ResourceTemplate] = [
        template
        for template in templates
        if extract_template_variables(template.uriTemplate)
    ]

    args_by_template: dict[str, dict[str, Any]] = {}
    generation_error: str | None = None
    if parameterized:
        try:
            plan = await prompts.generate_resource_template_arguments(
                client, model, server, parameterized
            )
            for entry in plan.templates:
                args_by_template[entry.uri_template] = entry.arguments
        except Exception as e:
            logger.error(
                f"Failed to generate resource template arguments: {e}", exc_info=True
            )
            generation_error = str(e)

    fetched: list[FetchedResourceTemplate] = []
    for template in templates:
        has_vars = bool(extract_template_variables(template.uriTemplate))
        if has_vars and generation_error is not None:
            fetched.append(
                FetchedResourceTemplate(
                    name=template.name,
                    uri_template=template.uriTemplate,
                    arguments={},
                    uri=template.uriTemplate,
                    exception=f"Failed to generate template arguments: {generation_error}",
                )
            )
            continue

        arguments = args_by_template.get(template.uriTemplate, {}) if has_vars else {}
        expanded_uri = (
            expand_uri_template(template.uriTemplate, arguments)
            if has_vars
            else template.uriTemplate
        )

        try:
            logger.debug(
                f"Fetching resource template '{template.name}' at '{expanded_uri}'"
            )
            read_result = await session.read_resource(AnyUrl(expanded_uri))
            fetched.append(
                FetchedResourceTemplate(
                    name=template.name,
                    uri_template=template.uriTemplate,
                    arguments=arguments,
                    uri=expanded_uri,
                    result=read_result,
                )
            )
        except Exception as e:
            logger.warning(
                f"Failed to fetch resource template '{template.name}' ({expanded_uri}): {e}",
                exc_info=True,
            )
            fetched.append(
                FetchedResourceTemplate(
                    name=template.name,
                    uri_template=template.uriTemplate,
                    arguments=arguments,
                    uri=expanded_uri,
                    exception=str(e),
                )
            )

    return fetched
