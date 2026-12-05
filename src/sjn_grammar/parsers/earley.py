"""Incremental Earley recognition with atomic UTF-8 transitions."""

from codecs import utf_8_decode
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator, Mapping
from copy import copy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Self

from sjn_grammar.config import GrammarLimits
from sjn_grammar.contracts import ParserSnapshot
from sjn_grammar.exceptions import ResourceLimitError
from sjn_grammar.grammar.ir import Grammar, Terminal
from sjn_grammar.parsers.utf8 import possible_scalars

ParserStateKey = tuple[bytes, GrammarLimits, int, int]


@dataclass(frozen=True, slots=True)
class _Item:
    rule: int
    dot: int
    origin: int

    def stepped(self) -> "_Item":
        return _Item(self.rule, self.dot + 1, self.origin)


@dataclass(frozen=True, slots=True)
class _Column:
    waiting: Mapping[int, tuple[_Item, ...]]
    scanning: tuple[tuple[Terminal, _Item], ...]
    accepting: bool


@dataclass(slots=True)
class _Budget:
    limits: GrammarLimits
    items: int = 0
    work: int = 0

    def charge(self) -> None:
        self.work += 1
        if self.work > self.limits.max_parser_work:
            raise ResourceLimitError("parser work", self.limits.max_parser_work)

    def add_item(self) -> None:
        self.items += 1
        if self.items > self.limits.max_chart_items:
            raise ResourceLimitError("chart items", self.limits.max_chart_items)


@dataclass(slots=True)
class _Transition:
    columns: list[_Column]
    pending: bytes
    byte_count: int
    budget: _Budget


class EarleyParser:
    """Recognize prefixes of a compiled grammar over strict UTF-8 bytes."""

    def __init__(
        self, grammar: Grammar, *, limits: GrammarLimits | None = None
    ) -> None:
        self._grammar = grammar
        self._limits = limits if limits is not None else GrammarLimits()
        self._augmented = len(grammar.productions) - 1
        self._columns: list[_Column] = []
        self._pending = b""
        self._byte_count = 0
        budget = _Budget(self._limits)
        self._initial = self._close((_Item(self._augmented, 0, 0),), [], budget)
        self._initial_counts = (budget.items, budget.work)
        self.reset()

    def advance(self, data: bytes) -> bool:
        if not self._advance(data, check_tail=True):
            return False
        self._history += data
        return True

    def _advance(self, data: bytes, *, check_tail: bool) -> bool:
        if not data:
            return True
        trial = self._try(data, check_tail=check_tail)
        if trial is None:
            return False
        self._columns.extend(trial.columns)
        self._pending = trial.pending
        self._byte_count = trial.byte_count
        self._counts = (trial.budget.items, trial.budget.work)
        return True

    @property
    def grammar(self) -> Grammar:
        """The compiled grammar shared by this parser and its clones."""
        return self._grammar

    def can_accept(self, data: bytes) -> bool:
        return not data or self._try(data) is not None

    def is_complete(self) -> bool:
        return not self._pending and self._columns[-1].accepting

    def snapshot(self) -> ParserSnapshot:
        """Expose counts from the live recognition state for inspection."""
        return ParserSnapshot(
            self._byte_count, len(self._pending), len(self._columns),
            self._counts[0], len(self._columns[-1].scanning), self.is_complete(),
        )

    def clone(self) -> Self:
        fork = copy(self)
        fork._columns = self._columns.copy()
        return fork

    def reset(self) -> None:
        self._columns = [self._initial]
        self._pending = b""
        self._byte_count = 0
        self._counts = self._initial_counts
        self._history = b""

    def _state_key(self) -> ParserStateKey:
        return (self._history, self._limits, *self._counts)

    def _trie_input_fits(self, max_length: int) -> bool:
        return self._byte_count + max_length <= self._limits.max_input_bytes

    def _trie_fork(self, fragment: bytes) -> Self | None:
        # Trie states represent part of a single append. A UTF-8 tail is
        # checked only at a token boundary, with no charge to descendants.
        fork = self.clone()
        return fork if fork._advance(fragment, check_tail=False) else None

    def _trie_boundary(self) -> bool:
        budget = _Budget(self._limits, *self._counts)
        return not self._pending or self._allows_partial(
            self._columns[-1], self._pending, budget
        )

    def _try(self, data: bytes, *, check_tail: bool = True) -> _Transition | None:
        total = self._byte_count + len(data)
        if total > self._limits.max_input_bytes:
            raise ResourceLimitError("input bytes", self._limits.max_input_bytes)
        combined = self._pending + data
        try:
            decoded, used = utf_8_decode(combined, "strict", False)
        except UnicodeDecodeError:
            return None

        budget = _Budget(self._limits, *self._counts)
        trial: list[_Column] = []
        column = self._columns[-1]
        for character in decoded:
            seeds = self._scan(column, ord(character), budget)
            column = self._close(seeds, trial, budget)
            if not column.accepting and not column.scanning:
                return None
            trial.append(column)

        pending = combined[used:]
        if check_tail and pending and not self._allows_partial(column, pending, budget):
            return None
        return _Transition(trial, pending, total, budget)

    @staticmethod
    def _scan(column: _Column, point: int, budget: _Budget) -> Iterator[_Item]:
        for terminal, item in column.scanning:
            budget.charge()
            if terminal.intersects(point, point):
                yield item.stepped()

    @staticmethod
    def _allows_partial(column: _Column, pending: bytes, budget: _Budget) -> bool:
        for lower, upper in possible_scalars(pending):
            for terminal, _ in column.scanning:
                budget.charge()
                if terminal.intersects(lower, upper):
                    return True
        return False

    def _close(
        self, seeds: Iterable[_Item], trial: list[_Column], budget: _Budget
    ) -> _Column:
        history_length = len(self._columns)
        position = history_length + len(trial)
        agenda: deque[_Item] = deque()
        seen: set[_Item] = set()

        def enqueue(item: _Item) -> None:
            budget.charge()
            if item not in seen:
                budget.add_item()
                seen.add(item)
                agenda.append(item)

        for seed in seeds:
            enqueue(seed)

        waiting: dict[int, list[_Item]] = defaultdict(list)
        scanning: list[tuple[Terminal, _Item]] = []
        predicted: set[int] = set()
        accepting = False
        while agenda:
            item = agenda.popleft()
            rule = self._grammar.productions[item.rule]
            if item.dot < len(rule.rhs):
                symbol = rule.rhs[item.dot]
                if isinstance(symbol, Terminal):
                    scanning.append((symbol, item))
                    continue

                waiting[symbol].append(item)
                if symbol not in predicted:
                    predicted.add(symbol)
                    for rule_id in self._grammar.by_lhs[symbol]:
                        enqueue(_Item(rule_id, 0, position))
                if symbol in self._grammar.nullable:
                    enqueue(item.stepped())
            elif item.rule == self._augmented:
                accepting = True
            elif item.origin < position:
                # Waiters in this column already take the nullable shortcut.
                if item.origin < history_length:
                    origin = self._columns[item.origin]
                else:
                    origin = trial[item.origin - history_length]
                for parent in origin.waiting.get(rule.lhs, ()):
                    enqueue(parent.stepped())

        frozen_waiters = MappingProxyType(
            {key: tuple(items) for key, items in waiting.items()}
        )
        return _Column(frozen_waiters, tuple(scanning), accepting)
