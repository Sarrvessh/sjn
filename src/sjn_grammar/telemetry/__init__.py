"""Dependency-free runtime events and optional observability adapters."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from logging import getLogger
from time import perf_counter, time_ns

_LOG = getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OperationEvent:
    operation: str
    outcome: str
    started_ns: int
    duration_seconds: float


Observer = Callable[[OperationEvent], None]


@dataclass(slots=True)
class Measurement:
    outcome: str = "ok"
    duration: float = 0.0


@contextmanager
def measure(observer: Observer | None, operation: str) -> Iterator[Measurement]:
    measurement = Measurement()
    started = time_ns() if observer is not None else 0
    clock = perf_counter()
    try:
        yield measurement
    except GeneratorExit:
        measurement.outcome = "cancelled"
        raise
    except BaseException:
        measurement.outcome = "error"
        raise
    finally:
        measurement.duration = perf_counter() - clock
        if observer is not None:
            event = OperationEvent(
                operation, measurement.outcome, started, measurement.duration
            )
            try:
                observer(event)
            except Exception:
                _LOG.warning("Runtime observer failed")
