"""Limits for grammar compilation and individual parser states."""

from dataclasses import dataclass, fields


@dataclass(frozen=True, slots=True)
class GrammarLimits:
    max_source_bytes: int = 64 * 1024
    max_group_depth: int = 128
    max_grammar_units: int = 16_384
    max_input_bytes: int = 64 * 1024
    max_chart_items: int = 250_000
    max_parser_work: int = 2_000_000
    max_schema_depth: int = 64

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{field.name} must be a positive integer")
