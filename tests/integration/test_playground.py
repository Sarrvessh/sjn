import asyncio
import json

import pytest

from sjn_grammar import SyntheticTokenizer, Vocabulary
from sjn_grammar.backends import MockBackend
from sjn_grammar.server import ServerConfig, create_app

httpx = pytest.importorskip("httpx")
pytest.importorskip("fastapi")
pytest.importorskip("simplejson")


def test_playground_routes_report_actual_mask_and_comparison() -> None:
    vocabulary = Vocabulary((b"\xc3", b"\xa9", b"bad", None), frozenset({3}))
    backend = MockBackend(SyntheticTokenizer(vocabulary), lambda *_: [1, 1, 100, 99])
    body = {
        "grammar": 'answer = "é";',
        "prompt": "Generate an answer",
        "max_new_tokens": 3,
    }

    async def verify() -> None:
        off = create_app({"mock": backend}, config=ServerConfig(prometheus=False))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=off), base_url="http://test"
        ) as client:
            assert (await client.get("/playground/")).status_code == 404
            result = await client.post(
                "/v1/generate", json={**body, "diagnostics": True}
            )
            assert result.status_code == 403

        on = create_app(
            {"mock": backend},
            config=ServerConfig(
                playground=True, prometheus=False, optimized_masks=True
            ),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=on), base_url="http://test"
        ) as client:
            page = await client.get("/playground/")
            assert "Structured generation" in page.text
            assert "default-src 'none'" in page.headers["content-security-policy"]
            assert (await client.get("/playground/assets/app.js")).status_code == 200
            assert (
                await client.get("/playground/assets/styles.css")
            ).status_code == 200
            report = await client.post(
                "/v1/grammar/compile", json={"grammar": body["grammar"]}
            )
            assert report.json()["compile_seconds"] >= 0
            result = await client.post(
                "/v1/generate", json={**body, "diagnostics": True, "stream": True}
            )
            frames = [
                json.loads(line[6:])
                for line in result.text.splitlines()
                if line.startswith("data: ")
            ]
            first = frames[0]["diagnostic"]
            assert first["rejected_token_count"] == 3
            assert first["raw_top"][0]["token_id"] == 2
            assert first["raw_top"][0]["allowed"] is False
            assert [item["token_id"] for item in first["allowed_top"]] == [0]
            assert frames[1]["diagnostic"]["state"]["pending_utf8_bytes"] == 1
            assert frames[2]["diagnostic"]["state"]["accepting"]
            assert frames[-1]["text"] == "é"
            result = await client.post("/playground/compare", json=body)
            assert result.json()["text"] == "badbadbad"
            assert result.json()["validation"]["grammar_valid"] is False

    asyncio.run(verify())
