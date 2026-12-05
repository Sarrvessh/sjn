import asyncio
import json
from decimal import Decimal
from threading import Event

import pytest

from sjn_grammar import SyntheticTokenizer, Vocabulary
from sjn_grammar.backends import MockBackend
from sjn_grammar.server import ServerConfig, create_app

httpx = pytest.importorskip("httpx")
pytest.importorskip("fastapi")
pytest.importorskip("simplejson")
pytest.importorskip("prometheus_client")

_SCHEMA = {
    "type": "object",
    "properties": {"price": {"type": "number"}},
    "required": ["price"],
    "additionalProperties": False,
}
_TEXT = '{"price":1.234567890123456789e400}'
_GRAMMAR = 's = "yes";'


def _mock(*, fragments=(b"yes", _TEXT.encode(), None), seen=None):
    eos = len(fragments) - 1
    tok = SyntheticTokenizer(Vocabulary(fragments, frozenset({eos})), (0,))

    def scores(prompt, generated):
        if seen is not None:
            seen.append((prompt, generated))
        return [0] * eos + [100]

    return MockBackend(tok, scores)


def _client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


def _events(text):
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        event = next((line[7:] for line in lines if line.startswith("event: ")), None)
        payload = next(line[6:] for line in lines if line.startswith("data: "))
        yield event, payload if payload == "[DONE]" else json.loads(payload)


def test_compile_validate_generate_and_metrics() -> None:
    events = []
    app = create_app(
        {"demo": _mock()},
        observer=events.append,
        config=ServerConfig(optimized_masks=True),
    )

    async def check():
        async with _client(app) as client:
            assert (await client.get("/health")).json() == {"status": "ok", "models": 1}
            assert (await client.get("/v1/models")).json()["data"][0]["id"] == "demo"
            compiled = await client.post(
                "/v1/grammar/compile", json={"grammar": _GRAMMAR}
            )
            assert compiled.json()["start"] == "s"
            compiled_json = await client.post(
                "/v1/grammar/compile", json={"json_schema": _SCHEMA}
            )
            assert compiled_json.json()["capabilities"]["source"] == "json_schema"
            validated = await client.post(
                "/v1/grammar/validate", json={"grammar": _GRAMMAR, "text": "no"}
            )
            assert validated.json()["grammar_valid"] is False
            result = await client.post(
                "/v1/generate",
                json={
                    "json_schema": _SCHEMA,
                    "prompt": "private-prompt",
                    "model": "demo",
                },
            )
            assert result.status_code == 200
            data = result.json(parse_float=Decimal)
            assert data["parsed"] == {"price": Decimal("1.234567890123456789e400")}
            assert data["validation"]["schema_valid"] is True
            metrics = await client.get("/metrics")
            assert "sjn_operations_total" in metrics.text
            assert "private-prompt" not in metrics.text
            assert "1.234567890123456789" not in metrics.text
            assert "text/plain" in metrics.headers["content-type"]
            assert {event.operation for event in events} >= {
                "compile",
                "transition",
                "forward",
                "validation",
                "generation",
                "mask",
                "sample",
                "cache",
            }

    asyncio.run(check())


def test_body_schema_model_and_option_errors() -> None:
    config = ServerConfig(
        max_body_bytes=300,
        max_prompt_bytes=16,
        max_schema_bytes=30,
        max_new_tokens=4,
        prometheus=False,
    )

    async def check():
        async with _client(create_app({"demo": _mock()}, config=config)) as client:
            for body, code in (
                ({"grammar": "s???", "prompt": "ask"}, "invalid_grammar"),
                (
                    {"grammar": _GRAMMAR, "prompt": "ask", "temperature": True},
                    "invalid_request",
                ),
                (
                    {"grammar": _GRAMMAR, "prompt": "ask", "max_new_tokens": 5},
                    "max_tokens",
                ),
                (
                    {"grammar": _GRAMMAR, "prompt": "ask", "model": "missing"},
                    "model_not_found",
                ),
                ({"prompt": "ask"}, "grammar_required"),
                ({"grammar": _GRAMMAR, "prompt": "🚀" * 5}, "prompt_too_large"),
                (
                    {"grammar": 's = "' + "a" * 40 + '";', "prompt": "ask"},
                    "grammar_too_large",
                ),
            ):
                response = await client.post("/v1/generate", json=body)
                assert response.status_code >= 400
                assert response.json()["error"]["code"] == code
            for malformed in (b"\xff", b'{"grammar":"","grammar":""}', b'{"x":NaN}'):
                reply = await client.post("/v1/grammar/compile", content=malformed)
                assert (reply.status_code, reply.json()["error"]["code"]) == (
                    400,
                    "invalid_json",
                )

            async def chunks():
                yield b"A" * 200
                yield b"B" * 200

            reply = await client.post("/v1/grammar/compile", content=chunks())
            assert (reply.status_code, reply.json()["error"]["code"]) == (
                413,
                "body_too_large",
            )
            assert (await client.get("/metrics")).json()["error"]["code"] == (
                "metrics_disabled"
            )

    asyncio.run(check())


