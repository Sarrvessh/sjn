from collections.abc import Sequence
from random import Random

import pytest

from sjn_grammar import (
    GenerationOptions,
    GenerationResult,
    GenerationStatus,
    GrammarEngine,
    GrammarLimits,
    SyntheticTokenizer,
    TokenEvent,
    Vocabulary,
)
from sjn_grammar.backends import MockBackend
from sjn_grammar.decoding.sampler import sample_token


def test_prompt_is_excluded_and_stream_emits_complete_utf8() -> None:
    engine = GrammarEngine.from_ebnf('s = "é!";')
    tokenizer = SyntheticTokenizer(
        Vocabulary((b"\xc3", b"\xa9", b"!", b"invalid", None), frozenset({4})),
        prompt_ids=(3, 3),
    )
    seen = []

    def scores(prompt: tuple[int, ...], generated: tuple[int, ...]) -> list[float]:
        seen.append((prompt, generated))
        return [0, 0, 0, 100, 100]

    backend = MockBackend(tokenizer, scores)
    events = list(engine.stream(backend=backend, prompt="not grammar input"))
    tokens = [event for event in events if isinstance(event, TokenEvent)]
    result = events[-1]
    assert isinstance(result, GenerationResult)
    assert result.status == GenerationStatus.COMPLETED
    assert result.text == "é!"
    assert result.token_ids == (0, 1, 2)
    assert result.validation is not None and result.validation.grammar_valid
    assert result.metrics == tuple(tokens)
    assert [event.text_delta for event in tokens] == ["", "é", "!", ""]
    assert [event.allowed_token_count for event in tokens] == [1, 1, 1, 1]
    assert [event.token_id for event in tokens] == [0, 1, 2, 4]
    assert seen == [((3, 3), suffix) for suffix in [(), (0,), (0, 1), (0, 1, 2)]]
    for event in tokens:
        assert event.mask_seconds >= 0
        assert event.forward_seconds >= 0
        assert event.sampling_seconds >= 0


@pytest.mark.parametrize(
    ("limit", "status", "text"),
    [
        (0, GenerationStatus.TOKEN_LIMIT_REACHED, ""),
        (1, GenerationStatus.TOKEN_LIMIT_REACHED, "a"),
        (2, GenerationStatus.COMPLETED, "ab"),
    ],
)
def test_token_limit_requires_acceptance(
    limit: int, status: GenerationStatus, text: str
) -> None:
    engine = GrammarEngine.from_ebnf('s = "ab";')
    tokenizer = SyntheticTokenizer(Vocabulary((b"a", b"b", None), frozenset({2})))
    result = engine.generate(
        backend=MockBackend(tokenizer, lambda *_: [0, 0, 100]),
        prompt="",
        options=GenerationOptions(max_new_tokens=limit),
    )
    assert result.status == status
    assert result.text == text


def test_nullable_grammar_can_complete_without_model_call() -> None:
    engine = GrammarEngine.from_ebnf('s = "";')
    tokenizer = SyntheticTokenizer(Vocabulary((None,), frozenset({0})))

    def fail(*_: object) -> list[float]:
        pytest.fail("no model call is required for a zero-token budget")

    result = engine.generate(
        backend=MockBackend(tokenizer, fail),
        prompt="",
        options=GenerationOptions(max_new_tokens=0),
    )
    assert result.status == GenerationStatus.COMPLETED
    assert result.text == ""


@pytest.mark.parametrize(
    ("tokens", "scores", "status"),
    [
        ((b"b",), [1], GenerationStatus.NO_VALID_TOKENS),
        ((b"a",), [float("-inf")], GenerationStatus.NO_VALID_TOKENS),
        ((b"a",), [float("inf")], GenerationStatus.INVALID_LOGITS),
        ((b"a",), [float("nan")], GenerationStatus.INVALID_LOGITS),
        ((b"a",), [1, 2], GenerationStatus.INVALID_LOGITS),
    ],
)
def test_failures_are_explicit(
    tokens: tuple[bytes, ...], scores: list[float], status: GenerationStatus
) -> None:
    engine = GrammarEngine.from_ebnf('s = "a";')
    tokenizer = SyntheticTokenizer(Vocabulary(tokens, frozenset()))
    backend = MockBackend(tokenizer, lambda *_: scores)
    result = engine.generate(backend=backend, prompt="")
    assert result.status == status
    assert not result.text
    assert result.validation is None


