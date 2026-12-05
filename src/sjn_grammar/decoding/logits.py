"""Hugging Face-compatible logits processor with independent batch rows."""

from dataclasses import dataclass
from typing import Any, cast

from sjn_grammar._optional import require_model_package
from sjn_grammar.constraints import MaskOptimizer, PackedMask
from sjn_grammar.constraints.tensor import packed_batch_to_tensor
from sjn_grammar.contracts import TokenizerAdapter
from sjn_grammar.engine import GrammarEngine
from sjn_grammar.exceptions import (
    InvalidLogitsError,
    InvalidPrefixError,
    NoValidTokensError,
)
from sjn_grammar.parsers import EarleyParser


@dataclass(frozen=True, slots=True)
class _Row:
    parser: EarleyParser
    suffix: tuple[int, ...]
    eos: int | None = None


class GrammarLogitsProcessor:
    """Constrain fixed batch rows through Transformers' LogitsProcessorList."""

    def __init__(
        self,
        engine: GrammarEngine,
        tokenizer: TokenizerAdapter,
        *,
        prompt_width: int,
        batch_size: int = 1,
        pad_token_id: int | None = None,
        optimizer: MaskOptimizer | None = None,
    ) -> None:
        if type(prompt_width) is not int or prompt_width < 0:
            raise ValueError("prompt_width must be a nonnegative integer")
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        self._vocabulary = tokenizer.vocabulary
        if optimizer is not None:
            optimizer.require_binding(engine.grammar, self._vocabulary)
        self._optimizer = optimizer
        width = len(self._vocabulary.token_bytes)
        if pad_token_id is not None and (
            type(pad_token_id) is not int or not 0 <= pad_token_id < width
        ):
            raise ValueError("pad_token_id must belong to the model output vocabulary")
        self._torch = require_model_package("torch")
        self._engine = engine
        self._tokenizer = tokenizer
        self._prompt_width = prompt_width
        self._batch_size = batch_size
        self._pad_token_id = pad_token_id
        self._rows: list[_Row] = []

    def reset(self) -> None:
        """Discard retained generated suffixes before using a fresh batch."""
        self._rows.clear()

    def __call__(self, input_ids: Any, scores: Any) -> Any:
        width = len(self._vocabulary.token_bytes)
        if scores.shape != (self._batch_size, width) or not scores.is_floating_point():
            raise InvalidLogitsError("expected float scores [batch_size, vocab_size]")
        if (
            input_ids.ndim != 2
            or input_ids.shape[0] != self._batch_size
            or input_ids.shape[1] < self._prompt_width
        ):
            raise InvalidPrefixError("input shape does not match the configured batch")

        suffixes = cast(list[list[int]], input_ids[:, self._prompt_width:].tolist())
        rows: list[_Row] = []
        masks: list[tuple[bool, ...]] = []
        packed: list[PackedMask] = []
        for index, ids in enumerate(suffixes):
            previous = self._rows[index] if self._rows else None
            row = self._replay(tuple(ids), previous)
            rows.append(row)
            if self._optimizer is not None:
                if row.eos is None:
                    packed.append(self._optimizer.packed_mask(row.parser))
                else:
                    pad = self._padding_after(row.eos)
                    packed.append(PackedMask.from_ids(width, (pad,)))
            elif row.eos is None:
                masks.append(self._engine.token_mask(row.parser, self._tokenizer))
            else:
                padding = self._padding_after(row.eos)
                masks.append(tuple(token_id == padding for token_id in range(width)))

        torch = self._torch
        if self._optimizer is None:
            allowed = torch.tensor(masks, dtype=torch.bool, device=scores.device)
        else:
            allowed = packed_batch_to_tensor(packed, torch=torch, device=scores.device)
        masked = scores.masked_fill(~allowed, float("-inf"))
        # Finished rows only serve as padding while other rows continue.
        for index, row in enumerate(rows):
            if row.eos is not None:
                masked[index, self._padding_after(row.eos)] = 0.0
        if bool((torch.isnan(masked) | torch.isposinf(masked)).any()):
            raise InvalidLogitsError("an allowed score is NaN or positive infinity")
        if not bool(torch.isfinite(masked).any(dim=1).all()):
            raise NoValidTokensError("a row has no allowed token with a finite score")
        self._rows = rows
        return masked

    def _replay(self, suffix: tuple[int, ...], previous: _Row | None) -> _Row:
        if previous is not None and suffix[:len(previous.suffix)] == previous.suffix:
            if suffix == previous.suffix:
                return previous
            parser = previous.parser.clone()
            offset = len(previous.suffix)
            eos = previous.eos
        else:
            parser = self._engine.new_parser()
            offset = 0
            eos = None

        for token_id in suffix[offset:]:
            if type(token_id) is not int or not 0 <= token_id < len(
                self._vocabulary.token_bytes
            ):
                raise InvalidPrefixError("generated token ID is outside the vocabulary")
            if eos is not None:
                if token_id != self._padding_after(eos):
                    raise InvalidPrefixError("generated history has a token after EOS")
            elif token_id in self._vocabulary.eos_ids:
                if not parser.is_complete():
                    raise InvalidPrefixError("EOS appears before grammar acceptance")
                eos = token_id
            else:
                fragment = self._vocabulary.token_bytes[token_id]
                if not fragment or not parser.advance(fragment):
                    raise InvalidPrefixError("generated token violates the grammar")
        return _Row(parser, suffix, eos)

    def _padding_after(self, eos: int) -> int:
        return eos if self._pad_token_id is None else self._pad_token_id
