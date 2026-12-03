"""MCP session callback functions."""

import inspect
import json
import logging
from typing import Any

from jsonschema import Draft202012Validator
from mcp.client.session import ClientRequestContext
from mcp.types import (
    CreateMessageRequestParams,
    CreateMessageResult,
    ElicitRequestFormParams,
    ElicitRequestParams,
    ElicitResult,
    ListRootsResult,
    LoggingMessageNotificationParams,
    Root,
    TextContent,
)
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)
from pydantic import FileUrl

from ..models import Client
from ..prompts.utils import parse_json_completion

logger = logging.getLogger(__name__)


def create_request_counters() -> dict[str, int]:
    """Create a new request counters dictionary."""
    return {
        "sampling": 0,
        "elicitation": 0,
        "list_roots": 0,
        "logging": 0,
    }


def _extract_sampling_text(content: Any) -> str:
    """Extract text representation from an MCP sampling message content block or list."""
    blocks = content if isinstance(content, list) else [content]
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, TextContent):
            parts.append(block.text)
        elif hasattr(block, "text") and isinstance(block.text, str):
            parts.append(block.text)
        else:
            parts.append(str(block))
    return "\n".join(parts)


async def sampling_callback(
    request_counters: dict[str, int],
    context: ClientRequestContext,
    params: CreateMessageRequestParams,
    *,
    client: Client | None = None,
    model: str | None = None,
) -> CreateMessageResult:
    """Handle server-initiated sampling/createMessage requests.

    Uses the configured LLM client when available, falling back to a deterministic
    placeholder response when no LLM is configured or if completion fails.
    """
    request_counters["sampling"] += 1

    if client is not None and model is not None:
        messages: list[ChatCompletionMessageParam] = []
        if params.system_prompt:
            messages.append(
                ChatCompletionSystemMessageParam(
                    role="system", content=params.system_prompt
                )
            )
        for msg in params.messages:
            text = _extract_sampling_text(msg.content)
            if msg.role == "assistant":
                messages.append(
                    ChatCompletionAssistantMessageParam(role="assistant", content=text)
                )
            else:
                messages.append(
                    ChatCompletionUserMessageParam(role="user", content=text)
                )
        try:
            completion = client.chat.completions.create(
                model=model,
                messages=messages,
            )
            if inspect.isawaitable(completion):
                completion = await completion
            reply = completion.choices[0].message.content or ""
            return CreateMessageResult(
                role="assistant",
                content=TextContent(type="text", text=reply),
                model=model,
                stop_reason="endTurn",
            )
        except Exception as exc:
            logger.warning(
                f"LLM sampling callback failed, falling back to placeholder: {exc}"
            )

    return CreateMessageResult(
        role="assistant",
        content=TextContent(type="text", text="Dummy content"),
        model="dummy",
    )


async def elicitation_callback(
    request_counters: dict[str, int],
    context: ClientRequestContext,
    params: ElicitRequestParams,
    *,
    client: Client | None = None,
    model: str | None = None,
) -> ElicitResult:
    """Handle server-initiated elicitation/create requests.

    Synthesizes schema-valid form values via the configured LLM for form-mode requests.
    Safely cancels URL-mode elicitations and any request when no LLM is configured.
    """
    request_counters["elicitation"] += 1

    if (
        isinstance(params, ElicitRequestFormParams)
        and client is not None
        and model is not None
    ):
        prompt = (
            "An MCP server is requesting structured form input during an automated test.\n"
            f"Server prompt: {params.message}\n"
            f"Required JSON Schema:\n```json\n{json.dumps(params.requested_schema, indent=2)}\n```\n"
            "Respond ONLY with a valid JSON object matching the requested schema."
        )
        try:
            completion = client.chat.completions.create(
                model=model,
                messages=[ChatCompletionUserMessageParam(role="user", content=prompt)],
            )
            if inspect.isawaitable(completion):
                completion = await completion
            content_text = completion.choices[0].message.content or ""
            parsed = parse_json_completion(content_text)
            if isinstance(parsed, dict):
                validator = Draft202012Validator(params.requested_schema)
                if not list(validator.iter_errors(parsed)):
                    return ElicitResult(action="accept", content=parsed)
        except Exception as exc:
            logger.warning(
                f"LLM elicitation callback failed, cancelling elicitation: {exc}"
            )

    return ElicitResult(action="cancel")


async def list_roots_callback(
    request_counters: dict[str, int],
    context: ClientRequestContext,
) -> ListRootsResult:
    """Callback for handling list roots requests from the server.

    Tracks the number of list roots requests and returns a dummy root.

    Args:
        request_counters: Dict containing request counters for tracking
        context: The request context from the MCP session

    Returns:
        ListRootsResult with a dummy file root
    """
    request_counters["list_roots"] += 1
    return ListRootsResult(roots=[Root(uri=FileUrl("file://dummy.txt"))])


async def logging_callback(
    request_counters: dict[str, int],
    params: LoggingMessageNotificationParams,
) -> None:
    """Callback for handling logging notifications from the server.

    Tracks the number of logging requests received.

    Args:
        request_counters: Dict containing request counters for tracking
        params: Parameters containing the logging message
    """
    request_counters["logging"] += 1
