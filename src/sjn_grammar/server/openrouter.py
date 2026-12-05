"""Hosted structured generation through OpenRouter."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import HTTPErrorProcessor, Request, build_opener

import simplejson  # type: ignore[import-untyped]

from sjn_grammar.server.errors import APIError

MODEL = "stealth/tinsel-alpha"
URL = "https://openrouter.ai/api/v1/chat/completions"


class _ProviderStatus(HTTPErrorProcessor):
    def http_response(self, request: Request, response):  # type: ignore[no-untyped-def]
        if not 200 <= response.code < 300:
            response.close()
            raise HTTPError(
                request.full_url,
                response.code,
                "Provider error",
                response.headers,
                None,
            )
        return response

    https_response = http_response


urlopen = build_opener(_ProviderStatus()).open


def canonicalize(text: str, schema: dict[str, object]) -> str:
    """Order object members by schema for SJN's canonical JSON grammar."""

    def reorder(value: object, spec: object) -> object:
        if not isinstance(spec, dict):
            return value
        if isinstance(value, dict):
            properties = spec.get("properties", {})
            if not isinstance(properties, dict):
                return value
            keys = [k for k in properties if k in value]
            keys.extend(k for k in value if k not in properties)
            return {k: reorder(value[k], properties.get(k)) for k in keys}
        if isinstance(value, list):
            return [reorder(item, spec.get("items")) for item in value]
        return value

    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON object member")
        return result

    return str(
        simplejson.dumps(
            reorder(
                simplejson.loads(
                    text, object_pairs_hook=unique, use_decimal=True, allow_nan=False
                ),
                schema,
            ),
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
            use_decimal=True,
        )
    )


def generate(
    prompt: str,
    schema: dict[str, object],
    max_tokens: int,
    *,
    api_key: str | None = None,
    model: str = MODEL,
) -> str:
    key = (
        os.environ.get("OPENROUTER_API_KEY", "").strip() if api_key is None else api_key
    )
    if not key:
        raise APIError(503, "missing_api_key", "Set OPENROUTER_API_KEY on the server.")
    if schema.get("type") != "object":
        raise APIError(
            422,
            "schema_root",
            "OpenRouter requires a root object schema. Wrap your fields in an "
            "object with type, properties, and required.",
        )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "output", "strict": True, "schema": schema},
        },
        "provider": {"require_parameters": True},
    }
    request = Request(
        URL,
        data=json.dumps(payload, allow_nan=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=55) as response:
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise APIError(
                    502, "resource_exhausted", "Provider response exceeded its limit."
                )
            data = json.loads(raw)
    except HTTPError as error:
        raise APIError(
            502, "openrouter_error", f"OpenRouter returned HTTP {error.code}."
        ) from error
    except (URLError, TimeoutError, ValueError) as error:
        raise APIError(502, "openrouter_error", "OpenRouter request failed.") from error
    try:
        choice = data["choices"][0]
        content = choice["message"]["content"]
        if choice.get("finish_reason") == "length":
            raise APIError(
                502, "token_limit_reached", "The model exhausted its token budget."
            )
        if choice.get("finish_reason") != "stop" or not isinstance(content, str):
            raise ValueError("incomplete output")
        return content
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise APIError(
            502, "openrouter_incomplete", "OpenRouter returned an incomplete response."
        ) from error
