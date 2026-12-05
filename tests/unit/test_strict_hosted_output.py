import pytest

from sjn_grammar.server.openrouter import canonicalize


@pytest.mark.parametrize("value", ['{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}'])
def test_rejects_ambiguous_json(value):
    with pytest.raises(ValueError):
        canonicalize(value, {})


def test_preserves_provider_decimal_precision():
    value = '{"a":0.12345678901234567890123456789}'
    assert canonicalize(value, {}) == value
