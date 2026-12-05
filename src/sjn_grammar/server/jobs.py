"""Bounded worker admission and thread-to-ASGI streaming."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import CancelledError as PublishCancelled
from logging import getLogger
from threading import BoundedSemaphore, Event
from time import monotonic
from typing import Generic, TypeVar

from sjn_grammar import TokenEvent
from sjn_grammar.server.errors import APIError, deadline_error

T = TypeVar("T")
_LOG = getLogger(__name__)
_POLL = 0.1


class Job(Generic[T]):
    def __init__(
        self,
        gate: BoundedSemaphore,
        deadline: float,
        buffer: int,
        run: Callable[["Job[T]"], T],
    ) -> None:
        self._deadline = deadline
        self._cancelled = Event()
        self._loop = asyncio.get_running_loop()
        self._events: asyncio.Queue[TokenEvent] = asyncio.Queue(maxsize=buffer)
        self._task = self._loop.create_task(asyncio.to_thread(self._worker, gate, run))

    def _worker(
        self, gate: BoundedSemaphore, run: Callable[["Job[T]"], T]
    ) -> T | APIError:
        try:
            if self._remaining() <= 0:
                return deadline_error()
            if self._cancelled.is_set():
                return APIError(499, "cancelled", "Request was cancelled.")
            return run(self)
        except APIError as error:
            return error
        except Exception:
            _LOG.error("Request worker failed")
            return APIError(500, "backend_error", "The request worker failed.")
        finally:
            gate.release()

    def _remaining(self) -> float:
        return self._deadline - monotonic()

    def cancelled(self) -> bool:
        return self._cancelled.is_set() or self._remaining() <= 0

    def cancel(self) -> None:
        self._cancelled.set()

    def publish(self, event: TokenEvent) -> bool:
        if self.cancelled():
            return False
        delivery = asyncio.run_coroutine_threadsafe(self._events.put(event), self._loop)
        while not self.cancelled():
            try:
                delivery.result(timeout=max(0, min(_POLL, self._remaining())))
                return True
            except TimeoutError:
                continue
            except PublishCancelled:
                return False
        delivery.cancel()
        return False

    async def tokens(self) -> AsyncIterator[TokenEvent]:
        while not self._task.done() or not self._events.empty():
            remaining = self._remaining()
            if remaining <= 0:
                raise deadline_error()
            try:
                event = await asyncio.wait_for(
                    self._events.get(), timeout=min(remaining, _POLL)
                )
            except TimeoutError:
                continue
            yield event

    async def result(
        self, disconnected: Callable[[], Awaitable[bool]] | None = None
    ) -> T:
        try:
            while not self._task.done():
                remaining = self._remaining()
                if remaining <= 0:
                    raise deadline_error()
                if disconnected is not None and await disconnected():
                    raise APIError(499, "disconnected", "Client disconnected.")
                await asyncio.wait((self._task,), timeout=min(remaining, _POLL))
            if self._remaining() <= 0:
                raise deadline_error()
            outcome = self._task.result()
            if isinstance(outcome, APIError):
                raise outcome
            return outcome
        finally:
            self.cancel()


class WorkerPool:
    def __init__(self, limit: int, buffer: int) -> None:
        self._gate = BoundedSemaphore(limit)
        self._buffer = buffer

    def submit(self, deadline: float, run: Callable[[Job[T]], T]) -> Job[T]:
        if deadline <= monotonic():
            raise deadline_error()
        if not self._gate.acquire(blocking=False):
            raise APIError(429, "server_busy", "All request workers are busy.")
        try:
            return Job(self._gate, deadline, self._buffer, run)
        except BaseException:
            self._gate.release()
            raise
