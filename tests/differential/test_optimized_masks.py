from concurrent.futures import ThreadPoolExecutor

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sjn_grammar import (
    GenerationOptions,
    GrammarEngine,
    GrammarLimits,
    MaskCacheConfig,
    PackedMask,
    ResourceLimitError,
    SyntheticTokenizer,
    Vocabulary,
)
from sjn_grammar.backends import MockBackend

_NO_CACHE = MaskCacheConfig(0, 0, 0, 0)
_TRANSITIONS = MaskCacheConfig(mask_entries=0)
_TIMELESS_TEXTS = ("", "a", "ax", "dé", "dé🚀", "dé🚀]")
_WORDS = tuple(text.encode() for text in _TIMELESS_TEXTS)
_PREFIXES = sorted({word[:i] for word in _WORDS for i in range(len(word) + 1)})
_FRAGMENTS = sorted(
    {
        word[i:j]
        for word in _WORDS
        for i in range(len(word))
        for j in range(i + 1, len(word) + 1)
    }
)


@settings(max_examples=180, derandomize=True)
@given(
    st.sampled_from(_PREFIXES),
    st.lists(
        st.none() | st.binary(max_size=8) | st.sampled_from(_FRAGMENTS),
        max_size=24,
    ),
)
def test_all_optimizer_stages_match_reference(
    prefix: bytes, fragments: list[bytes | None]
) -> None:
    engine = GrammarEngine.from_ebnf('s = "" | "a" "x"? | "dé" ("🚀" "]"?)?;')
    eos = len(fragments)
    tokenizer = SyntheticTokenizer(Vocabulary((*fragments, None), frozenset({eos})))
    parser = engine.new_parser()
    assert parser.advance(prefix)
    reference = engine.token_mask(parser, tokenizer)
    for config in (_NO_CACHE, _TRANSITIONS, MaskCacheConfig()):
        optimizer = engine.mask_optimizer(tokenizer, cache=config)
        assert optimizer.packed_mask(parser).to_bools() == reference
        assert optimizer.dense_mask(parser.clone()) == reference
        assert engine.token_mask(parser, tokenizer, optimizer=optimizer) == reference
        allowed = {i for i, bit in enumerate(reference) if bit}
        assert engine.allowed_tokens(parser, tokenizer, optimizer=optimizer) == allowed
    assert engine.token_mask(parser, tokenizer) == reference


@pytest.mark.parametrize("include_legal_long_token", [False, True])
def test_budget_fallback_preserves_utf8_error_precedence(
    include_legal_long_token: bool,
) -> None:
    engine = GrammarEngine.from_ebnf(
        's = s s | "a";', limits=GrammarLimits(max_parser_work=60)
    )
    long = b"a" * 32
    fragments = [b"a", long + b"\xff", long + b"\xfe"]
    if include_legal_long_token:
        fragments.append(long)
    tokenizer = SyntheticTokenizer(Vocabulary(tuple(fragments), frozenset()))
    parser = engine.new_parser()
    optimizer = engine.mask_optimizer(tokenizer)
    if include_legal_long_token:
        with pytest.raises(ResourceLimitError, match="parser work"):
            engine.token_mask(parser, tokenizer)
        with pytest.raises(ResourceLimitError, match="parser work"):
            optimizer.packed_mask(parser)
    else:
        assert optimizer.packed_mask(parser).to_bools() == (True, False, False)
        assert optimizer.packed_mask(parser).to_bools() == engine.token_mask(
            parser, tokenizer
        )
    assert not parser.is_complete()


def test_overlong_invalid_token_still_reports_input_budget() -> None:
    engine = GrammarEngine.from_ebnf(
        's = "a";', limits=GrammarLimits(max_input_bytes=1)
    )
    tokenizer = SyntheticTokenizer(Vocabulary((b"a", b"\xff\xff"), frozenset()))
    with pytest.raises(ResourceLimitError, match="input bytes"):
        engine.mask_optimizer(tokenizer).packed_mask(engine.new_parser())


@pytest.mark.parametrize("work_limit", [14, 20, 26, 34, 50, 80])
def test_utf8_and_chart_limits_match_in_tight_budgets(work_limit: int) -> None:
    limits = GrammarLimits(max_parser_work=work_limit, max_chart_items=30)
    engine = GrammarEngine.from_ebnf('s = "é" | "é" "🚀";', limits=limits)
    tokenizer = SyntheticTokenizer(
        Vocabulary(
            (b"\xc3", b"\xc3\xa9", b"\xc3\xa9\xf0", "é🚀".encode(), b"\xc3\xff", None),
            frozenset({5}),
        )
    )
    parser = engine.new_parser()
    optimizer = engine.mask_optimizer(tokenizer, cache=_TRANSITIONS)
    try:
        expected = engine.token_mask(parser, tokenizer)
    except ResourceLimitError as error:
        with pytest.raises(ResourceLimitError, match=error.resource):
            optimizer.packed_mask(parser)
    else:
        assert optimizer.packed_mask(parser).to_bools() == expected
        assert optimizer.packed_mask(parser).to_bools() == expected


