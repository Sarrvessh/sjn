"""Deterministic in-process model backend for tests and examples."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sjn_grammar.contracts import TokenizerAdapter

ScoreProvider = Callable[[tuple[int, ...], tuple[int, ...]], Sequence[float]]


@dataclass(frozen=True, slots=True)
class MockBackend:
    """Call a score provider with the prompt and generated ID histories."""

    tokenizer: TokenizerAdapter
    score_provider: ScoreProvider

    def start(self, prompt_ids: Sequence[int]) -> "_MockSession":
        return _MockSession(tuple(prompt_ids), self.score_provider)


class _MockSession:
    def __init__(self, prompt_ids: tuple[int, ...], provider: ScoreProvider) -> None:
        self._prompt = prompt_ids
        self._provider = provider
        self._generated: list[int] = []
        self._closed = False

    def next_logits(self) -> Sequence[float]:
        self._check_open()
        return self._provider(self._prompt, tuple(self._generated))

    def append(self, token_id: int) -> None:
        self._check_open()
        self._generated.append(token_id)

    def close(self) -> None:
        self._closed = True
        self._generated.clear()

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("mock session is closed")
