"""Fixed, operator-approved chat completion endpoints scoped to one workspace."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from fastapi import HTTPException

from sjn_grammar.server.errors import APIError


def endpoint(name, workspace):
    # Only trusted service configuration supplies a URL. A workspace selects a name.
    data = (
        json.loads(os.environ.get("SJN_COMPATIBLE_ENDPOINTS", "{}"))
        .get(str(workspace), {})
        .get(name)
    )
    if not isinstance(data, str):
        raise HTTPException(422, "Endpoint is unavailable to this workspace")
    url = urlsplit(data)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise HTTPException(503, "Compatible endpoint configuration is invalid")
    return data


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def generate(url, token, model, prompt, schema, max_tokens):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "output", "strict": True, "schema": schema},
        },
    }
    req = Request(
        url,
        data=json.dumps(payload, allow_nan=False).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        },
    )
    try:
        with build_opener(NoRedirect()).open(req, timeout=55) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise APIError(502, "resource_exhausted", "Provider response too large")
        choice = json.loads(raw)["choices"][0]
        if choice["finish_reason"] == "length":
            raise APIError(422, "token_limit_reached", "Output token budget exhausted")
        if choice["finish_reason"] != "stop" or not isinstance(
            choice["message"]["content"], str
        ):
            raise APIError(502, "incomplete", "Provider response incomplete")
        return choice["message"]["content"]
    except TimeoutError:
        raise APIError(504, "timeout", "Provider timed out") from None
    except (HTTPError, URLError, TypeError, ValueError, KeyError, IndexError):
        raise APIError(
            502, "provider_unavailable", "Compatible endpoint request failed"
        ) from None
