"""Configurable test tokenizer with a fixed prompt encoding."""

from dataclasses import dataclass

from sjn_grammar.tokenization.vocabulary import Vocabulary


@dataclass(frozen=True, slots=True)
class SyntheticTokenizer:
    """Use explicit byte fragments and return the configured prompt IDs."""

    vocabulary: Vocabulary
    prompt_ids: tuple[int, ...] = ()

    def encode_prompt(self, prompt: str) -> tuple[int, ...]:
        return self.prompt_ids
