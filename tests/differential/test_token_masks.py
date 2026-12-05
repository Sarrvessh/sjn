from hypothesis import given, settings
from hypothesis import strategies as st

from sjn_grammar import GrammarEngine, SyntheticTokenizer, Vocabulary
from sjn_grammar.constraints import exhaustive_mask

_TEXTS = ("", "a", "ab", "dé", "dé🚀")
_WORDS = tuple(word.encode() for word in _TEXTS)
_PREFIXES = sorted({word[:size] for word in _WORDS for size in range(len(word) + 1)})
_FRAGMENTS = sorted(
    {word[start:end] for word in _WORDS for start in range(len(word)) for end in range(
        start + 1, len(word) + 1
    )}
)


@settings(max_examples=180, derandomize=True)
@given(
    st.sampled_from(_PREFIXES),
    st.lists(
        st.none() | st.binary(max_size=5) | st.sampled_from(_FRAGMENTS),
        max_size=22,
    ),
)
def test_mask_matches_direct_recognition_and_language_oracle(
    prefix: bytes, fragments: list[bytes | None]
) -> None:
    engine = GrammarEngine.from_ebnf('s = "" | "a" "b"? | "dé" "🚀"?;')
    parser = engine.new_parser()
    assert parser.advance(prefix)
    eos_id = len(fragments)
    vocabulary = Vocabulary((*fragments, None), frozenset({eos_id}))
    tokenizer = SyntheticTokenizer(vocabulary)
    mask = exhaustive_mask(parser, vocabulary)
    assert len(mask) == len(fragments) + 1
    for fragment, allowed in zip(fragments, mask[:-1], strict=True):
        expected = bool(fragment) and any(
            word.startswith(prefix + fragment) for word in _WORDS
        )
        assert allowed == expected
        if fragment:
            assert allowed == parser.can_accept(fragment)
    assert mask[eos_id] == parser.is_complete() == (prefix in _WORDS)
    assert engine.allowed_tokens(parser, tokenizer) == {
        index for index, allowed in enumerate(mask) if allowed
    }
