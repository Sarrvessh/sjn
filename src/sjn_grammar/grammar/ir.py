"""Immutable, indexed representation of a compiled grammar."""

from bisect import bisect_right
from dataclasses import dataclass

MAX_SCALAR = 0x10FFFF
SCALAR_RANGES = ((0, 0xD7FF), (0xE000, MAX_SCALAR))
Interval = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Terminal:
    """One scalar drawn from sorted, nonoverlapping inclusive intervals."""

    intervals: tuple[Interval, ...]

    def intersects(self, lower: int, upper: int) -> bool:
        index = bisect_right(self.intervals, (upper, MAX_SCALAR))
        return index > 0 and self.intervals[index - 1][1] >= lower


# Integer symbols are nonterminal IDs in Grammar.names.
Symbol = int | Terminal


@dataclass(frozen=True, slots=True)
class Production:
    lhs: int
    rhs: tuple[Symbol, ...]


@dataclass(frozen=True, slots=True)
class Grammar:
    """Validated compiler output. The last production is the augmented start."""

    names: tuple[str, ...]
    productions: tuple[Production, ...]
    by_lhs: tuple[tuple[int, ...], ...]
    nullable: frozenset[int]
    start: int
