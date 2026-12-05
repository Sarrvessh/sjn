"""Apply byte limits before FastAPI reads JSON, including chunked requests."""

from uuid import uuid4

from starlette.responses import JSONResponse


class PlatformTransport:
    def __init__(self, app, max_body=128 * 1024):
        self.app = app
        self.max_body = max_body

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        correlation = str(uuid4()).encode()

        async def send_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-correlation-id", correlation),
                    (b"x-content-type-options", b"nosniff"),
                    (b"cache-control", b"no-store"),
                ]
            await send(message)

        if scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send_headers)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(chunk) + len(body) > self.max_body:
                response = JSONResponse({"error": {"code": "request_too_large"}}, 413)
                return await response(scope, receive, send_headers)
            body.extend(chunk)
            if not message.get("more_body"):
                break
        pending = True

        async def bounded_receive():
            nonlocal pending
            if pending:
                pending = False
                return {"type": "http.request", "body": bytes(body)}
            return await receive()

        await self.app(scope, bounded_receive, send_headers)
