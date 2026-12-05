"""Optional benchmark-only adapters onto one Hugging Face decode loop."""

import json
from collections.abc import Callable
from typing import Any

Factory = Callable[[int], Any]


def competitor(
    name: str, model: Any, tokenizer: Any, schema: dict[str, Any]
) -> Factory:
    schema_text = json.dumps(schema, separators=(",", ":"))
    if name == "xgrammar":
        import xgrammar
        from xgrammar.contrib.hf import LogitsProcessor

        info = xgrammar.TokenizerInfo.from_huggingface(
            tokenizer, vocab_size=model.config.vocab_size
        )
        compiled = xgrammar.GrammarCompiler(info).compile_json_schema(schema_text)
        return lambda _: LogitsProcessor(compiled)
    if name == "outlines":
        import outlines
        from outlines.backends.outlines_core import OutlinesCoreBackend

        backend = OutlinesCoreBackend(outlines.from_transformers(model, tokenizer))
        return lambda _: backend.get_json_schema_logits_processor(schema_text)
    if name == "lm-format-enforcer":
        from lmformatenforcer import JsonSchemaParser
        from lmformatenforcer.integrations.transformers import (
            build_token_enforcer_tokenizer_data,
            build_transformers_prefix_allowed_tokens_fn,
        )
        from transformers import PrefixConstrainedLogitsProcessor

        data = build_token_enforcer_tokenizer_data(tokenizer)

        def create(_: int) -> Any:
            callback = build_transformers_prefix_allowed_tokens_fn(
                data, JsonSchemaParser(schema)
            )
            return PrefixConstrainedLogitsProcessor(callback, num_beams=1)

        return create
    raise ValueError(f"unknown competitor {name!r}")
