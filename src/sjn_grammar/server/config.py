"""Resource settings for the optional local API."""

from dataclasses import dataclass, field
from math import isfinite

from sjn_grammar import GrammarLimits


@dataclass(frozen=True, slots=True)
class ServerConfig:
    max_concurrency: int = 1
    max_body_bytes: int = 128 * 1024
    max_schema_bytes: int = 32 * 1024
    max_prompt_bytes: int = 16 * 1024
    max_new_tokens: int = 2048
    timeout_seconds: float = 60.0
    stream_buffer: int = 16
    optimized_masks: bool = False
    prometheus: bool = True
    playground: bool = False
    access_password: str | None = None
    grammar_limits: GrammarLimits = field(default_factory=GrammarLimits)

    def __post_init__(self) -> None:
        for name in (
            "max_concurrency",
            "max_body_bytes",
            "max_schema_bytes",
            "max_prompt_bytes",
            "max_new_tokens",
            "stream_buffer",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if not isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
