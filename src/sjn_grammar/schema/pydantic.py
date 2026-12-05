"""Compile Pydantic v2 structural schemas and run final model validation."""

from importlib import import_module

from sjn_grammar.config import GrammarLimits
from sjn_grammar.contracts import ValidationIssue
from sjn_grammar.exceptions import SchemaCompilationError
from sjn_grammar.grammar import Grammar
from sjn_grammar.schema.json_schema import compile_json_schema
from sjn_grammar.schema.output import StructuredOutput


def compile_model(
    model: type[object], limits: GrammarLimits
) -> tuple[Grammar, StructuredOutput]:
    try:
        library = import_module("pydantic")
    except ImportError as error:
        raise ImportError(
            "Install sjn-grammar[pydantic] to use Pydantic models."
        ) from error
    if not isinstance(model, type) or not issubclass(model, library.BaseModel):
        raise TypeError("expected a Pydantic v2 BaseModel subclass")
    schema_method = getattr(model, "model_json_schema", None)
    validation_method = getattr(model, "model_validate_json", None)
    if not callable(schema_method) or not callable(validation_method):
        raise TypeError("expected a Pydantic v2 BaseModel subclass")
    try:
        schema = schema_method(mode="validation")
    except library.PydanticUserError as error:
        raise SchemaCompilationError(
            "Pydantic model could not produce a JSON Schema"
        ) from error
    compiled = compile_json_schema(schema, limits, pydantic=True)

    def validate(text: str) -> tuple[object, tuple[ValidationIssue, ...]]:
        try:
            return validation_method(text), ()
        except library.ValidationError as error:
            issues = tuple(
                ValidationIssue(item["type"], item["msg"], tuple(item["loc"]))
                for item in error.errors(include_input=False, include_context=False)
            )
            return None, issues

    return compiled.grammar, StructuredOutput(compiled.capabilities, validate)
