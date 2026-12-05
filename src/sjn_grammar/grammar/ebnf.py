"""Compile the SJN EBNF dialect with source-oriented errors."""

import re
from string import hexdigits

from sjn_grammar.config import GrammarLimits
from sjn_grammar.exceptions import (
    GrammarSyntaxError,
    GrammarValidationError,
    ResourceLimitError,
)
from sjn_grammar.grammar.ir import (
    MAX_SCALAR,
    SCALAR_RANGES,
    Grammar,
    Interval,
    Production,
    Symbol,
    Terminal,
)
from sjn_grammar.grammar.validation import derivable, reachable

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_ESCAPES = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}


def compile_ebnf(
    source: str, *, start: str | None = None, limits: GrammarLimits | None = None
) -> Grammar:
    """Compile EBNF into a validated, immutable context-free grammar."""
    limits = limits if limits is not None else GrammarLimits()
    # Every scalar takes at least one byte. Bound the encoding allocation first.
    if len(source) > limits.max_source_bytes:
        raise ResourceLimitError("source bytes", limits.max_source_bytes)
    try:
        size = len(source.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise GrammarSyntaxError(
            "source contains a surrogate", source, error.start
        ) from error
    if size > limits.max_source_bytes:
        raise ResourceLimitError("source bytes", limits.max_source_bytes)
    return _Compiler(source, limits).compile(start)


class _Compiler:
    def __init__(self, source: str, limits: GrammarLimits) -> None:
        self.source = source
        self.limits = limits
        self.pos = 0
        self.names: list[str] = []
        self.offsets: list[int] = []
        self.ids: dict[str, int] = {}
        self.defined: dict[str, int] = {}
        self.rules: list[Production] = []
        self.units = 0

    def compile(self, start: str | None) -> Grammar:
        while self._peek():
            offset = self.pos
            name = self._identifier()
            if name in self.defined:
                self._invalid(f"duplicate definition of {name!r}", offset)
            lhs = self._named(name, offset)
            self.defined[name] = offset
            self.offsets[lhs] = offset
            self._consume("=")
            self._expression(lhs)

        if not self.defined:
            raise self._syntax("expected at least one rule")
        start = next(iter(self.defined)) if start is None else start
        if start not in self.defined:
            self._invalid(f"undefined start rule {start!r}", 0)
        for name, rule_id in self.ids.items():
            if name not in self.defined:
                self._invalid(f"undefined nonterminal {name!r}", self.offsets[rule_id])

        start_id = self.ids[start]
        augmented = self._new_rule("$start", self.defined[start])
        self._add(augmented, (start_id,))
        by_lhs: list[list[int]] = [[] for _ in self.names]
        for index, rule in enumerate(self.rules):
            by_lhs[rule.lhs].append(index)

        productive = derivable(self.rules, len(self.names), nullable_only=False)
        if start_id not in productive:
            self._invalid(
                f"start rule {start!r} cannot derive a finite string",
                self.defined[start],
            )
        visited = reachable(self.rules, by_lhs, augmented)
        for name, offset in self.defined.items():
            if self.ids[name] not in productive:
                self._invalid(f"nonproductive rule {name!r}", offset)
            if self.ids[name] not in visited:
                self._invalid(f"unreachable rule {name!r}", offset)

        return Grammar(
            names=tuple(self.names),
            productions=tuple(self.rules),
            by_lhs=tuple(tuple(indexes) for indexes in by_lhs),
            nullable=derivable(self.rules, len(self.names), nullable_only=True),
            start=start_id,
        )

    def _expression(self, rule_id: int) -> None:
        # Frames hold the owner and the unfinished alternative for open groups.
        frames: list[tuple[int, list[Symbol]]] = [(rule_id, [])]
        while True:
            char = self._peek()
            lhs, sequence = frames[-1]
            if char == "|":
                self._add(lhs, tuple(sequence))
                sequence.clear()
                self.pos += 1
            elif char == "(":
                if len(frames) > self.limits.max_group_depth:
                    raise ResourceLimitError("group depth", self.limits.max_group_depth)
                frames.append((self._helper("group"), []))
                self.pos += 1
            elif char == ")" and len(frames) > 1:
                self._add(lhs, tuple(sequence))
                frames.pop()
                self.pos += 1
                frames[-1][1].extend(self._postfix((lhs,)))
            elif char == ";" and len(frames) == 1:
                self._add(lhs, tuple(sequence))
                self.pos += 1
                return
            elif not char or char in ");":
                closing = ")" if len(frames) > 1 else ";"
                raise self._syntax(f"expected {closing!r}")
            else:
                sequence.extend(self._postfix(self._atom(char)))

    def _atom(self, char: str) -> tuple[Symbol, ...]:
        if char == '"':
            self.pos += 1
            symbols: list[Symbol] = []
            while self._current() != '"':
                if not self._current():
                    raise self._syntax("unterminated literal")
                scalar = self._scalar(in_class=False)
                symbols.append(Terminal(((scalar, scalar),)))
            self.pos += 1
            return tuple(symbols)
        if char == "[":
            return (self._character_class(),)
        if _IDENTIFIER.match(self.source, self.pos) is not None:
            offset = self.pos
            return (self._named(self._identifier(), offset),)
        raise self._syntax("expected an atom or supported EBNF delimiter")

    def _postfix(self, atom: tuple[Symbol, ...]) -> tuple[Symbol, ...]:
        operator = self._peek()
        if operator not in ("?", "*", "+"):
            return atom
        helper = self._helper("repeat")
        self.pos += 1
        self._add(helper, ())
        self._add(helper, atom if operator == "?" else (*atom, helper))
        if operator == "+":
            return (*atom, helper)
        return (helper,)

    def _character_class(self) -> Terminal:
        offset = self.pos
        self.pos += 1
        negated = self._current() == "^"
        if negated:
            self.pos += 1
        ranges: list[Interval] = []
        while self._current() != "]":
            if not self._current():
                raise self._syntax("unterminated character class")
            lower = upper = self._scalar(in_class=True)
            if self._current() == "-":
                self.pos += 1
                upper = self._scalar(in_class=True)
                if lower > upper:
                    raise self._syntax("reversed character range")
            ranges.append((lower, upper))
        self.pos += 1
        if not ranges:
            raise self._syntax("empty character class", offset)
        intervals = _class_intervals(ranges, negated=negated)
        if not intervals:
            raise self._syntax("character class matches no scalars", offset)
        return Terminal(intervals)

    def _scalar(self, *, in_class: bool) -> int:
        offset = self.pos
        char = self._current()
        if not char or (in_class and char in "-]^"):
            raise self._syntax("expected a character or escape")
        self.pos += 1
        if char != "\\":
            return ord(char)

        escaped = self._current()
        self.pos += 1
        if escaped in _ESCAPES:
            return ord(_ESCAPES[escaped])
        if in_class and escaped in ("-", "]", "^"):
            return ord(escaped)
        if escaped in ("u", "U"):
            width = 4 if escaped == "u" else 8
            digits = self.source[self.pos:self.pos + width]
            if len(digits) != width or any(digit not in hexdigits for digit in digits):
                raise self._syntax("invalid fixed-width Unicode escape", offset)
            self.pos += width
            value = int(digits, 16)
            if value <= MAX_SCALAR and not 0xD800 <= value <= 0xDFFF:
                return value
            raise self._syntax("Unicode escape must denote a scalar", offset)
        raise self._syntax("unknown or incomplete escape", offset)

    def _add(self, lhs: int, rhs: tuple[Symbol, ...]) -> None:
        self.units += 1 + len(rhs) + sum(
            len(symbol.intervals) for symbol in rhs if isinstance(symbol, Terminal)
        )
        if self.units > self.limits.max_grammar_units:
            raise ResourceLimitError("grammar units", self.limits.max_grammar_units)
        self.rules.append(Production(lhs, rhs))

    def _named(self, name: str, offset: int) -> int:
        if name not in self.ids:
            self.ids[name] = self._new_rule(name, offset)
        return self.ids[name]

    def _new_rule(self, name: str, offset: int) -> int:
        rule_id = len(self.names)
        self.names.append(name)
        self.offsets.append(offset)
        return rule_id

    def _helper(self, kind: str) -> int:
        return self._new_rule(f"${kind}{len(self.names)}", self.pos)

    def _current(self) -> str:
        return self.source[self.pos:self.pos + 1]

    def _peek(self) -> str:
        while self._current() in (" ", "\t", "\r", "\n"):
            self.pos += 1
        return self._current()

    def _consume(self, expected: str) -> None:
        if self._peek() != expected:
            raise self._syntax(f"expected {expected!r}")
        self.pos += 1

    def _identifier(self) -> str:
        match = _IDENTIFIER.match(self.source, self.pos)
        if match is None:
            raise self._syntax("expected an identifier")
        self.pos = match.end()
        return match.group()

    def _syntax(self, message: str, offset: int | None = None) -> GrammarSyntaxError:
        return GrammarSyntaxError(
            message, self.source, self.pos if offset is None else offset
        )

    def _invalid(self, message: str, offset: int) -> None:
        raise GrammarValidationError(message, self.source, offset)


def _class_intervals(ranges: list[Interval], *, negated: bool) -> tuple[Interval, ...]:
    ordered = sorted(ranges)
    result: list[Interval] = []
    for minimum, maximum in SCALAR_RANGES:
        cursor = minimum
        merged: list[Interval] = []
        for lower, upper in ordered:
            lower, upper = max(lower, minimum), min(upper, maximum)
            if lower > upper:
                continue
            if merged and lower <= merged[-1][1] + 1:
                previous_lower, previous_upper = merged[-1]
                merged[-1] = previous_lower, max(previous_upper, upper)
            else:
                merged.append((lower, upper))
        if negated:
            for lower, upper in merged:
                if cursor < lower:
                    result.append((cursor, lower - 1))
                cursor = upper + 1
            if cursor <= maximum:
                result.append((cursor, maximum))
        else:
            result.extend(merged)
    return tuple(result)