def test_resource_failure_does_not_return_success() -> None:
    limits = GrammarLimits(max_input_bytes=1)
    engine = GrammarEngine.from_ebnf('s = "ab";', limits=limits)
    tokenizer = SyntheticTokenizer(Vocabulary((b"ab",), frozenset()))
    result = engine.generate(backend=MockBackend(tokenizer, lambda *_: [1]), prompt="")
    assert result.status == GenerationStatus.RESOURCE_LIMIT_REACHED


def test_cancellation_and_stream_close_release_model_session() -> None:
    engine = GrammarEngine.from_ebnf('s = "ab";')
    tokenizer = SyntheticTokenizer(Vocabulary((b"a", b"b", None), frozenset({2})))
    recorded: list[_TrackedSession] = []

    class Backend:
        def start(self, prompt_ids: Sequence[int]) -> "_TrackedSession":
            session = _TrackedSession()
            recorded.append(session)
            return session

    backend = Backend()
    backend.tokenizer = tokenizer
    cancelled = False
    stream = engine.stream(backend=backend, prompt="", cancel=lambda: cancelled)
    first = next(stream)
    assert isinstance(first, TokenEvent) and first.text_delta == "a"
    cancelled = True
    result = next(stream)
    assert isinstance(result, GenerationResult)
    assert result.status == GenerationStatus.CANCELLED and result.text == "a"
    assert recorded[0].closed
    other = engine.stream(backend=backend, prompt="")
    next(other)
    other.close()
    assert recorded[1].closed


class _TrackedSession:
    closed = False

    def next_logits(self) -> Sequence[float]:
        return [0, 0, 0]

    def append(self, token_id: int) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def test_interleaved_streams_keep_independent_history() -> None:
    engine = GrammarEngine.from_ebnf('s = "ax" | "by";')
    tokenizer = SyntheticTokenizer(
        Vocabulary((b"a", b"b", b"x", b"y", None), frozenset({4}))
    )
    backend = MockBackend(tokenizer, lambda *_: [0, 0, 0, 0, 0])
    first = engine.stream(
        backend=backend, prompt="", options=GenerationOptions(temperature=1, seed=1)
    )
    second = engine.stream(
        backend=backend, prompt="", options=GenerationOptions(temperature=1, seed=2)
    )
    next(first)
    next(second)
    a = list(first)[-1]
    b = list(second)[-1]
    assert isinstance(a, GenerationResult) and a.text == "ax"
    assert isinstance(b, GenerationResult) and b.text == "by"


def test_sampler_masks_before_top_k_and_top_p_and_is_seeded() -> None:
    scores = [float("nan"), 100.0, 100.0, 99.0, float("-inf")]
    mask = [False, True, True, True, True]
    top_one = GenerationOptions(temperature=1.0, top_k=1)
    nucleus = GenerationOptions(temperature=1.0, top_p=0.05)
    assert sample_token(scores, mask, top_one, Random(42)) == 1
    assert sample_token(scores, mask, nucleus, Random(42)) == 1
    options = GenerationOptions(temperature=1.0, top_k=2, top_p=1)
    rng = Random(77)
    selected = [sample_token(scores, mask, options, rng) for _ in range(20)]
    assert set(selected) == {1, 2}
    rng = Random(77)
    assert selected == [sample_token(scores, mask, options, rng) for _ in range(20)]
    extreme = GenerationOptions(temperature=1e-300)
    assert sample_token([1e308, -1e308], [True, True], extreme, Random(0)) == 0


@pytest.mark.parametrize(
    "values",
    [
        {"max_new_tokens": -1},
        {"temperature": float("nan")},
        {"temperature": -1},
        {"top_k": 0},
        {"top_p": 0},
        {"top_p": 1.1},
    ],
)
def test_invalid_generation_options(values: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        GenerationOptions(**values)