def test_cache_keys_distinguish_utf8_branches_budgets_and_reset() -> None:
    engine = GrammarEngine.from_ebnf('s = "é!" | "è?";')
    tokenizer = SyntheticTokenizer(
        Vocabulary((b"\xc3", b"\xa9", b"\xa8", b"!", b"?", None), frozenset({5}))
    )
    optimizer = engine.mask_optimizer(tokenizer)
    parser = engine.new_parser()
    initial = optimizer.packed_mask(parser)
    assert parser.advance(b"\xc3")
    left = parser.clone()
    assert left.advance(b"\xa9")
    assert parser.advance(b"\xa8")
    assert list(optimizer.packed_mask(left).allowed_ids()) == [3]
    assert list(optimizer.packed_mask(parser).allowed_ids()) == [4]
    misses = optimizer.cache_stats().masks.misses
    whole = engine.new_parser()
    assert whole.advance("é".encode())
    assert optimizer.packed_mask(whole) == optimizer.packed_mask(left)
    assert optimizer.cache_stats().masks.misses == misses + 1
    parser.reset()
    assert optimizer.packed_mask(parser) is initial


def test_cache_eviction_and_accounted_byte_limits() -> None:
    engine = GrammarEngine.from_ebnf("s = [a-c]+;")
    tokenizer = SyntheticTokenizer(Vocabulary((b"a", b"b", b"c"), frozenset()))
    cache = MaskCacheConfig(
        transition_entries=2, transition_bytes=1100, mask_entries=2, mask_bytes=2500
    )
    optimizer = engine.mask_optimizer(tokenizer, cache=cache)
    for prefix in (b"a", b"b", b"a", b"c", b"b"):
        parser = engine.new_parser()
        assert parser.advance(prefix)
        assert optimizer.packed_mask(parser).to_bools() == (True, True, True)
    stats = optimizer.cache_stats()
    assert (stats.masks.hits, stats.masks.misses, stats.masks.evictions) == (1, 4, 2)
    assert stats.transitions.evictions > 0
    assert stats.transitions.entries <= 2 and stats.transitions.accounted_bytes <= 1100
    assert stats.masks.entries <= 2 and stats.masks.accounted_bytes <= 2500
    tiny = MaskCacheConfig(1, 1, 1, 1)
    too_small = engine.mask_optimizer(tokenizer, cache=tiny)
    too_small.packed_mask(engine.new_parser())
    assert too_small.cache_stats().transitions.entries == 0
    assert too_small.cache_stats().masks.entries == 0


def test_shared_optimizer_keeps_concurrent_parsers_independent() -> None:
    engine = GrammarEngine.from_ebnf('s = "ax" | "by";')
    tokenizer = SyntheticTokenizer(
        Vocabulary((b"a", b"b", b"x", b"y", None), frozenset({4}))
    )
    optimizer = engine.mask_optimizer(tokenizer)

    def evaluate(prefix: bytes) -> tuple[bool, ...]:
        parser = engine.new_parser()
        assert parser.advance(prefix)
        result = optimizer.packed_mask(parser).to_bools()
        assert result == engine.token_mask(parser, tokenizer)
        return result

    with ThreadPoolExecutor(max_workers=4) as workers:
        outputs = list(workers.map(evaluate, (b"a", b"b") * 10))
    assert (
        outputs
        == [(False, False, True, False, False), (False, False, False, True, False)] * 10
    )


def test_optimized_generation_preserves_seeded_sampling() -> None:
    engine = GrammarEngine.from_ebnf('s = "ax" | "by";')
    tokenizer = SyntheticTokenizer(
        Vocabulary((b"a", b"b", b"x", b"y", None), frozenset({4}))
    )
    backend = MockBackend(tokenizer, lambda *_: [0.0] * 5)
    options = GenerationOptions(temperature=1.0, seed=2)
    baseline = engine.generate(backend=backend, prompt="", options=options)
    optimizer = engine.mask_optimizer(tokenizer)
    result = engine.generate(
        backend=backend, prompt="", options=options, optimizer=optimizer
    )
    assert result.status == baseline.status == "completed"
    assert result.text == baseline.text == "by"
    assert result.token_ids == baseline.token_ids


def test_optimizer_rejects_mismatched_vocabulary_and_grammar() -> None:
    engine = GrammarEngine.from_ebnf('s = "a";')
    tokenizer = SyntheticTokenizer(Vocabulary((b"a",), frozenset()))
    optimizer = engine.mask_optimizer(tokenizer)
    wrong_vocab = SyntheticTokenizer(Vocabulary((b"a",), frozenset()))
    with pytest.raises(ValueError, match="vocabulary"):
        engine.token_mask(engine.new_parser(), wrong_vocab, optimizer=optimizer)
    other = GrammarEngine.from_ebnf('s = "a";')
    with pytest.raises(ValueError, match="grammar"):
        optimizer.packed_mask(other.new_parser())


def test_packed_mask_boundaries_and_padding() -> None:
    packed = PackedMask.from_ids(10, (0, 7, 8, 9, 9))
    assert packed.data == b"\x81\x03"
    assert packed.count() == 4
    assert list(packed.allowed_ids()) == [0, 7, 8, 9]
    assert PackedMask.from_ids(0, ()).to_bools() == ()
    with pytest.raises(ValueError, match="padding"):
        PackedMask(10, b"\x00\x80")
    with pytest.raises(ValueError, match="outside"):
        PackedMask.from_ids(10, (10,))
