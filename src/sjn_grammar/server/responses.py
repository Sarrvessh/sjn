"""JSON and SSE representations for native generation and chat."""

import json as _stdlib_json
from dataclasses import asdict, dataclass
from importlib import import_module
from time import time
from uuid import uuid4

from fastapi import Response

from sjn_grammar import GenerationResult, GenerationStatus
from sjn_grammar.server.errors import APIError

try:
    _json = import_module("simplejson")
except ModuleNotFoundError:  # Keep the server usable in minimal installations.
    _json = _stdlib_json


def dumps(payload: object) -> str:
    text: str = _json.dumps(
        payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    )
    return text


def json_response(payload: object, status: int = 200) -> Response:
    return Response(dumps(payload), status_code=status, media_type="application/json")


def sse(payload: object, *, event: str | None = None) -> str:
    prefix = "" if event is None else f"event: {event}\n"
    return f"{prefix}data: {dumps(payload)}\n\n"


def require_success(result: GenerationResult) -> None:
    if result.status == GenerationStatus.COMPLETED:
        return
    status, message = {
        GenerationStatus.TOKEN_LIMIT_REACHED: (
            422,
            "Output is incomplete at the token limit.",
        ),
        GenerationStatus.NO_VALID_TOKENS: (
            422,
            "No valid scored continuation token remains.",
        ),
        GenerationStatus.CANCELLED: (499, "Generation was cancelled."),
        GenerationStatus.RESOURCE_LIMIT_REACHED: (
            422,
            "Generation exhausted a resource budget.",
        ),
        GenerationStatus.INVALID_LOGITS: (500, "The model returned invalid scores."),
        GenerationStatus.VALIDATION_FAILED: (
            422,
            "Completed output failed final validation.",
        ),
    }[result.status]
    details = None if result.validation is None else asdict(result.validation)
    raise APIError(status, result.status, message, details=details)


def native_result(result: GenerationResult) -> dict[str, object]:
    return {
        "status": result.status,
        "text": result.text,
        "token_ids": result.token_ids,
        "parsed": result.parsed,
        "validation": None if result.validation is None else asdict(result.validation),
        "metrics": [asdict(step) for step in result.metrics],
    }


@dataclass(frozen=True, slots=True)
class ChatResponse:
    model: str
    id: str
    created: int

    @classmethod
    def new(cls, model: str) -> "ChatResponse":
        return cls(model, f"chatcmpl-{uuid4().hex}", int(time()))

    def chunk(
        self, delta: dict[str, str], *, finish_reason: str | None = None
    ) -> dict[str, object]:
        return {
            **asdict(self),
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
        }

    def completion(
        self, result: GenerationResult, finish_reason: str
    ) -> dict[str, object]:
        return {
            **asdict(self),
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": result.text},
                    "finish_reason": finish_reason,
                }
            ],
        }
