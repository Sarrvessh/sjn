"""Prometheus exporter for content-free SJN operation events."""

from importlib import import_module

from sjn_grammar.telemetry import OperationEvent


class PrometheusObserver:
    def __init__(self) -> None:
        try:
            library = import_module("prometheus_client")
        except ImportError as error:
            raise ImportError(
                "Install sjn-grammar[telemetry] for Prometheus."
            ) from error
        self._library = library
        self._registry = library.CollectorRegistry()
        self._operations = library.Counter(
            "sjn_operations_total",
            "SJN runtime operations",
            ("operation", "outcome"),
            registry=self._registry,
        )
        self._duration = library.Histogram(
            "sjn_operation_duration_seconds",
            "SJN operation duration",
            ("operation",),
            registry=self._registry,
        )

    def __call__(self, event: OperationEvent) -> None:
        self._operations.labels(event.operation, event.outcome).inc()
        self._duration.labels(event.operation).observe(event.duration_seconds)

    def render(self) -> tuple[bytes, str]:
        payload: bytes = self._library.generate_latest(self._registry)
        media_type: str = self._library.CONTENT_TYPE_LATEST
        return payload, media_type
