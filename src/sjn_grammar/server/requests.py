"""Bounded HTTP body reads and strict request models."""

import asyncio
import json
from time import monotonic
from typing import Annotated, Any, Literal, TypeVar

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import ClientDisconnect

from sjn_grammar.server.errors import APIError, deadline_error


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class GrammarRequest(StrictModel):
    grammar: str | None = None
    json_schema: dict[str, Any] | None = None
    start: str | None = None


class ValidateRequest(GrammarRequest):
    text: str


class SamplingRequest(StrictModel):
    model: str | None = None
    stream: bool = False
    temperature: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0.0
    top_k: Annotated[int, Field(ge=1)] | None = None
    top_p: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)] | None = None
    seed: int | None = None


class GenerateRequest(GrammarRequest, SamplingRequest):
    prompt: str
    max_new_tokens: Annotated[int, Field(ge=0)] | None = None
    diagnostics: bool = False


class Message(StrictModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatSchema(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=64)]
    definition: Annotated[dict[str, Any], Field(alias="schema")]
    strict: Literal[True] = True
    description: str | None = None


class ResponseFormat(StrictModel):
    type: Literal["json_schema"]
    json_schema: ChatSchema


class ChatRequest(SamplingRequest):
    messages: Annotated[list[Message], Field(min_length=1)]
    response_format: ResponseFormat | None = None
    grammar: str | None = None
    max_tokens: Annotated[int, Field(ge=0)] | None = None
    max_completion_tokens: Annotated[int, Field(ge=0)] | None = None


T = TypeVar("T", bound=BaseModel)


async def read_request(
    request: Request, model: type[T], *, max_bytes: int, deadline: float
) -> T:
    body = bytearray()
    try:
        async with asyncio.timeout(max(0.0, deadline - monotonic())):
            async for chunk in request.stream():
                if len(body) + len(chunk) > max_bytes:
                    raise APIError(
                        413, "body_too_large", "Request body exceeds its byte limit."
                    )
                body.extend(chunk)
    except TimeoutError as error:
        raise deadline_error() from error
    except ClientDisconnect as error:
        raise APIError(499, "disconnected", "Client disconnected.") from error

    try:
        decoded = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique_keys,
            parse_constant=_invalid_constant,
        )
    except (ValueError, RecursionError) as error:
        raise APIError(
            400, "invalid_json", "Expected a strict UTF-8 JSON body."
        ) from error
    try:
        return model.model_validate(decoded)
    except ValidationError as error:
        details = [
            {"path": list(item["loc"]), "code": item["type"], "message": item["msg"]}
            for item in error.errors(include_input=False, include_context=False)
        ]
        raise APIError(
            422,
            "invalid_request",
            "Request fields did not pass validation.",
            details=details,
        ) from error


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError("nonfinite JSON constant")
