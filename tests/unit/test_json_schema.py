import json
from decimal import Decimal

import pytest

from sjn_grammar import (
    GenerationStatus,
    GrammarEngine,
    GrammarLimits,
    ResourceLimitError,
    SchemaCompilationError,
    SyntheticTokenizer,
    Vocabulary,
)
from sjn_grammar.backends import MockBackend


def test_nested_closed_objects_and_canonical_order() -> None:
    schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "enabled": {"type": "boolean"},
            "records": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "score": {"type": "number"},
                        "tag": {"type": "null"},
                    },
                    "required": ["score"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["records"],
        "additionalProperties": False,
    }
    engine = GrammarEngine.compile(schema, source_kind="json_schema")
    for text in (
        '{"records":[]}',
        ' \r\n{ "name" : "é", "records" : [ { "score" : -12.3e+2 } ] }  ',
        '{"enabled":false,"records":[{"score":0,"tag":null},{"score":10}]}',
    ):
        assert engine.validate(text).schema_valid is True
    for text in (
        "{}",
        '{"records":[],"name":"a"}',
        '{"records":[],"records":[]}',
        '{"records":[],"other":false}',
        '{"records":[{}]}',
        '{"records":[{"score":3,"tag":"null"}]}',
        '{"records":[{"score":true}]}',
        '{"records":[{"score":01}]}',
        '{"records":[{"score":1},]}',
    ):
        assert not engine.validate(text).grammar_valid, text
    assert engine.capabilities is not None
    assert {item.code for item in engine.capabilities.restrictions} == {
        "canonical_property_order"
    }


def test_many_optional_properties_use_a_linear_chain() -> None:
    schema = {
        "type": "object",
        "properties": {f"p{i}": {"const": i} for i in range(25)},
        "required": ["p20"],
        "additionalProperties": False,
    }
    engine = GrammarEngine.from_json_schema(schema)
    assert len(engine.grammar.productions) < 200
    assert engine.validate('{"p20":20}').grammar_valid
    assert engine.validate('{"p0":0,"p20":20,"p24":24}').grammar_valid
    assert not engine.validate('{"p24":24,"p20":20}').grammar_valid


@pytest.mark.parametrize(
    ("schema", "accepted", "rejected"),
    [
        ({"type": "integer"}, ["0", "-0", "-23"], ["1e0", "1.0", "+1", "00"]),
        (
            {"type": "number"},
            ["0.0", "-1E-3", "2e+10"],
            ["Infinity", "NaN", ".1", "1."],
        ),
        ({"type": "boolean"}, ["true", "false"], ["True", "0", '"true"']),
        ({"type": "null"}, ["null"], ["NULL", "false", '"null"']),
        ({"type": "string", "maxLength": 0}, ['""'], ['"a"', r'"\n"']),
        (
            {"type": "string", "minLength": 1, "maxLength": 2},
            ['"🚀"', r'"\uD83D\uDE80"', r'"\u0000\n"', r'"\/\t"', '"é́"'],
            ['""', r'"\uD83D"', r'"\uDE80"', r'"\uD83D\u0000"', '"a\tb"', '"abc"'],
        ),
        (
            {
                "type": "array",
                "items": {"type": "integer"},
                "minItems": 1,
                "maxItems": 2,
            },
            ["[0]", " [ 0, -1 ] "],
            ["[]", "[0,1,2]", "[0 1]", "[0,]"],
        ),
        (
            {"type": "array", "items": {"type": "null"}, "maxItems": 0},
            ["[ ]"],
            ["[null]"],
        ),
    ],
)
def test_lexical_profiles_and_bounds(
    schema: dict[str, object], accepted: list[str], rejected: list[str]
) -> None:
    engine = GrammarEngine.from_json_schema(schema)
    for text in accepted:
        assert engine.validate(text).grammar_valid, text
    for text in rejected:
        assert not engine.validate(text).grammar_valid, text


def test_enum_type_intersection_and_nested_constant() -> None:
    engine = GrammarEngine.from_json_schema(
        {"type": "integer", "enum": [True, 1, 2.0, None, "3"]}
    )
    for text in ("1", "2.0"):
        assert engine.validate(text).grammar_valid
    for text in ("true", "null", '"3"', "2"):
        assert not engine.validate(text).grammar_valid
    const = {'odd"key\n': ["\f\b\\", "🚀"]}
    canonical = json.dumps(const, ensure_ascii=False, separators=(",", ":"))
    assert (
        GrammarEngine.from_json_schema({"const": const})
        .validate(canonical)
        .grammar_valid
    )


