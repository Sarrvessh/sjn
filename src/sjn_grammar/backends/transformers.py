"""Single-request autoregressive PyTorch backend with KV-cache reuse."""

from collections.abc import Sequence
from os import PathLike, fspath
from types import ModuleType
from typing import Any, Self, cast

from sjn_grammar._optional import require_model_package
from sjn_grammar.exceptions import InvalidLogitsError
from sjn_grammar.tokenization import HuggingFaceTokenizerAdapter


class TransformersBackend:
    """Load a decoder-only Transformers model and open independent sessions."""

    def __init__(
        self,
        model_name: str | PathLike[str],
        *,
        device: str = "cpu",
        revision: str | None = None,
        local_files_only: bool = False,
    ) -> None:
        torch = require_model_package("torch")
        hf = require_model_package("transformers")
        source = fspath(model_name)
        tokenizer = hf.AutoTokenizer.from_pretrained(
            source, revision=revision, local_files_only=local_files_only,
            use_fast=True, trust_remote_code=False,
        )
        model = hf.AutoModelForCausalLM.from_pretrained(
            source, revision=revision, local_files_only=local_files_only,
            torch_dtype=torch.float32, trust_remote_code=False, use_safetensors=True,
        )
        self._configure(torch, model, tokenizer, device)

    @classmethod
    def from_model(cls, model: Any, tokenizer: Any, *, device: str = "cpu") -> Self:
        """Wrap an existing decoder-only PyTorch model and fast tokenizer."""
        backend = cls.__new__(cls)
        backend._configure(require_model_package("torch"), model, tokenizer, device)
        return backend

    def _configure(
        self, torch: ModuleType, model: Any, tokenizer: Any, device: str
    ) -> None:
        if model.config.is_encoder_decoder:
            raise ValueError("the Transformers backend requires a decoder-only model")
        input_embeddings = model.get_input_embeddings()
        output_embeddings = model.get_output_embeddings()
        if input_embeddings is None or output_embeddings is None:
            raise ValueError("the model must expose input and output embeddings")

        eos = getattr(getattr(model, "generation_config", None), "eos_token_id", None)
        if eos is None:
            eos = getattr(model.config, "eos_token_id", None)
        eos_ids = (eos,) if isinstance(eos, int) else eos
        self._tokenizer = HuggingFaceTokenizerAdapter(
            tokenizer, eos_ids=eos_ids, logits_size=output_embeddings.weight.shape[0]
        )
        self._torch = torch
        self._device = torch.device(device)
        self._input_width: int = input_embeddings.weight.shape[0]
        self._model = model.to(self._device).eval()

    @property
    def tokenizer(self) -> HuggingFaceTokenizerAdapter:
        return self._tokenizer

    def start(self, prompt_ids: Sequence[int]) -> "_TransformersSession":
        if not prompt_ids:
            raise ValueError("the model requires at least one encoded prompt token")
        if any(not 0 <= token_id < self._input_width for token_id in prompt_ids):
            raise ValueError("prompt token ID is outside the model's input vocabulary")
        return _TransformersSession(
            self._torch, self._model, self._device, tuple(prompt_ids), self._input_width
        )


class _TransformersSession:
    def __init__(
        self,
        torch: ModuleType,
        model: Any,
        device: Any,
        prompt: tuple[int, ...],
        input_width: int,
    ) -> None:
        self._torch = torch
        self._model = model
        self._device = device
        self._input_width = input_width
        self._pending = prompt
        self._past: Any = None
        self._length = 0
        self._logits: tuple[float, ...] | None = None
        self._closed = False

    def next_logits(self) -> Sequence[float]:
        self._check_open()
        if self._logits is not None:
            return self._logits

        torch = self._torch
        length = self._length + len(self._pending)
        inputs = torch.tensor([self._pending], dtype=torch.long, device=self._device)
        attention = torch.ones((1, length), dtype=torch.long, device=self._device)
        with torch.inference_mode():
            output = self._model(
                input_ids=inputs,
                attention_mask=attention,
                past_key_values=self._past,
                use_cache=True,
                return_dict=True,
            )
            cache = getattr(output, "past_key_values", None)
            if cache is None:
                raise RuntimeError("model did not return a KV cache")
            logits = output.logits
            if logits.ndim != 3 or logits.shape[0] != 1 or not logits.shape[1]:
                raise InvalidLogitsError("expected a single row of next-token logits")
            scores = cast(list[float], logits[0, -1, :].cpu().tolist())

        self._past = cache
        self._length = length
        self._pending = ()
        self._logits = tuple(scores)
        return self._logits

    def append(self, token_id: int) -> None:
        self._check_open()
        if self._logits is None:
            raise RuntimeError("read next-token logits before committing a model token")
        if not 0 <= token_id < self._input_width:
            raise ValueError("generated token ID is outside the model's input range")
        self._pending = (token_id,)
        self._logits = None

    def close(self) -> None:
        self._closed = True
        self._past = None
        self._pending = ()
        self._logits = None

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("Transformers session is closed")