def test_schema_error_carries_pointer_and_token_limit_is_failure() -> None:
    async def check():
        async with _client(create_app({"demo": _mock()})) as client:
            unsupported = await client.post(
                "/v1/grammar/compile",
                json={"json_schema": {"type": "integer", "minimum": 4}},
            )
            assert unsupported.status_code == 422
            assert unsupported.json()["error"]["details"] == {"pointer": "/minimum"}
            payload = {"grammar": _GRAMMAR, "prompt": "x", "max_new_tokens": 0}
            incomplete = await client.post("/v1/generate", json=payload)
            assert incomplete.status_code == 422
            assert incomplete.json()["error"]["code"] == "token_limit_reached"
            reply = await client.post("/v1/generate", json={**payload, "stream": True})
            assert list(_events(reply.text))[0][0] == "error"

    asyncio.run(check())


def test_native_sse_and_chat_subset() -> None:
    seen = []
    backend = _mock(fragments=(b"\xc3", b"\xa9", _TEXT.encode(), None), seen=seen)
    native = {"grammar": 's = "é";', "prompt": "not a grammar prefix", "stream": True}
    chat = {
        "messages": [{"role": "user", "content": "Give a price"}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "price", "schema": _SCHEMA},
        },
        "max_completion_tokens": 4,
    }

    async def check():
        async with _client(create_app({"demo": backend})) as client:
            response = await client.post("/v1/generate", json=native)
            assert response.headers["content-type"].startswith("text/event-stream")
            events = list(_events(response.text))
            assert [kind for kind, _ in events] == ["token", "token", "token", "result"]
            assert [event["text_delta"] for _, event in events[:-1]] == ["", "é", ""]
            assert events[-1][1]["text"] == "é"
            completion = await client.post("/v1/chat/completions", json=chat)
            assert completion.json()["choices"][0]["message"]["content"] == _TEXT
            assert completion.json()["choices"][0]["finish_reason"] == "stop"
            streamed = await client.post(
                "/v1/chat/completions", json={**chat, "stream": True}
            )
            chunks = [data for _, data in _events(streamed.text)]
            assert chunks[0]["choices"][0]["delta"] == {"role": "assistant"}
            assert chunks[1]["choices"][0]["delta"] == {"content": _TEXT}
            assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
            assert chunks[-1] == "[DONE]"
            bad = await client.post("/v1/chat/completions", json={**chat, "n": 2})
            assert bad.json()["error"]["code"] == "invalid_request"
            assert all(prompt == (0,) for prompt, _ in seen)

    asyncio.run(check())


class _BlockingBackend:
    def __init__(self):
        self.tokenizer = SyntheticTokenizer(Vocabulary((b"yes", None), frozenset({1})))
        self.entered = Event()
        self.release = Event()
        self.closed = Event()

    def start(self, prompt_ids):
        return self

    def next_logits(self):
        self.entered.set()
        assert self.release.wait(5), "test did not release the mock worker"
        return (1, 100)

    def append(self, token_id):
        pass

    def close(self):
        self.closed.set()


