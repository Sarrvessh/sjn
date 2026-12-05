"""Immutable little-bit-first vocabulary masks."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import chain
from typing import Self

_BITS = tuple(tuple(bool(byte & (1 << bit)) for bit in range(8)) for byte in range(256))


@dataclass(frozen=True, slots=True)
class PackedMask:
    size: int
    data: bytes

    def __post_init__(self) -> None:
        if type(self.size) is not int or self.size < 0:
            raise ValueError("mask size must be a nonnegative integer")
        if not isinstance(self.data, bytes) or len(self.data) != (self.size + 7) // 8:
            raise ValueError("invalid packed mask length")
        remainder = self.size % 8
        if remainder and self.data[-1] >> remainder:
            raise ValueError("padding bits must be zero")

    @classmethod
    def from_ids(cls, size: int, allowed: Iterable[int]) -> Self:
        data = bytearray((size + 7) // 8)
        for token_id in allowed:
            if type(token_id) is not int or not 0 <= token_id < size:
                raise ValueError("allowed ID is outside the mask")
            data[token_id // 8] |= 1 << (token_id % 8)
        return cls(size, bytes(data))

    def to_bools(self) -> tuple[bool, ...]:
        return tuple(chain.from_iterable(_BITS[byte] for byte in self.data))[
            : self.size
        ]

    def count(self) -> int:
        return sum(byte.bit_count() for byte in self.data)

    def allows(self, token_id: int) -> bool:
        return 0 <= token_id < self.size and bool(
            self.data[token_id // 8] & (1 << (token_id % 8))
        )

    def allowed_ids(self) -> Iterator[int]:
        for index, byte in enumerate(self.data):
            while byte:
                bit = byte & -byte
                yield index * 8 + bit.bit_length() - 1
                byte ^= bit
