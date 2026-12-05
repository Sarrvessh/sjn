"""Keep ASGI disconnect monitoring active while an inference worker runs."""

import asyncio
from collections.abc import AsyncGenerator, Callable

from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send


class EventStream(StreamingResponse):
    def __init__(
        self, content: AsyncGenerator[str, None], on_disconnect: Callable[[], None]
    ) -> None:
        super().__init__(
            content,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        self._content = content
        self._cancel = on_disconnect

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def disconnected() -> None:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return

        producer = asyncio.create_task(self.stream_response(send))
        monitor = asyncio.create_task(disconnected())
        try:
            done, _ = await asyncio.wait(
                (producer, monitor), return_when=asyncio.FIRST_COMPLETED
            )
            if producer in done:
                try:
                    producer.result()
                except OSError:
                    # The ASGI peer may close before receive surfaces disconnect.
                    pass
            if monitor in done:
                monitor.result()
        finally:
            self._cancel()
            producer.cancel()
            monitor.cancel()
            await asyncio.gather(producer, monitor, return_exceptions=True)
            await self._content.aclose()
