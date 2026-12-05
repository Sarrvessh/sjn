"""Functional smoke cases covering progressively richer constraints."""

import asyncio
import json
from unittest.mock import patch

import httpx

from sjn_grammar.server import ServerConfig, create_app
from sjn_grammar.server.__main__ import demo_backend


def request(method: str, path: str, payload: dict) -> httpx.Response:
    async def run() -> httpx.Response:
        app = create_app(
            {"demo": demo_backend()},
            config=ServerConfig(playground=True, prometheus=False),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.request(method, path, json=payload)

    return asyncio.run(run())


def test_simple_yes_no_generation() -> None:
    response = request(
        "POST",
        "/v1/generate",
        {"model": "demo", "grammar": 's = "yes" | "no";', "prompt": "answer"},
    )
    assert response.status_code == 200
    assert response.json()["validation"]["grammar_valid"] is True


def test_moderate_nested_schema_compiles_and_validates() -> None:
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}, "count": {"type": "integer"}},
        "required": ["ok", "count"],
        "additionalProperties": False,
    }
    compiled = request("POST", "/v1/grammar/compile", {"json_schema": schema})
    assert compiled.status_code == 200
    validated = request(
        "POST",
        "/v1/grammar/validate",
        {"json_schema": schema, "text": '{"ok":true,"count":2}'},
    )
    assert validated.status_code == 200
    assert validated.json()["grammar_valid"] is True


def test_hard_large_alternative_grammar_compiles() -> None:
    alternatives = " | ".join(f'"item-{index}"' for index in range(80))
    response = request(
        "POST", "/v1/grammar/compile", {"grammar": f"s = {alternatives};"}
    )
    assert response.status_code == 200


def test_hosted_route_end_to_end_with_provider_response(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, maximum):
            return json.dumps(
                {
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": '{"answer":"yes"}'},
                        }
                    ]
                }
            ).encode()

    with patch(
        "sjn_grammar.server.openrouter.urlopen",
        lambda request, timeout: Response(),
    ):
        response = request(
            "POST",
            "/playground/openrouter",
            {
                "prompt": "answer",
                "json_schema": {
                    "type": "object",
                    "properties": {"answer": {"enum": ["yes", "no"]}},
                    "required": ["answer"],
                    "additionalProperties": False,
                },
            },
        )
    assert response.status_code == 200
    assert response.json()["validation"]["grammar_valid"] is True
