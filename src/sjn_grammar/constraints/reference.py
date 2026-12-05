"""Exhaustive, clone-and-advance reference token scanner."""

from sjn_grammar.contracts import IncrementalParser
from sjn_grammar.tokenization.vocabulary import Vocabulary


def exhaustive_mask(
    parser: IncrementalParser, vocabulary: Vocabulary
) -> tuple[bool, ...]:
    """Return one allowance per model output ID without mutating the parser."""
    complete = parser.is_complete()
    allowed = [False] * len(vocabulary.token_bytes)
    for token_id, fragment in enumerate(vocabulary.token_bytes):
        if token_id in vocabulary.eos_ids:
            allowed[token_id] = complete
        elif fragment:
            allowed[token_id] = parser.clone().advance(fragment)
    return tuple(allowed)
