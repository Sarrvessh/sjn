"""Run one autoregressive request and emit incremental token events."""

from codecs import getincrementaldecoder
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from random import Random
from typing import TYPE_CHECKING

from sjn_grammar.constraints import MaskOptimizer
from sjn_grammar.constraints.bitset import PackedMask
from sjn_grammar.contracts import (
    Backend,
    DecodeSession,
    GenerationOptions,
    GenerationResult,
    GenerationStatus,
    TokenEvent,
    ValidationResult,
)
from sjn_grammar.decoding.diagnostics import inspect_candidates
from sjn_grammar.decoding.sampler import sample_token
from sjn_grammar.exceptions import (
    InvalidLogitsError,
    NoValidTokensError,
    ResourceLimitError,
)
from sjn_grammar.telemetry import Observer, measure

if TYPE_CHECKING:
    from sjn_grammar.engine import GrammarEngine


@dataclass(slots=True)
class _Output:
    engine: "GrammarEngine"
    observer: Observer | None
    pieces: list[str] = field(default_factory=list)
    ids: list[int] = field(default_factory=list)
    events: list[TokenEvent] = field(default_factory=list)

    def result(self, status: GenerationStatus) -> GenerationResult:
        text = "".join(self.pieces)
        parsed = None
        validation: ValidationResult | None = None
        if status == GenerationStatus.COMPLETED:
            with measure(self.observer, "validation") as check:
                parsed, validation = self.engine._finish(text)
                if validation.issues:
                    status = GenerationStatus.VALIDATION_FAILED
                    check.outcome = "invalid"
        return GenerationResult(
            status, text, tuple(self.ids), parsed=parsed,
            validation=validation, metrics=tuple(self.events),
        )


def generate_events(
    engine: "GrammarEngine",
    backend: Backend,
    prompt: str,
    options: GenerationOptions,
    cancel: Callable[[], bool] | None,
    optimizer: MaskOptimizer | None = None,
    observer: Observer | None = None,
) -> Generator[TokenEvent, None, GenerationResult]:
    """Yield sampled token events, then return a terminal result."""
    output = _Output(engine, observer)
    session: DecodeSession | None = None
    rng = Random(options.seed)
    decoder = getincrementaldecoder("utf-8")("strict")
    try:
        if cancel is not None and cancel():
            return output.result(GenerationStatus.CANCELLED)
        parser = engine.new_parser()
        tokenizer = backend.tokenizer
        vocabulary = tokenizer.vocabulary
        if optimizer is not None:
            optimizer.require_binding(engine.grammar, vocabulary)
        for _ in range(options.max_new_tokens):
            if cancel is not None and cancel():
                return output.result(GenerationStatus.CANCELLED)

            mask: tuple[bool, ...] | PackedMask
            with measure(observer, "mask") as mask_time:
                if optimizer is None:
                    mask = engine.token_mask(parser, tokenizer)
                else:
                    mask = optimizer.packed_mask(parser, observer=observer)
            if cancel is not None and cancel():
                return output.result(GenerationStatus.CANCELLED)
            allowed_count = mask.count() if isinstance(mask, PackedMask) else sum(mask)
            if not allowed_count:
                return output.result(GenerationStatus.NO_VALID_TOKENS)

            with measure(observer, "forward") as forward_time:
                if session is None:
                    session = backend.start(tokenizer.encode_prompt(prompt))
                logits = session.next_logits()
            if cancel is not None and cancel():
                return output.result(GenerationStatus.CANCELLED)

            with measure(observer, "sample") as sample_time:
                token_id = sample_token(logits, mask, options, rng)
            diagnostic = inspect_candidates(
                logits, mask, vocabulary, parser.snapshot(), allowed_count
            ) if options.diagnostics else None
            eos = token_id in vocabulary.eos_ids
            delta = ""
            if not eos:
                fragment = vocabulary.token_bytes[token_id]
                with measure(observer, "transition"):
                    if not fragment or not parser.advance(fragment):
                        raise RuntimeError("token mask and parser transition disagree")
                delta = decoder.decode(fragment)
                session.append(token_id)
                output.ids.append(token_id)
                output.pieces.append(delta)

            event = TokenEvent(
                token_id, delta, allowed_count, mask_time.duration,
                forward_time.duration, sample_time.duration, diagnostic,
            )
            output.events.append(event)
            yield event
            if eos:
                return output.result(GenerationStatus.COMPLETED)

        if cancel is not None and cancel():
            return output.result(GenerationStatus.CANCELLED)
        status = (
            GenerationStatus.COMPLETED if parser.is_complete()
            else GenerationStatus.TOKEN_LIMIT_REACHED
        )
        return output.result(status)
    except NoValidTokensError:
        return output.result(GenerationStatus.NO_VALID_TOKENS)
    except InvalidLogitsError:
        return output.result(GenerationStatus.INVALID_LOGITS)
    except ResourceLimitError:
        return output.result(GenerationStatus.RESOURCE_LIMIT_REACHED)
    finally:
        if session is not None:
            session.close()
