"""Public facade for compiling EBNF, opening parsers and validating text."""

from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass, field
from typing import Literal, Self

from sjn_grammar.config import GrammarLimits
from sjn_grammar.constraints import MaskCacheConfig, MaskOptimizer, exhaustive_mask
from sjn_grammar.contracts import (
    Backend,
    GenerationOptions,
    GenerationResult,
    TokenEvent,
    TokenizerAdapter,
    ValidationIssue,
    ValidationResult,
)
from sjn_grammar.decoding.generation import generate_events
from sjn_grammar.exceptions import ResourceLimitError
from sjn_grammar.grammar import Grammar, compile_ebnf
from sjn_grammar.parsers import EarleyParser
from sjn_grammar.schema.capabilities import SchemaCapabilities
from sjn_grammar.schema.json_schema import compile_json_schema
from sjn_grammar.schema.output import StructuredOutput
from sjn_grammar.schema.pydantic import compile_model
from sjn_grammar.telemetry import Observer, measure


@dataclass(frozen=True, slots=True)
class GrammarEngine:
    grammar: Grammar
    limits: GrammarLimits
    _structured: StructuredOutput | None = field(default=None, repr=False)

    @classmethod
    def from_ebnf(
        cls,
        source: str,
        *,
        start: str | None = None,
        limits: GrammarLimits | None = None,
        observer: Observer | None = None,
    ) -> Self:
        limits = limits if limits is not None else GrammarLimits()
        with measure(observer, "compile"):
            return cls(compile_ebnf(source, start=start, limits=limits), limits)

    @classmethod
    def from_json_schema(
        cls, schema: Mapping[str, object], *, limits: GrammarLimits | None = None,
        observer: Observer | None = None,
    ) -> Self:
        limits = limits if limits is not None else GrammarLimits()
        with measure(observer, "compile"):
            compiled = compile_json_schema(schema, limits)
        return cls(compiled.grammar, limits, StructuredOutput(compiled.capabilities))

    @classmethod
    def from_pydantic(
        cls, model: type[object], *, limits: GrammarLimits | None = None,
        observer: Observer | None = None,
    ) -> Self:
        limits = limits if limits is not None else GrammarLimits()
        with measure(observer, "compile"):
            grammar, output = compile_model(model, limits)
        return cls(grammar, limits, output)

    @classmethod
    def compile(
        cls,
        source: str | Mapping[str, object] | type[object],
        *,
        source_kind: Literal["ebnf", "json_schema", "pydantic"],
        start: str | None = None,
        limits: GrammarLimits | None = None,
        observer: Observer | None = None,
    ) -> Self:
        if source_kind == "ebnf" and isinstance(source, str):
            return cls.from_ebnf(source, start=start, limits=limits, observer=observer)
        if start is not None:
            raise ValueError("start is only available for EBNF source")
        if source_kind == "json_schema" and isinstance(source, Mapping):
            return cls.from_json_schema(source, limits=limits, observer=observer)
        if source_kind == "pydantic" and isinstance(source, type):
            return cls.from_pydantic(source, limits=limits, observer=observer)
        raise ValueError(f"invalid source for {source_kind!r}")

    @property
    def capabilities(self) -> SchemaCapabilities | None:
        """Return supported-profile restrictions and post-validation requirements."""
        return None if self._structured is None else self._structured.capabilities

    def new_parser(self) -> EarleyParser:
        return EarleyParser(self.grammar, limits=self.limits)

    def mask_optimizer(
        self, tokenizer: TokenizerAdapter, *, cache: MaskCacheConfig | None = None
    ) -> MaskOptimizer:
        """Build a reusable mask optimizer for this grammar and tokenizer."""
        return MaskOptimizer(self.grammar, tokenizer.vocabulary, cache=cache)

    def token_mask(
        self,
        parser: EarleyParser,
        tokenizer: TokenizerAdapter,
        *,
        optimizer: MaskOptimizer | None = None,
    ) -> tuple[bool, ...]:
        """Return grammar allowances indexed by model output token ID."""
        if parser.grammar is not self.grammar:
            raise ValueError("parser belongs to a different compiled grammar")
        if optimizer is not None:
            optimizer.require_binding(self.grammar, tokenizer.vocabulary)
            return optimizer.dense_mask(parser)
        return exhaustive_mask(parser, tokenizer.vocabulary)

    def allowed_tokens(
        self,
        parser: EarleyParser,
        tokenizer: TokenizerAdapter,
        *,
        optimizer: MaskOptimizer | None = None,
    ) -> frozenset[int]:
        """Return the IDs allowed by the current parser state."""
        if optimizer is not None:
            optimizer.require_binding(self.grammar, tokenizer.vocabulary)
            return frozenset(optimizer.packed_mask(parser).allowed_ids())
        return frozenset(
            token_id
            for token_id, allowed in enumerate(self.token_mask(parser, tokenizer))
            if allowed
        )

    def stream(
        self,
        *,
        backend: Backend,
        prompt: str,
        options: GenerationOptions | None = None,
        cancel: Callable[[], bool] | None = None,
        optimizer: MaskOptimizer | None = None,
        observer: Observer | None = None,
    ) -> Generator[TokenEvent | GenerationResult, None, None]:
        """Yield tokens with timing data, then yield the terminal result."""
        with measure(observer, "generation") as generation:
            result = yield from generate_events(
                self, backend, prompt, options or GenerationOptions(),
                cancel, optimizer, observer,
            )
            generation.outcome = result.status
        yield result

    def generate(
        self,
        *,
        backend: Backend,
        prompt: str,
        options: GenerationOptions | None = None,
        cancel: Callable[[], bool] | None = None,
        optimizer: MaskOptimizer | None = None,
        observer: Observer | None = None,
    ) -> GenerationResult:
        """Generate one grammar-constrained continuation."""
        for event in self.stream(
            backend=backend, prompt=prompt, options=options, cancel=cancel,
            optimizer=optimizer, observer=observer,
        ):
            if isinstance(event, GenerationResult):
                return event
        raise RuntimeError("generation ended without a result")

    def validate(
        self, data: str | bytes, *, observer: Observer | None = None
    ) -> ValidationResult:
        """Recognize complete input and distinguish invalid from incomplete input."""
        with measure(observer, "validation") as validation:
            result = self._validate(data)
            validation.outcome = "invalid" if result.issues else "ok"
            return result

    def _validate(self, data: str | bytes) -> ValidationResult:
        if isinstance(data, str):
            # Reject oversized text before allocating its UTF-8 representation.
            if len(data) > self.limits.max_input_bytes:
                raise ResourceLimitError("input bytes", self.limits.max_input_bytes)
            try:
                data = data.encode("utf-8")
            except UnicodeEncodeError:
                issue = ValidationIssue("invalid_unicode", "Input contains a surrogate")
                return ValidationResult(False, issues=(issue,))

        parser = self.new_parser()
        if not parser.advance(data):
            issue = ValidationIssue("invalid_prefix", "Input cannot be completed")
        elif not parser.is_complete():
            issue = ValidationIssue("incomplete", "Input ended before acceptance")
        else:
            _, validation = self._finish(data.decode("utf-8"))
            return validation
        return ValidationResult(False, issues=(issue,))

    def _finish(self, text: str) -> tuple[object, ValidationResult]:
        if self._structured is None:
            return None, ValidationResult(True)
        return self._structured.finish(text)
