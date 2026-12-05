import pytest

from sjn_grammar import (
    GenerationOptions,
    GenerationResult,
    GenerationStatus,
    GrammarEngine,
    SyntheticTokenizer,
    TokenEvent,
    Vocabulary,
)
from sjn_grammar.backends import MockBackend

pydantic = pytest.importorskip("pydantic")


def _backend(text: str) -> MockBackend:
    vocabulary = Vocabulary((text.encode(), None), frozenset({1}))
    return MockBackend(SyntheticTokenizer(vocabulary), lambda *_: [0, 100])


def test_pydantic_shape_and_returned_model() -> None:
    class Product(pydantic.BaseModel):
        name: str
        price: float
        in_stock: bool
        tags: list[str]

    engine = GrammarEngine.from_pydantic(Product)
    text = '{"name":"Tea","price":2.5,"in_stock":true,"tags":["herbal"]}'
    result = engine.generate(backend=_backend(text), prompt="extract")
    assert result.status == GenerationStatus.COMPLETED
    assert result.parsed == Product(
        name="Tea", price=2.5, in_stock=True, tags=["herbal"]
    )
    assert result.validation is not None
    assert result.validation.grammar_valid
    assert result.validation.schema_valid is True
    assert result.validation.application_valid is True
    assert engine.capabilities is not None
    assert "closed_model_shape" in {
        item.code for item in engine.capabilities.restrictions
    }


def test_custom_validator_reports_failure_after_grammar_acceptance() -> None:
    class Even(pydantic.BaseModel):
        amount: int

        @pydantic.field_validator("amount")
        @classmethod
        def even_only(cls, value: int) -> int:
            if value % 2:
                raise ValueError("expected an even amount")
            return value

    engine = GrammarEngine.from_pydantic(Even)
    text = '{"amount":3}'
    events = list(engine.stream(backend=_backend(text), prompt="estimate"))
    assert isinstance(events[0], TokenEvent)
    result = events[-1]
    assert isinstance(result, GenerationResult)
    assert result.status == GenerationStatus.VALIDATION_FAILED and result.parsed is None
    assert result.text == text
    validation = result.validation
    assert validation is not None and validation.grammar_valid
    assert validation.schema_valid is True and validation.application_valid is False
    assert validation.issues[0].path == ("amount",)
    assert validation.issues[0].code == "value_error"
    assert engine.validate(text) == validation
    at_budget = engine.generate(
        backend=_backend(text), prompt="", options=GenerationOptions(max_new_tokens=1)
    )
    assert at_budget.status == GenerationStatus.VALIDATION_FAILED
    assert at_budget.validation == validation


def test_deferred_numeric_assertion_exposed_and_checked() -> None:
    class Positive(pydantic.BaseModel):
        amount: int = pydantic.Field(gt=0)

    engine = GrammarEngine.compile(Positive, source_kind="pydantic")
    assert engine.capabilities is not None
    assert [item.path for item in engine.capabilities.post_validation] == [
        ("properties", "amount", "exclusiveMinimum")
    ]
    result = engine.generate(backend=_backend('{"amount":0}'), prompt="")
    assert result.status == GenerationStatus.VALIDATION_FAILED
    assert result.validation is not None and result.validation.grammar_valid
    assert result.validation.schema_valid is None
    assert result.validation.application_valid is False
    assert result.validation.issues[0].code == "greater_than"
    assert engine.validate('{"amount":1}').application_valid is True


def test_nested_models_use_refs_optional_fields_and_aliases() -> None:
    class Child(pydantic.BaseModel):
        field: str = pydantic.Field(alias="display_name", min_length=1)

    class Parent(pydantic.BaseModel):
        child: Child | None = None

    engine = GrammarEngine.from_pydantic(Parent)
    assert engine.validate("{}").application_valid is True
    assert engine.validate('{"child":null}').application_valid is True
    assert engine.validate('{"child":{"display_name":"a"}}').application_valid is True
    assert not engine.validate('{"child":{"field":"a"}}').grammar_valid
