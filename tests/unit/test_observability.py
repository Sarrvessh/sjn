import logging

import pytest

from sjn_grammar import GrammarEngine, SyntheticTokenizer, Vocabulary
from sjn_grammar.backends import MockBackend
from sjn_grammar.telemetry import OperationEvent


def test_observers_receive_content_free_cache_and_generation_events() -> None:
    records: list[OperationEvent] = []
    engine = GrammarEngine.from_ebnf('s = "private-content";', observer=records.append)
    tokenizer = SyntheticTokenizer(
        Vocabulary((b"private-content", None), frozenset({1}))
    )
    backend = MockBackend(tokenizer, lambda *_: [0, 100])
    optimizer = engine.mask_optimizer(tokenizer)
    for _ in range(2):
        result = engine.generate(
            backend=backend,
            prompt="private-prompt",
            observer=records.append,
            optimizer=optimizer,
        )
        assert result.status == "completed"
    assert [event.outcome for event in records if event.operation == "cache"] == [
        "miss",
        "miss",
        "hit",
        "hit",
    ]
    assert {event.operation for event in records} == {
        "compile",
        "mask",
        "cache",
        "forward",
        "sample",
        "transition",
        "validation",
        "generation",
    }
    assert all(
        event.duration_seconds >= 0 and event.started_ns > 0 for event in records
    )
    assert "private" not in repr(records)


def test_observer_failure_does_not_change_generation(caplog) -> None:
    def failing(_event: OperationEvent) -> None:
        raise RuntimeError("private-key")

    engine = GrammarEngine.from_ebnf('s = "x";')
    tokenizer = SyntheticTokenizer(Vocabulary((b"x", None), frozenset({1})))
    backend = MockBackend(tokenizer, lambda *_: [0, 100])
    with caplog.at_level(logging.WARNING):
        result = engine.generate(backend=backend, prompt="secret", observer=failing)
    assert result.status == "completed"
    assert "Runtime observer failed" in caplog.text
    assert "private-key" not in caplog.text


def test_optional_opentelemetry_exporter() -> None:
    sdk = pytest.importorskip("opentelemetry.sdk.trace")
    exporters = pytest.importorskip("opentelemetry.sdk.trace.export")
    in_memory = pytest.importorskip(
        "opentelemetry.sdk.trace.export.in_memory_span_exporter"
    )
    from sjn_grammar.telemetry.opentelemetry import OpenTelemetryObserver

    provider = sdk.TracerProvider()
    captured = in_memory.InMemorySpanExporter()
    provider.add_span_processor(exporters.SimpleSpanProcessor(captured))
    observer = OpenTelemetryObserver(provider.get_tracer("test"))
    engine = GrammarEngine.from_ebnf('s = "a";', observer=observer)
    assert engine.validate("a", observer=observer).grammar_valid
    assert not engine.validate("b", observer=observer).grammar_valid
    spans = captured.get_finished_spans()
    assert [span.name for span in spans] == [
        "sjn.compile",
        "sjn.validation",
        "sjn.validation",
    ]
    assert spans[-1].attributes == {"sjn.outcome": "invalid"}
    assert all(span.end_time >= span.start_time for span in spans)
    provider.shutdown()
