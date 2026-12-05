import pytest

from sjn_grammar import (
    GrammarEngine,
    GrammarLimits,
    ResourceLimitError,
    SyntheticTokenizer,
    Vocabulary,
)
from sjn_grammar.constraints import exhaustive_mask


def test_masks_sparse_ids_reserved_tokens_and_pending_utf8() -> None:
    engine = GrammarEngine.from_ebnf(r's = " [\"" "é" "\",\"" "🚀" "\"]";')
    tokenizer = SyntheticTokenizer(
        Vocabulary.from_mapping(
            {
                0: b' ["\xc3',
                2: b' ["\xc3\xa9","\xf0\x9f\x9a\x80"]',
                3: b"\xa9",
                4: b'","\xf0\x9f',
                5: b'\x9a\x80"]',
                6: b' ["\xc2',
                7: b"",
                8: b"\xc0\xaf",
                9: b'","\xf0\x9f',
                11: None,
            },
            eos_ids={10, 12},
            size=15,
        )
    )
    parser = engine.new_parser()
    assert engine.allowed_tokens(parser, tokenizer) == {0, 2}
    assert parser.advance(b' ["\xc3')
    assert engine.allowed_tokens(parser, tokenizer) == {3}
    assert not parser.is_complete()
    assert parser.advance(b"\xa9")
    assert engine.allowed_tokens(parser, tokenizer) == {4, 9}
    assert parser.advance(b'","\xf0\x9f')
    assert engine.allowed_tokens(parser, tokenizer) == {5}
    assert parser.advance(b'\x9a\x80"]')
    assert engine.allowed_tokens(parser, tokenizer) == {10, 12}
    mask = engine.token_mask(parser, tokenizer)
    assert len(mask) == 15
    assert tuple(i for i, allowed in enumerate(mask) if allowed) == (10, 12)


def test_eos_and_an_ordinary_token_can_both_be_legal() -> None:
    engine = GrammarEngine.from_ebnf('s = "" | "a";')
    parser = engine.new_parser()
    vocabulary = Vocabulary((b"a", None, b""), frozenset({1}))
    assert exhaustive_mask(parser, vocabulary) == (True, True, False)
    assert exhaustive_mask(parser, vocabulary) == (True, True, False)
    assert parser.advance(b"a")
    assert exhaustive_mask(parser, vocabulary) == (False, True, False)


def test_grammar_can_have_no_viable_tokens_in_vocabulary() -> None:
    engine = GrammarEngine.from_ebnf('s = "ab";')
    tokenizer = SyntheticTokenizer(Vocabulary((b"b", None), frozenset({1})), (1,))
    assert tokenizer.encode_prompt("ignored by the synthetic tokenizer") == (1,)
    assert engine.token_mask(engine.new_parser(), tokenizer) == (False, False)
    assert engine.allowed_tokens(engine.new_parser(), tokenizer) == frozenset()


def test_mask_rejects_parser_from_another_compilation() -> None:
    engine = GrammarEngine.from_ebnf('s = "a";')
    other = GrammarEngine.from_ebnf('s = "a";')
    tokenizer = SyntheticTokenizer(Vocabulary((b"a",), frozenset()))
    with pytest.raises(ValueError, match="different compiled grammar"):
        engine.token_mask(other.new_parser(), tokenizer)


def test_exhaustion_propagates_without_mutating_live_parser() -> None:
    limits = GrammarLimits(max_input_bytes=2)
    engine = GrammarEngine.from_ebnf('s = "a"+;', limits=limits)
    parser = engine.new_parser()
    assert parser.advance(b"a")
    vocabulary = Vocabulary((b"a", b"aa", None), frozenset({2}))
    with pytest.raises(ResourceLimitError, match="input bytes"):
        exhaustive_mask(parser, vocabulary)
    assert parser.is_complete()
    assert parser.advance(b"a")


@pytest.mark.parametrize("token_id", [-1, True])
def test_negative_and_boolean_ids_rejected(token_id: int) -> None:
    with pytest.raises(ValueError, match="nonnegative integers"):
        Vocabulary.from_mapping({token_id: b"a"})


def test_vocab_rejects_invalid_eos_mappings_and_width() -> None:
    with pytest.raises(ValueError, match="at least 4"):
        Vocabulary.from_mapping({3: b"a"}, size=3)
    with pytest.raises(ValueError, match="reserved"):
        Vocabulary.from_mapping({3: b"a"}, eos_ids=(3,))
    with pytest.raises(ValueError, match="outside"):
        Vocabulary((b"a",), frozenset({1}))
