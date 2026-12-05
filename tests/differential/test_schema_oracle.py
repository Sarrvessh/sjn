import json

from hypothesis import given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator

from sjn_grammar import GrammarEngine

_SCHEMA = {
    "type": "object",
    "properties": {
        "version": {"type": "integer", "enum": [1, 2]},
        "names": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 3},
            "maxItems": 3,
        },
        "active": {"type": "boolean"},
    },
    "required": ["version", "names"],
    "additionalProperties": False,
}
_ENGINE = GrammarEngine.from_json_schema(_SCHEMA)
_ORACLE = Draft202012Validator(_SCHEMA)


@settings(max_examples=150, derandomize=True)
@given(
    st.fixed_dictionaries(
        {},
        optional={
            "version": st.one_of(st.integers(0, 3), st.booleans()),
            "names": st.lists(st.text(alphabet="Abé🚀", max_size=4), max_size=4),
            "active": st.one_of(st.booleans(), st.none()),
            "unknown": st.booleans(),
        },
    )
)
def test_matches_independent_draft_validator_in_canonical_order(
    value: dict[str, object],
) -> None:
    order = ("version", "names", "active", "unknown")
    canonical = {key: value[key] for key in order if key in value}
    text = json.dumps(canonical, ensure_ascii=False, separators=(",", ":"))
    assert _ENGINE.validate(text).grammar_valid == _ORACLE.is_valid(value)
