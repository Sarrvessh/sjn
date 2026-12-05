"""Materialize and validate a grammar-accepted structured output."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sjn_grammar.contracts import ValidationIssue, ValidationResult
from sjn_grammar.schema.capabilities import SchemaCapabilities

ModelValidator = Callable[[str], tuple[object, tuple[ValidationIssue, ...]]]


@dataclass(frozen=True, slots=True)
class StructuredOutput:
    capabilities: SchemaCapabilities
    model_validator: ModelValidator | None = None

    def finish(self, text: str) -> tuple[object, ValidationResult]:
        schema_valid = None if self.capabilities.post_validation else True
        if self.model_validator is not None:
            parsed, issues = self.model_validator(text)
            return parsed, ValidationResult(True, schema_valid, not issues, issues)
        try:
            parsed = json.loads(text, parse_float=Decimal)
        except (ValueError, RecursionError, InvalidOperation):
            issue = ValidationIssue(
                "json_materialization",
                "JSON exceeds the decoder's representation limits",
            )
            return None, ValidationResult(True, schema_valid, issues=(issue,))
        return parsed, ValidationResult(True, schema_valid)