@pytest.mark.parametrize("stream", [False, True])
def test_timeout_keeps_worker_slot_until_model_exits(stream) -> None:
    backend = _BlockingBackend()
    app = create_app({"demo": backend}, config=ServerConfig(timeout_seconds=0.65))
    payload = {"grammar": _GRAMMAR, "prompt": "wait", "stream": stream}

    async def check():
        async with _client(app) as client:
            request = asyncio.create_task(client.post("/v1/generate", json=payload))
            try:
                assert await asyncio.to_thread(backend.entered.wait, 3)
                expired = await asyncio.wait_for(request, 3)
                if stream:
                    assert (
                        list(_events(expired.text))[0][1]["error"]["code"] == "timeout"
                    )
                else:
                    assert expired.status_code == 504
                    assert expired.json()["error"]["code"] == "timeout"
                busy = await client.post("/v1/generate", json=payload)
                assert busy.status_code == 429
                assert not backend.closed.is_set()
            finally:
                backend.release.set()
            assert await asyncio.to_thread(backend.closed.wait, 2)
            for _ in range(20):
                reply = await client.get("/health")
                assert reply.status_code == 200
                available = await client.post(
                    "/v1/grammar/compile", json=payload_grammar
                )
                if available.status_code == 200:
                    break
                await asyncio.sleep(0.01)
            assert available.status_code == 200

    payload_grammar = {"grammar": _GRAMMAR}
    asyncio.run(check())


@pytest.mark.parametrize("stream", [False, True])
def test_asgi_disconnect_cancels_before_first_token(stream) -> None:
    backend = _BlockingBackend()
    app = create_app({"demo": backend}, config=ServerConfig(timeout_seconds=5))

    async def check():
        incoming = asyncio.Queue()
        messages = []
        payload = json.dumps({"grammar": _GRAMMAR, "prompt": "wait", "stream": stream})
        incoming.put_nowait({"type": "http.request", "body": payload.encode()})

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "method": "POST",
            "path": "/v1/generate",
            "root_path": "",
            "headers": [],
            "query_string": b"",
            "scheme": "http",
            "server": ("test", 80),
            "client": ("test", 1234),
            "http_version": "1.1",
        }
        request = asyncio.create_task(app(scope, incoming.get, send))
        try:
            assert await asyncio.to_thread(backend.entered.wait, 3)
            incoming.put_nowait({"type": "http.disconnect"})
            await asyncio.wait_for(request, 1)
            assert not backend.closed.is_set()
            assert not any(
                b"event: token" in item.get("body", b"") for item in messages
            )
        finally:
            backend.release.set()
        assert await asyncio.to_thread(backend.closed.wait, 2)

    asyncio.run(check())


def test_simultaneous_requests_keep_grammar_state_independent() -> None:
    backend = _mock(fragments=(b"ax", b"by", None))
    app = create_app({"demo": backend}, config=ServerConfig(max_concurrency=2))

    async def check():
        async with _client(app) as client:
            replies = await asyncio.gather(
                *(
                    client.post(
                        "/v1/generate", json={"grammar": grammar, "prompt": "x"}
                    )
                    for grammar in ('s = "ax";', 's = "by";')
                )
            )
            assert [reply.json()["text"] for reply in replies] == ["ax", "by"]

    asyncio.run(check())


def test_backend_error_response_and_log_omit_private_details(caplog) -> None:
    def fail(*_):
        raise RuntimeError("secret-token private-model-log")

    tokenizer = _mock().tokenizer
    app = create_app({"demo": MockBackend(tokenizer, fail)})

    async def check():
        async with _client(app) as client:
            body = {"grammar": _GRAMMAR, "prompt": "secret-input"}
            result = await client.post("/v1/generate", json=body)
            assert result.status_code == 500
            assert result.json()["error"]["code"] == "backend_error"
            assert "secret" not in result.text
            streamed = await client.post("/v1/generate", json={**body, "stream": True})
            assert (
                list(_events(streamed.text))[0][1]["error"]["code"] == "backend_error"
            )
            assert "secret" not in streamed.text

    asyncio.run(check())
    assert "Request worker failed" in caplog.text
    assert "secret" not in caplog.text


def test_deadline_includes_slow_request_body() -> None:
    app = create_app({"demo": _mock()}, config=ServerConfig(timeout_seconds=0.15))

    async def check():
        async def body():
            yield b"{"
            await asyncio.sleep(1)
            yield b"}"

        async with _client(app) as client:
            result = await client.post("/v1/grammar/compile", content=body())
            assert result.status_code == 504
            assert result.json()["error"]["code"] == "timeout"

    asyncio.run(check())
