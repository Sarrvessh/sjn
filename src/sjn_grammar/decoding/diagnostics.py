"""Content-bearing token traces for explicitly requested local debugging."""

from collections.abc import Sequence
from heapq import nlargest
from math import isfinite

from sjn_grammar.constraints.bitset import PackedMask
from sjn_grammar.contracts import (
    CandidateToken,
    ParserSnapshot,
    TokenDiagnostic,
    Vocabulary,
)


def inspect_candidates(
    logits: Sequence[float],
    mask: tuple[bool, ...] | PackedMask,
    vocabulary: Vocabulary,
    state: ParserSnapshot,
    allowed_count: int,
) -> TokenDiagnostic:
    def allowed(token_id: int) -> bool:
        return mask.allows(token_id) if isinstance(mask, PackedMask) else mask[token_id]

    def details(token_id: int) -> CandidateToken:
        fragment = vocabulary.token_bytes[token_id]
        accepted = allowed(token_id)
        if token_id in vocabulary.eos_ids:
            preview = "<EOS>"
            reason = (
                "The parser accepts the current output."
                if state.accepting
                else ("EOS requires an accepting parser state.")
            )
        elif fragment is None:
            preview, reason = "<reserved>", "This ID is reserved or unavailable."
        else:
            preview = fragment[:24].decode("utf-8", errors="backslashreplace")
            if len(fragment) > 24:
                preview += "…"
            if not fragment:
                reason = "An empty fragment would make no progress."
            elif accepted:
                reason = "Appended bytes leave a viable grammar prefix."
            else:
                reason = "Appended bytes cannot continue the grammar prefix."
        return CandidateToken(token_id, preview, logits[token_id], accepted, reason)

    raw = nlargest(
        6,
        (i for i, score in enumerate(logits) if isfinite(score)),
        key=logits.__getitem__,
    )
    ids = (
        mask.allowed_ids()
        if isinstance(mask, PackedMask)
        else (i for i, bit in enumerate(mask) if bit)
    )
    viable = nlargest(
        6, (i for i in ids if isfinite(logits[i])), key=logits.__getitem__
    )
    return TokenDiagnostic(
        state,
        len(logits) - allowed_count,
        tuple(map(details, raw)),
        tuple(map(details, viable)),
    )