def test_productive_local_references_and_any_of() -> None:
    engine = GrammarEngine.from_json_schema(
        {
            "$ref": "#/$defs/node~1~0%20name",
            "$defs": {
                "node/~ name": {
                    "anyOf": [
                        {"type": "null"},
                        {
                            "type": "object",
                            "properties": {
                                "value": {"type": "integer"},
                                "next": {"$ref": "#"},
                            },
                            "required": ["value", "next"],
                            "additionalProperties": False,
                        },
                    ]
                }
            },
        }
    )
    assert engine.validate('{"value":1,"next":{"value":2,"next":null}}').grammar_valid
    assert engine.validate("null").grammar_valid
    assert not engine.validate('{"value":1,"next":false}').grammar_valid
    assert not engine.validate('{"value":1}').grammar_valid


@pytest.mark.parametrize(
    ("schema", "pointer"),
    [
        ({"type": "object"}, "/additionalProperties"),
        (
            {"type": "object", "additionalProperties": {"type": "integer"}},
            "/additionalProperties",
        ),
        ({"type": "array"}, "/items"),
        ({"type": "number", "minimum": 1}, "/minimum"),
        ({"type": "string", "pattern": "^x"}, "/pattern"),
        ({"type": "string", "maxLength": -1}, "/maxLength"),
        ({"type": "string", "minLength": 3, "maxLength": 2}, "/maxLength"),
        ({"type": ["number", "null"]}, "/type"),
        ({"oneOf": [{"type": "string"}]}, "/oneOf"),
        ({"allOf": [{"type": "string"}]}, "/allOf"),
        ({"enum": []}, "/enum"),
        ({"enum": ["a"], "type": "number"}, ""),
        ({"enum": [1], "multipleOf": 2}, "/multipleOf"),
        ({"const": 1, "enum": [1]}, "/const"),
        ({"$ref": "#/$defs/missing"}, "/$ref"),
        ({"$ref": "#/$defs/%ZZ"}, "/$ref"),
        ({"$ref": "https://example.com/elsewhere"}, "/$ref"),
        ({"$ref": "#", "type": "null"}, "/type"),
        ({"$ref": "#"}, ""),
        ({"$schema": "https://example.com/schema", "type": "null"}, "/$schema"),
        ({"const": float("inf")}, "/const"),
        ({"const": {1: "illegal JSON key"}}, "/const"),
    ],
)
def test_unsupported_or_malformed_constraints_raise_at_pointer(
    schema: dict[str, object], pointer: str
) -> None:
    with pytest.raises(SchemaCompilationError) as error:
        GrammarEngine.from_json_schema(schema)
    assert error.value.pointer == pointer


def test_nested_error_pointer_escapes_keys() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"a/b~c": {"type": "array", "items": {"not": {"type": "null"}}}},
    }
    with pytest.raises(SchemaCompilationError) as error:
        GrammarEngine.from_json_schema(schema)
    assert error.value.pointer == "/properties/a~1b~0c/items/not"


def test_schema_input_and_bound_limits() -> None:
    schema = {"type": "array", "items": {"type": "integer"}, "maxItems": 100}
    with pytest.raises(ResourceLimitError, match="grammar units"):
        GrammarEngine.from_json_schema(
            schema, limits=GrammarLimits(max_grammar_units=16)
        )
    with pytest.raises(ResourceLimitError, match="schema bytes"):
        GrammarEngine.from_json_schema(
            schema, limits=GrammarLimits(max_source_bytes=20)
        )
    cyclic: dict[str, object] = {"type": "array"}
    cyclic["items"] = cyclic
    with pytest.raises(ResourceLimitError, match="schema depth"):
        GrammarEngine.from_json_schema(cyclic, limits=GrammarLimits(max_schema_depth=8))


def test_generation_masks_invalid_json_and_returns_exact_decimal() -> None:
    engine = GrammarEngine.from_json_schema(
        {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
    )
    tokenizer = SyntheticTokenizer(
        Vocabulary((b"[0.1,", b"1e400]", b'"wrong"', None), frozenset({3}))
    )
    result = engine.generate(
        backend=MockBackend(tokenizer, lambda *_: [0, 0, 100, 100]), prompt="extract"
    )
    assert result.status == GenerationStatus.COMPLETED
    assert result.parsed == [Decimal("0.1"), Decimal("1e400")]
    assert result.validation is not None and result.validation.schema_valid is True
