from dataclasses import FrozenInstanceError

import pytest

from sjn_grammar import (
    GrammarEngine,
    GrammarLimits,
    GrammarSyntaxError,
    GrammarValidationError,
    ResourceLimitError,
    compile_ebnf,
)


def test_ebnf_combinations_and_default_start() -> None:
    engine = GrammarEngine.from_ebnf(
        'root = ("xy" | "z")* suffix?; suffix = [0-2]+;'
    )
    for text in ("", "xy", "zzxyz", "012", "zxy22"):
        assert engine.validate(text).grammar_valid
    for text in ("x", "0z", "y", "3", "xy "):
        assert not engine.validate(text).grammar_valid


def test_explicit_start_can_reach_first_rule() -> None:
    engine = GrammarEngine.compile(
        'part = "x"; whole = "[" part "]";', source_kind="ebnf", start="whole"
    )
    assert engine.validate("[x]").grammar_valid
    assert not engine.validate("x").grammar_valid


def test_empty_alternatives_and_grouped_nullable_repetition() -> None:
    engine = GrammarEngine.from_ebnf('s = ("a" | )+;')
    assert engine.validate("").grammar_valid
    assert engine.validate("aaaa").grammar_valid
    assert not engine.validate("b").grammar_valid


def test_literal_escapes_and_class_ranges() -> None:
    source = r's = "\"" "\\" "\n\r\t\u0000\U0001F680" [a-cb-d\-\]\^] [^x-z];'
    engine = GrammarEngine.from_ebnf(source)
    for char in "abcd-]^":
        assert engine.validate('"\\\n\r\t\0🚀' + char + "🦉").grammar_valid
    assert not engine.validate('"\\\n\r\t\0🚀az').grammar_valid
    assert not engine.validate('"\\\n\r\t\0🚀e🦉').grammar_valid


def test_ranges_exclude_surrogates_and_can_touch_scalar_extremes() -> None:
    engine = GrammarEngine.from_ebnf(r's = [\uD7FF-\uE000\u0000\U0010FFFF];')
    for code in (0, 0xD7FF, 0xE000, 0x10FFFF):
        assert engine.validate(chr(code)).grammar_valid
    assert engine.validate("\ud800").issues[0].code == "invalid_unicode"


@pytest.mark.parametrize(
    "source",
    [
        "",
        "s =",
        "s = (a;",
        's = "abc',
        "s = [a",
        "s = [];",
        "s = [^];",
        "s = [z-a];",
        "s = [a-];",
        r"s = [^\u0000-\U0010FFFF];",
        r's = "\uD800";',
        r's = "\U00110000";',
        r's = "\u123";',
        r's = "\q";',
        's = "a"**;',
        's = "a"{2};',
        's = "a") ;',
        'é = "a";',
        's = "\ud800";',
    ],
)
def test_syntax_diagnostics(source: str) -> None:
    with pytest.raises(GrammarSyntaxError) as exc:
        compile_ebnf(source)
    assert 0 <= exc.value.offset <= len(source)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ('s = absent | "a";', "undefined nonterminal"),
        ('s = "a"; s = "b";', "duplicate definition"),
        ('s = "a"; unused = "b";', "unreachable rule"),
        ("s = a; a = s;", "cannot derive a finite string"),
        ('s = "a" | dead; dead = dead;', "nonproductive rule"),
    ],
)
def test_static_errors(source: str, message: str) -> None:
    with pytest.raises(GrammarValidationError, match=message):
        compile_ebnf(source)


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_diagnostic_points_to_forward_reference_and_missing_start(newline: str) -> None:
    with pytest.raises(GrammarValidationError) as exc:
        compile_ebnf(f's = "a"{newline}    missing;')
    assert (exc.value.line, exc.value.column) == (2, 5)
    with pytest.raises(GrammarValidationError, match="undefined start rule"):
        compile_ebnf('s = "a";', start="missing")


def test_grammar_is_immutable() -> None:
    grammar = compile_ebnf('s = "a";')
    with pytest.raises(FrozenInstanceError):
        setattr(grammar, "start", 1)
    assert isinstance(grammar.productions[0].rhs, tuple)
    assert isinstance(grammar.nullable, frozenset)


@pytest.mark.parametrize(
    ("limits", "source", "resource"),
    [
        (GrammarLimits(max_source_bytes=9), 's = "🚀";', "source bytes"),
        (GrammarLimits(max_group_depth=2), 's = ((("x")));', "group depth"),
        (GrammarLimits(max_grammar_units=5), 's = "abc";', "grammar units"),
    ],
)
def test_compiler_limits(limits: GrammarLimits, source: str, resource: str) -> None:
    with pytest.raises(ResourceLimitError) as exc:
        compile_ebnf(source, limits=limits)
    assert exc.value.resource == resource


def test_group_stack_is_independent_of_python_recursion_limit() -> None:
    depth = 1200
    source = "s = " + "(" * depth + '"x"' + ")" * depth + ";"
    limits = GrammarLimits(max_group_depth=depth)
    engine = GrammarEngine.from_ebnf(source, limits=limits)
    assert engine.validate("x").grammar_valid


def test_limits_must_be_positive() -> None:
    with pytest.raises(ValueError, match="max_chart_items"):
        GrammarLimits(max_chart_items=0)
