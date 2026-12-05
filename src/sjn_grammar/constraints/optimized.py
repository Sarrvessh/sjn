"""Vocabulary-trie masks with independently bounded memoization stages."""

from collections.abc import Iterable
from dataclasses import dataclass, fields
from enum import IntEnum
from sys import getsizeof

from sjn_grammar.constraints.bitset import PackedMask
from sjn_grammar.constraints.cache import BoundedLRU, CacheStats
from sjn_grammar.constraints.reference import exhaustive_mask
from sjn_grammar.exceptions import ResourceLimitError
from sjn_grammar.grammar import Grammar
from sjn_grammar.parsers import EarleyParser
from sjn_grammar.parsers.earley import ParserStateKey
from sjn_grammar.telemetry import Observer, measure
from sjn_grammar.tokenization.trie import TokenTrie
from sjn_grammar.tokenization.vocabulary import Vocabulary


@dataclass(frozen=True, slots=True)
class MaskCacheConfig:
    transition_entries: int = 4096
    transition_bytes: int = 1024 * 1024
    mask_entries: int = 64
    mask_bytes: int = 4 * 1024 * 1024

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{field.name} must be a nonnegative integer")


@dataclass(frozen=True, slots=True)
class MaskCacheStats:
    transitions: CacheStats
    masks: CacheStats


class _Decision(IntEnum):
    REJECTED = -1
    PREFIX = 0
    ALLOWED = 1


class MaskOptimizer:
    """Reuse a compiled grammar and vocabulary across independent parser states."""

    def __init__(
        self,
        grammar: Grammar,
        vocabulary: Vocabulary,
        *,
        cache: MaskCacheConfig | None = None,
    ) -> None:
        self._grammar = grammar
        self._vocabulary = vocabulary
        self._trie = TokenTrie.build(vocabulary)
        self._width = len(vocabulary.token_bytes)
        config = cache or MaskCacheConfig()
        self._transitions: BoundedLRU[tuple[ParserStateKey, int], _Decision] = (
            BoundedLRU(config.transition_entries, config.transition_bytes)
        )
        self._masks: BoundedLRU[ParserStateKey, PackedMask] = BoundedLRU(
            config.mask_entries, config.mask_bytes
        )

    def require_binding(self, grammar: Grammar, vocabulary: Vocabulary) -> None:
        if grammar is not self._grammar or vocabulary is not self._vocabulary:
            raise ValueError(
                "mask optimizer belongs to a different grammar or vocabulary"
            )

    def cache_stats(self) -> MaskCacheStats:
        return MaskCacheStats(self._transitions.stats(), self._masks.stats())

    def packed_mask(
        self, parser: EarleyParser, *, observer: Observer | None = None
    ) -> PackedMask:
        self._check_parser(parser)
        if not self._masks.enabled:
            return PackedMask.from_ids(self._width, self._ids(parser))
        state = parser._state_key()
        if observer is None:
            cached = self._masks.get(state)
        else:
            with measure(observer, "cache") as cache_lookup:
                cached = self._masks.get(state)
                cache_lookup.outcome = "miss" if cached is None else "hit"
        if cached is not None:
            return cached
        mask = PackedMask.from_ids(self._width, self._ids(parser))
        weight = _state_bytes(state) + getsizeof(mask) + getsizeof(mask.data)
        self._masks.put(state, mask, weight)
        return mask

    def dense_mask(self, parser: EarleyParser) -> tuple[bool, ...]:
        self._check_parser(parser)
        if self._masks.enabled:
            return self.packed_mask(parser).to_bools()
        dense = [False] * self._width
        for token_id in self._ids(parser):
            dense[token_id] = True
        return tuple(dense)

    def _check_parser(self, parser: EarleyParser) -> None:
        if parser.grammar is not self._grammar:
            raise ValueError("parser belongs to a different compiled grammar")

    def _ids(self, parser: EarleyParser) -> Iterable[int]:
        if parser._trie_input_fits(self._trie.max_length):
            try:
                return self._collect_ids(parser)
            except ResourceLimitError:
                # The exhaustive path defines error precedence, including UTF-8
                # validation of a whole token before its grammar is scanned.
                pass
        return (
            token_id
            for token_id, allowed in enumerate(
                exhaustive_mask(parser, self._vocabulary)
            )
            if allowed
        )

    def _collect_ids(self, parser: EarleyParser) -> list[int]:
        allowed = list(self._vocabulary.eos_ids) if parser.is_complete() else []
        state = parser._state_key() if self._transitions.enabled else None
        state_weight = _state_bytes(state) if state is not None else 0
        nodes = self._trie.nodes
        pending = [(parser, label, child) for label, child in nodes[0].edges]
        while pending:
            parent, label, index = pending.pop()
            node = nodes[index]
            key = None if state is None else (state, index)
            decision = self._transitions.get(key) if key is not None else None
            if decision == _Decision.REJECTED:
                continue
            if decision is None or node.edges:
                fork = parent._trie_fork(label)
                if decision is None:
                    if fork is None:
                        decision = _Decision.REJECTED
                    elif node.token_ids and fork._trie_boundary():
                        decision = _Decision.ALLOWED
                    else:
                        decision = _Decision.PREFIX
                    if key is not None:
                        weight = state_weight + getsizeof(key) + getsizeof(index)
                        self._transitions.put(key, decision, weight)
                if fork is not None:
                    pending.extend((fork, edge, child) for edge, child in node.edges)
            if decision == _Decision.ALLOWED:
                allowed.extend(node.token_ids)
        return allowed


def _state_bytes(state: ParserStateKey) -> int:
    # Shared state components are charged again per entry for a conservative
    # payload budget. The independent entry cap bounds mapping overhead.
    return getsizeof(state) + sum(getsizeof(part) for part in state)
