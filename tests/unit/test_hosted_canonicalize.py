import json

from sjn_grammar import GrammarEngine
from sjn_grammar.server.openrouter import canonicalize


def test_nested_objects_are_order_independent_but_invalid_values_still_fail():
    schema = {
        "type": "object",
        "properties": {
            "incident": {
                "type": "object",
                "properties": {
                    "severity": {"enum": ["high", "low"]},
                    "count": {"type": "integer"},
                },
                "required": ["severity", "count"],
                "additionalProperties": False,
            },
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "task": {"type": "string"},
                        "priority": {"enum": ["high", "low"]},
                    },
                    "required": ["task", "priority"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["incident", "actions"],
        "additionalProperties": False,
    }
    engine = GrammarEngine.from_json_schema(schema)
    data = {
        "actions": [{"priority": "high", "task": "review"}],
        "incident": {"count": 2, "severity": "high"},
    }
    assert engine.validate(canonicalize(json.dumps(data), schema)).grammar_valid
    data["incident"]["severity"] = "invalid"
    assert not engine.validate(canonicalize(json.dumps(data), schema)).grammar_valid
