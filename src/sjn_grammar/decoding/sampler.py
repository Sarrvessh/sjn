"""Select a token from grammar-masked model scores."""

from collections.abc import Sequence
from math import exp, fsum, isfinite
from random import Random

from sjn_grammar.constraints.bitset import PackedMask
from sjn_grammar.contracts import GenerationOptions
from sjn_grammar.exceptions import InvalidLogitsError, NoValidTokensError


def sample_token(
    logits: Sequence[float],
    mask: Sequence[bool] | PackedMask,
    options: GenerationOptions,
    rng: Random,
) -> int:
    """Apply grammar filtering, then greedy or temperature, top-k and top-p."""
    if isinstance(mask, PackedMask):
        width = mask.size
        ids = mask.allowed_ids()
    else:
        width = len(mask)
        ids = (token_id for token_id, allowed in enumerate(mask) if allowed)
    if len(logits) != width:
        raise InvalidLogitsError("logit count must equal the vocabulary width")

    candidates: list[tuple[int, float]] = []
    for token_id in ids:
        score = logits[token_id]
        if isfinite(score):
            candidates.append((token_id, score))
        elif score != float("-inf"):
            raise InvalidLogitsError("an allowed score is NaN or positive infinity")
    if not candidates:
        raise NoValidTokensError("no allowed token has a finite score")

    best_id, maximum = max(candidates, key=lambda candidate: candidate[1])
    if options.temperature == 0:
        return best_id

    if options.top_k is not None or options.top_p is not None:
        candidates.sort(key=lambda candidate: candidate[1], reverse=True)
    if options.top_k is not None:
        candidates = candidates[:options.top_k]

    weights = [
        exp((score - maximum) / options.temperature) for _, score in candidates
    ]
    if options.top_p is not None and options.top_p < 1:
        cutoff = options.top_p * fsum(weights)
        total = 0.0
        for size, weight in enumerate(weights, start=1):
            total += weight
            if total >= cutoff:
                candidates = candidates[:size]
                weights = weights[:size]
                break
    index = rng.choices(range(len(candidates)), weights=weights, k=1)[0]
    return candidates[index][0]
