"""Dependency-free protocols and result types for the decoding runtime."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
from typing import Protocol, Self

from sjn_grammar.tokenization.vocabulary import Vocabulary as Vocabulary


class IncrementalParser(Protocol):
    """A per-request parser accepting a stream of strict UTF-8 bytes."""

    def advance(self, data: bytes) -> bool:
        """Commit the bytes if they form a viable prefix."""
        ...

    def can_accept(self, data: bytes) -> bool:
        """Test prefix viability without changing the parser."""
        ...

    def is_complete(self) -> bool:
        """Report grammar acceptance with no pending UTF-8 bytes."""
        ...

    def clone(self) -> Self:
        """Fork an independently mutable parser."""
        ...

    def reset(self) -> None:
        """Restore the initial parser state."""
        ...


class TokenizerAdapter(Protocol):
    """Tokenizer verified to support append-only continuation bytes."""

    @property
    def vocabulary(self) -> Vocabulary: ...

    def encode_prompt(self, prompt: str) -> Sequence[int]: ...


class DecodeSession(Protocol):
    """Own the model and KV-cache state for one request."""

    def next_logits(self) -> Sequence[float]:
        """Read the logits for the next generated token."""
        ...

    def append(self, token_id: int) -> None:
        """Commit a generated ID for the next model step."""
        ...

    def close(self) -> None:
        """Release per-request resources."""
        ...


class Backend(Protocol):
    """Open independent model sessions."""

    @property
    def tokenizer(self) -> TokenizerAdapter: ...

    def start(self, prompt_ids: Sequence[int]) -> DecodeSession: ...


class GenerationStatus(StrEnum):
    COMPLETED = "completed"
    TOKEN_LIMIT_REACHED = "token_limit_reached"
    NO_VALID_TOKENS = "no_valid_tokens"
    CANCELLED = "cancelled"
    VALIDATION_FAILED = "validation_failed"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"
    INVALID_LOGITS = "invalid_logits"


@dataclass(frozen=True, slots=True)
class GenerationOptions:
    max_new_tokens: int = 256
    temperature: float = 0.0
    top_k: int | None = None
    top_p: float | None = None
    seed: int | None = None
    diagnostics: bool = False

    def __post_init__(self) -> None:
        if type(self.max_new_tokens) is not int or self.max_new_tokens < 0:
            raise ValueError("max_new_tokens must be a nonnegative integer")
        if not isfinite(self.temperature) or self.temperature < 0:
            raise ValueError("temperature must be finite and nonnegative")
        if self.top_k is not None and (type(self.top_k) is not int or self.top_k < 1):
            raise ValueError("top_k must be a positive integer")
        if self.top_p is not None and not 0 < self.top_p <= 1:
            raise ValueError("top_p must be in (0, 1]")


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    message: str
    path: tuple[str | int, ...] = ()


@dataclass(frozen=True, slots=True)
class ValidationResult:
    grammar_valid: bool
    schema_valid: bool | None = None
    application_valid: bool | None = None
    issues: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class ParserSnapshot:
    consumed_bytes: int
    pending_utf8_bytes: int
    chart_columns: int
    chart_items: int
    scanning_items: int
    accepting: bool


@dataclass(frozen=True, slots=True)
class CandidateToken:
    token_id: int
    fragment: str
    score: float
    allowed: bool
    reason: str


@dataclass(frozen=True, slots=True)
class TokenDiagnostic:
    state: ParserSnapshot
    rejected_token_count: int
    raw_top: tuple[CandidateToken, ...]
    allowed_top: tuple[CandidateToken, ...]


@dataclass(frozen=True, slots=True)
class TokenEvent:
    token_id: int
    text_delta: str
    allowed_token_count: int
    mask_seconds: float
    forward_seconds: float
    sampling_seconds: float
    diagnostic: TokenDiagnostic | None = None


@dataclass(frozen=True, slots=True)
class GenerationResult:
    status: GenerationStatus
    text: str
    token_ids: tuple[int, ...]
    parsed: object = None
    validation: ValidationResult | None = None
    metrics: tuple[TokenEvent, ...] = ()
