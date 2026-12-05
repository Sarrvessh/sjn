"""Report which schema constraints are enforced during decoding."""

from dataclasses import dataclass

from sjn_grammar.contracts import ValidationIssue


@dataclass(frozen=True, slots=True)
class SchemaCapabilities:
    """Immutable report for one compiled structural profile."""

    source: str
    restrictions: tuple[ValidationIssue, ...] = ()
    post_validation: tuple[ValidationIssue, ...] = ()
