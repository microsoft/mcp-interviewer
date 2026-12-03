import inspect
import json
import logging
import traceback
from collections.abc import Sequence
from typing import Any, TypeVar

import pydantic
from openai import BadRequestError, UnprocessableEntityError
from openai.lib._pydantic import to_strict_json_schema
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionUserMessageParam,
)
from pydantic import BaseModel

from ..models import Client

logger = logging.getLogger(__name__)


def parse_json_completion(completion: str) -> Any:
    """Parse a JSON payload from an LLM completion, tolerating optional markdown fences."""
    text = completion.strip()
    if text.startswith("```"):
        first_newline = text.find("\n")
        if first_newline != -1:
            text = text[first_newline + 1 :]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    return json.loads(text)


def _schema_has_open_objects(node: Any) -> bool:
    """Return True if any object node in a JSON schema allows arbitrary additionalProperties."""
    if isinstance(node, dict):
        if (
            node.get("type") == "object"
            and node.get("additionalProperties") is not False
        ):
            return True
        return any(_schema_has_open_objects(v) for v in node.values())
    if isinstance(node, list):
        return any(_schema_has_open_objects(item) for item in node)
    return False


def supports_strict_structured_outputs(response_model: type[BaseModel]) -> bool:
    """Check whether response_model produces a strict OpenAI Structured Outputs schema."""
    try:
        schema = to_strict_json_schema(response_model)
    except Exception:
        return False
    return not _schema_has_open_objects(schema)


TResponseModel = TypeVar("TResponseModel", bound=BaseModel)


async def _try_structured_parse(
    client: Client,
    model: str,
    messages: list[ChatCompletionMessageParam],
    response_model: type[TResponseModel],
) -> TResponseModel | None:
    """Attempt native Structured Outputs via chat.completions.parse; return None on fallback."""
    completions_api = getattr(getattr(client, "chat", None), "completions", None)
    parse_fn = getattr(completions_api, "parse", None)
    if parse_fn is None or not supports_strict_structured_outputs(response_model):
        return None

    try:
        completion = parse_fn(
            model=model,
            messages=messages,
            response_format=response_model,
        )
        if inspect.isawaitable(completion):
            completion = await completion
        parsed = completion.choices[0].message.parsed
        if isinstance(parsed, response_model):
            return parsed
        if parsed is not None:
            return response_model.model_validate(parsed)
    except (
        BadRequestError,
        UnprocessableEntityError,
        NotImplementedError,
        AttributeError,
        TypeError,
    ) as exc:
        logger.debug(
            f"Native structured outputs unavailable for {response_model.__name__}, falling back to JSON completion: {exc}"
        )
    return None


async def _create_completion_with_json_mode(
    client: Client,
    model: str,
    messages: list[ChatCompletionMessageParam],
    use_json_mode: bool,
):
    """Call chat.completions.create with optional JSON mode and automatic fallback."""
    if use_json_mode:
        try:
            completion = client.chat.completions.create(
                model=model,
                messages=messages,
                response_format={"type": "json_object"},
            )
            if inspect.isawaitable(completion):
                completion = await completion
            return completion, True
        except (BadRequestError, UnprocessableEntityError, TypeError) as exc:
            logger.debug(
                f"JSON response_format unsupported by provider, retrying plain completion: {exc}"
            )

    completion = client.chat.completions.create(
        model=model,
        messages=messages,
    )
    if inspect.isawaitable(completion):
        completion = await completion
    return completion, False


async def create_typed_completion(
    client: Client,
    model: str,
    initial_messages: Sequence[ChatCompletionMessageParam],
    response_model: type[TResponseModel],
    max_retries: int = 2,
) -> TResponseModel:
    """Request a typed Pydantic response from an OpenAI-compatible client.

    Uses native Structured Outputs (chat.completions.parse) when the model schema is
    strict-compatible, and falls back to JSON-mode chat completions with bounded retries.
    Omits explicit temperature so reasoning models (o-series, GPT-5) work out of the box.
    """
    max_retries = max(0, max_retries)
    messages = list(initial_messages)

    parsed = await _try_structured_parse(client, model, messages, response_model)
    if parsed is not None:
        return parsed

    use_json_mode = True
    for _ in range(max_retries + 1):
        completion, use_json_mode = await _create_completion_with_json_mode(
            client, model, messages, use_json_mode
        )

        content = completion.choices[0].message.content
        messages.append(
            ChatCompletionAssistantMessageParam(role="assistant", content=content)
        )

        if not content:
            raise ValueError("chat completion content was None")

        try:
            response = parse_json_completion(content)
            return response_model.model_validate(response)
        except (json.decoder.JSONDecodeError, pydantic.ValidationError) as e:
            logger.debug("Invalid JSON completion received: %s", content)
            logger.warning("Error parsing structured JSON completion: %s", e)
            tb_str = traceback.format_exc()
            messages.append(
                ChatCompletionUserMessageParam(
                    role="user",
                    content=f"Error parsing json: {e}\nTraceback:\n{tb_str}",
                )
            )
    raise RuntimeError("Exceeded maximum retries")
