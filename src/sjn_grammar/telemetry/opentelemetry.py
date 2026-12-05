"""Emit completed runtime operations as OpenTelemetry spans."""

from importlib import import_module
from typing import Any

from sjn_grammar.telemetry import OperationEvent


class OpenTelemetryObserver:
    def __init__(self, tracer: Any = None) -> None:
        try:
            trace = import_module("opentelemetry.trace")
        except ImportError as error:
            raise ImportError("Install sjn-grammar[telemetry] for tracing.") from error
        self._tracer = trace.get_tracer("sjn_grammar") if tracer is None else tracer
        self._trace = trace

    def __call__(self, event: OperationEvent) -> None:
        span = self._tracer.start_span(
            f"sjn.{event.operation}",
            start_time=event.started_ns,
            attributes={"sjn.outcome": event.outcome},
        )
        if event.outcome == "error":
            span.set_status(self._trace.StatusCode.ERROR)
        span.end(end_time=event.started_ns + round(event.duration_seconds * 1e9))
