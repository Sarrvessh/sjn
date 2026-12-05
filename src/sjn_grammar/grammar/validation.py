"""Graph algorithms for static grammar validation."""

from collections import deque
from collections.abc import Sequence

from sjn_grammar.grammar.ir import Production


def derivable(
    rules: Sequence[Production], count: int, *, nullable_only: bool
) -> frozenset[int]:
    """Find rules that derive terminals, or the empty string, respectively."""
    dependents: list[list[int]] = [[] for _ in range(count)]
    outstanding = [0] * len(rules)
    reached: set[int] = set()
    agenda: deque[int] = deque()
    for index, rule in enumerate(rules):
        if nullable_only and any(not isinstance(symbol, int) for symbol in rule.rhs):
            continue
        for symbol in rule.rhs:
            if isinstance(symbol, int):
                dependents[symbol].append(index)
                outstanding[index] += 1
        if outstanding[index] == 0 and rule.lhs not in reached:
            reached.add(rule.lhs)
            agenda.append(rule.lhs)

    while agenda:
        for index in dependents[agenda.popleft()]:
            outstanding[index] -= 1
            lhs = rules[index].lhs
            if outstanding[index] == 0 and lhs not in reached:
                reached.add(lhs)
                agenda.append(lhs)
    return frozenset(reached)


def reachable(
    rules: Sequence[Production], by_lhs: Sequence[Sequence[int]], start: int
) -> set[int]:
    reached = {start}
    pending = [start]
    while pending:
        for index in by_lhs[pending.pop()]:
            for symbol in rules[index].rhs:
                if isinstance(symbol, int) and symbol not in reached:
                    reached.add(symbol)
                    pending.append(symbol)
    return reached
