"""Immutable token IDs and the byte fragments they append."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """Map model output IDs to bytes, with explicit unavailable and EOS IDs.

    None marks a gap, reserved token, or padded output slot. An empty byte
    fragment is a known token that the scanner disables to guarantee progress.
    """

    token_bytes: tuple[bytes | None, ...]
    eos_ids: frozenset[int]

    def __post_init__(self) -> None:
        fragments = tuple(self.token_bytes)
        eos = frozenset(self.eos_ids)
        for token_id in eos:
            if type(token_id) is not int or not 0 <= token_id < len(fragments):
                raise ValueError(f"EOS ID {token_id!r} is outside the vocabulary")
            if fragments[token_id] is not None:
                raise ValueError(f"EOS ID {token_id} must have a reserved byte entry")
        for fragment in fragments:
            if fragment is not None and not isinstance(fragment, bytes):
                raise TypeError("token fragments must be bytes or None")
        object.__setattr__(self, "token_bytes", fragments)
        object.__setattr__(self, "eos_ids", eos)

    @classmethod
    def from_mapping(
        cls,
        fragments: Mapping[int, bytes | None],
        *,
        eos_ids: Iterable[int] = (),
        size: int | None = None,
    ) -> Self:
        """Create a dense vocabulary, preserving sparse token IDs and padding."""
        eos = frozenset(eos_ids)
        ids = (*fragments, *eos)
        if any(type(token_id) is not int or token_id < 0 for token_id in ids):
            raise ValueError("token IDs must be nonnegative integers")
        minimum_size = max(ids, default=-1) + 1
        if size is None:
            size = minimum_size
        if type(size) is not int or size < minimum_size:
            raise ValueError(f"vocabulary size must be at least {minimum_size}")
        entries: list[bytes | None] = [None] * size
        for token_id, fragment in fragments.items():
            entries[token_id] = fragment
        return cls(tuple(entries), eos)
