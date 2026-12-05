"""Append-only byte adapters for fast Hugging Face ByteLevel tokenizers."""

import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol

from sjn_grammar.exceptions import TokenizerCompatibilityError
from sjn_grammar.tokenization.vocabulary import Vocabulary


class _SerializedTokenizer(Protocol):
    def to_str(self) -> str: ...


class _FastTokenizer(Protocol):
    @property
    def is_fast(self) -> bool: ...

    @property
    def backend_tokenizer(self) -> _SerializedTokenizer: ...

    @property
    def all_special_ids(self) -> Sequence[int]: ...

    @property
    def eos_token_id(self) -> int | None: ...

    def get_vocab(self) -> Mapping[str, int]: ...

    def encode(self, text: str, *, add_special_tokens: bool) -> Sequence[int]: ...


def _byte_alphabet() -> dict[str, int]:
    # ByteLevel preserves these visible code points, then assigns the other
    # bytes consecutive code points above Latin-1 in ascending byte order.
    visible = set(range(33, 127)) | set(range(161, 173)) | set(range(174, 256))
    alphabet = {chr(byte): byte for byte in visible}
    missing = (byte for byte in range(256) if byte not in visible)
    alphabet.update((chr(256 + index), byte) for index, byte in enumerate(missing))
    return alphabet


_BYTES = _byte_alphabet()
_DECODER_FLAGS = {"add_prefix_space", "trim_offsets", "use_regex"}


class HuggingFaceTokenizerAdapter:
    """Use a fast tokenizer whose sole decoder is ByteLevel.

    All added and special tokens are reserved. Explicit EOS IDs override the
    tokenizer EOS, so a caller can supply the model's full EOS configuration.
    """

    def __init__(
        self,
        tokenizer: _FastTokenizer,
        *,
        eos_ids: Iterable[int] | None = None,
        logits_size: int | None = None,
    ) -> None:
        if getattr(tokenizer, "is_fast", False) is not True:
            raise TokenizerCompatibilityError("expected a fast Hugging Face tokenizer")
        vocab = dict(tokenizer.get_vocab())
        _validate_token_ids(vocab.values())
        known = frozenset(vocab.values())
        if not known or len(known) != len(vocab):
            raise TokenizerCompatibilityError("vocabulary must have unique IDs")
        reserved = _added_ids(tokenizer.backend_tokenizer.to_str(), vocab)
        default_eos = tokenizer.eos_token_id
        tokenizer_eos = () if default_eos is None else (default_eos,)
        special = (*tokenizer.all_special_ids, *tokenizer_eos)
        eos = tokenizer_eos if eos_ids is None else tuple(eos_ids)
        _validate_token_ids((*special, *eos))
        if not known.issuperset((*special, *eos)):
            raise TokenizerCompatibilityError("special and EOS IDs must exist")
        reserved.update(special)
        reserved.update(eos)
        fragments: dict[int, bytes | None] = {}
        for symbol, token_id in vocab.items():
            if token_id in reserved:
                continue
            try:
                fragments[token_id] = bytes(_BYTES[point] for point in symbol)
            except KeyError as error:
                raise TokenizerCompatibilityError(
                    f"ordinary token ID {token_id} is outside the ByteLevel alphabet"
                ) from error

        minimum_size = max(known) + 1
        size = minimum_size if logits_size is None else logits_size
        if type(size) is not int or size < minimum_size:
            raise TokenizerCompatibilityError(
                "model output width does not cover tokenizer IDs"
            )
        self._vocabulary = Vocabulary.from_mapping(fragments, eos_ids=eos, size=size)
        self._tokenizer = tokenizer
        self._known = known

    @property
    def vocabulary(self) -> Vocabulary:
        return self._vocabulary

    def encode_prompt(self, prompt: str) -> tuple[int, ...]:
        ids = tuple(self._tokenizer.encode(prompt, add_special_tokens=True))
        if not self._known.issuperset(ids):
            raise TokenizerCompatibilityError("prompt encoded to an unknown token ID")
        return ids


def _validate_token_ids(ids: Iterable[int]) -> None:
    if any(type(token_id) is not int or token_id < 0 for token_id in ids):
        raise TokenizerCompatibilityError("token IDs must be nonnegative integers")


def _added_ids(serialized: str, vocab: Mapping[str, int]) -> set[int]:
    try:
        metadata = json.loads(serialized)
    except json.JSONDecodeError as error:
        raise TokenizerCompatibilityError("invalid fast tokenizer metadata") from error
    decoder = metadata.get("decoder") if isinstance(metadata, dict) else None
    if (
        not isinstance(decoder, dict)
        or decoder.get("type") != "ByteLevel"
        or set(decoder) - _DECODER_FLAGS - {"type"}
        or any(type(decoder[key]) is not bool for key in decoder.keys() - {"type"})
    ):
        raise TokenizerCompatibilityError("expected a standalone ByteLevel decoder")
    added = metadata.get("added_tokens")
    if not isinstance(added, list):
        raise TokenizerCompatibilityError("expected a list of added tokens")

    reserved = set()
    for entry in added:
        if not isinstance(entry, dict):
            raise TokenizerCompatibilityError("invalid added token metadata")
        token_id = entry.get("id")
        content = entry.get("content")
        if type(token_id) is not int or not isinstance(content, str):
            raise TokenizerCompatibilityError("added token must define an ID and text")
        if vocab.get(content) != token_id:
            raise TokenizerCompatibilityError("added token ID mismatch")
        reserved.add(token_id)
    return reserved
