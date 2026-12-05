import json

from hypothesis import given, settings
from hypothesis import strategies as st

from sjn_grammar import GrammarEngine, GrammarError

_WORDS = st.text(alphabet='abéα🚀"\\\n', max_size=5)


@settings(max_examples=120, derandomize=True)
@given(st.sets(_WORDS, min_size=1, max_size=8), st.binary(max_size=5), st.data())
def test_finite_ebnf_against_byte_prefix_oracle(
    words: set[str], noise: bytes, data: st.DataObject
) -> None:
    alternatives = " | ".join(
        json.dumps(word, ensure_ascii=False) for word in sorted(words)
    )
    engine = GrammarEngine.from_ebnf(f"s = {alternatives};")
    encoded = sorted(word.encode("utf-8") for word in words)
    word = data.draw(st.sampled_from(encoded))
    boundary = data.draw(st.integers(0, len(word)))

    parser = engine.new_parser()
    assert parser.advance(word[:boundary])
    candidate = word[:boundary] + noise
    expected = any(item.startswith(candidate) for item in encoded)
    assert parser.can_accept(noise) == expected
    assert parser.is_complete() == (word[:boundary] in encoded)
    assert parser.advance(word[boundary:])
    assert parser.is_complete()


@settings(max_examples=150, derandomize=True)
@given(st.text(alphabet='s=a;[]|()"?+*\\- ☃\n', max_size=65), st.binary(max_size=24))
def test_fuzz_compiler_and_input(source: str, query: bytes) -> None:
    # Always include valid seed structure so fuzz inputs also reach recognition.
    for grammar_source in (source, 's = ("a" | "☃")*;'):
        try:
            engine = GrammarEngine.from_ebnf(grammar_source)
        except GrammarError:
            continue
        parser = engine.new_parser()
        accepted = parser.can_accept(query)
        assert accepted == parser.advance(query)
        if not accepted:
            assert parser.is_complete() == engine.new_parser().is_complete()
