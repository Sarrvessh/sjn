import asyncio
import json
from unittest.mock import patch

import httpx

from sjn_grammar.server import ServerConfig, create_app
from sjn_grammar.server.openrouter import generate


def test_hosted_request_and_playground_validation(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    seen = []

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

    def fake_urlopen(request, timeout):
        seen.append(json.loads(request.data))
        return Response()

    async def run():
        app = create_app({}, config=ServerConfig(playground=True, prometheus=False))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            result = await client.post(
                "/playground/openrouter",
                json={
                    "prompt": "Say yes",
                    "json_schema": {
                        "type": "object",
                        "properties": {"answer": {"enum": ["yes", "no"]}},
                        "required": ["answer"],
                        "additionalProperties": False,
                    },
                },
            )
            assert result.status_code == 200
            assert result.json()["validation"]["grammar_valid"] is True

    with patch("sjn_grammar.server.openrouter.urlopen", fake_urlopen):
        asyncio.run(run())
    assert seen[0]["model"] == "stealth/tinsel-alpha"
    assert seen[0]["provider"]["require_parameters"] is True
    assert seen[0]["response_format"]["json_schema"]["strict"] is True


def test_missing_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    import pytest

    from sjn_grammar.server.errors import APIError

    with pytest.raises(APIError, match="OPENROUTER_API_KEY"):
        generate("hello", {"type": "string"}, 10)
