import pytest

from sjn_grammar import (
    GrammarEngine,
    GrammarLimits,
    IncrementalParser,
    ResourceLimitError,
)


@pytest.mark.parametrize(
    ("source", "accepted", "rejected"),
    [
        ('s = s s | "a";', "aaaaaa", "ab"),
        ('s = s "a" | "";', "aaa", "b"),
        ('s = "(" s ")" | "";', "(())", "())"),
        ('s = left right "x"; left = right; right = "" | left;', "x", "xx"),
        ('s = branch "x" | branch "y"; branch = branch | "";', "y", "yy"),
        ('s = "b" middle "z"; middle = middle "m" | "";', "bmmz", "bm"),
    ],
)
def test_general_cfgs(source: str, accepted: str, rejected: str) -> None:
    engine = GrammarEngine.from_ebnf(source)
    assert engine.validate(accepted).grammar_valid
    assert not engine.validate(rejected).grammar_valid


def test_atomic_speculation_and_clone_isolation() -> None:
    engine = GrammarEngine.from_ebnf('s = "a" | "abc" | "abd";')
    parser: IncrementalParser = engine.new_parser()
    assert parser.can_accept(b"abc")
    assert not parser.is_complete()
    assert parser.advance(b"a")
    assert parser.is_complete()
    assert not parser.advance(b"bcx")
    assert parser.is_complete()
    assert parser.can_accept(b"bc")
    clone = parser.clone()
    assert clone.advance(b"bd")
    assert clone.is_complete()
    assert not clone.can_accept(b"bc")
    assert parser.advance(b"bc")
    assert parser.is_complete()
    clone.reset()
    assert not clone.is_complete()
    assert clone.can_accept(b"abd")
    assert parser.is_complete()


def test_advance_between_nullable_and_accepting_states() -> None:
    parser = GrammarEngine.from_ebnf('s = "" | "ab";').new_parser()
    assert parser.is_complete()
    assert parser.advance(b"a")
    assert not parser.is_complete()
    assert parser.advance(b"b")
    assert parser.is_complete()
    assert not parser.advance(b"c")
    assert parser.is_complete()
    parser.reset()
    assert parser.is_complete()


def test_pending_utf8_transaction_and_reset() -> None:
    engine = GrammarEngine.from_ebnf('s = "(" s ")" | [α-ω]+ | "";')
    parser = engine.new_parser()
    assert parser.advance(b"(\xce")
    assert not parser.is_complete()
    assert not parser.advance(b"\x80)")
    assert not parser.advance(b"\xb1)x")
    assert parser.can_accept(b"\xb1)")
    fork = parser.clone()
    assert parser.advance(b"\xb1)")
    assert parser.is_complete()
    assert fork.advance(b"\xb2)")
    assert fork.is_complete()
    assert parser.advance(b"")
    assert not parser.advance(b"\xce")
    parser.reset()
    assert parser.is_complete()
    assert parser.advance("α".encode())


@pytest.mark.parametrize("text", ["é", "€", "🚀", "\u0800", "\uD7FF", "\U0010FFFF"])
def test_every_utf8_byte_boundary(text: str) -> None:
    parser = GrammarEngine.from_ebnf(f's = "{text}";').new_parser()
    for index, byte in enumerate(text.encode()):
        assert not parser.is_complete()
        assert parser.advance(bytes((byte,))), index
    assert parser.is_complete()


@pytest.mark.parametrize(
    "raw",
    [
        b"\x80",
        b"\xc0",
        b"\xc0\xaf",
        b"\xc2a",
        b"\xe0\x9f",
        b"\xed\xa0",
        b"\xed\xa0\x80",
        b"\xf0\x8f",
        b"\xf4\x90",
        b"\xf4\x90\x80\x80",
        b"\xf5",
    ],
)
def test_rejects_malformed_utf8(raw: bytes) -> None:
    parser = GrammarEngine.from_ebnf(r's = [\u0000-\U0010FFFF];').new_parser()
    assert not parser.advance(raw)
    assert parser.advance(b"x")
    assert parser.is_complete()


def test_partial_must_intersect_expected_terminal() -> None:
    parser = GrammarEngine.from_ebnf('s = "" | "🚀" | "α";').new_parser()
    assert parser.is_complete()
    assert not parser.advance(b"\xc2")
    assert not parser.advance(b"\xf0\x9f\x99")
    assert parser.is_complete()
    assert parser.advance(b"\xf0\x9f\x9a")
    assert not parser.is_complete()
    assert not parser.advance(b"\x81")
    assert parser.advance(b"\x80")
    assert parser.is_complete()


def test_facade_distinguishes_invalid_and_incomplete() -> None:
    engine = GrammarEngine.from_ebnf('s = "é!";')
    assert engine.validate("é!").grammar_valid
    assert engine.validate(b"\xc3").issues[0].code == "incomplete"
    assert engine.validate("é").issues[0].code == "incomplete"
    assert engine.validate(b"\xc2").issues[0].code == "invalid_prefix"
    assert engine.validate(b"\xff").issues[0].code == "invalid_prefix"


def test_input_limit_counts_pending_bytes_and_is_transactional() -> None:
    parser = GrammarEngine.from_ebnf(
        's = "é" "!"?;', limits=GrammarLimits(max_input_bytes=2)
    ).new_parser()
    assert parser.advance(b"\xc3")
    with pytest.raises(ResourceLimitError, match="input bytes"):
        parser.advance(b"\xa9!")
    assert not parser.is_complete()
    assert parser.advance(b"\xa9")
    assert parser.is_complete()


@pytest.mark.parametrize(
    ("limits", "resource"),
    [
        (GrammarLimits(max_chart_items=36), "chart items"),
        (GrammarLimits(max_parser_work=60), "parser work"),
    ],
)
def test_ambiguous_grammar_exhaustion_rolls_back(
    limits: GrammarLimits, resource: str
) -> None:
    parser = GrammarEngine.from_ebnf('s = s s | "a";', limits=limits).new_parser()
    assert parser.advance(b"a")
    with pytest.raises(ResourceLimitError, match=resource):
        parser.can_accept(b"a" * 20)
    with pytest.raises(ResourceLimitError, match=resource):
        parser.advance(b"a" * 20)
    assert parser.is_complete()
    assert parser.advance(b"a")
    parser.reset()
    assert not parser.is_complete()
    assert parser.advance(b"a")
