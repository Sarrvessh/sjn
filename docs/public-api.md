# Public Python interfaces

The package exports `GrammarEngine`, `EarleyParser`, `compile_ebnf`, vocabulary types, tokenizer adapters, and generation contracts from `sjn_grammar`. Phase 4 adds JSON Schema and Pydantic v2 structured outputs.

## Compilation and validation

| Call | Status | Behavior |
| --- | --- | --- |
| `GrammarEngine.from_ebnf(source, *, start=None, limits=None)` | Implemented | Compile the documented EBNF dialect. |
| `GrammarEngine.compile(source, *, source_kind, start=None, limits=None)` | Implemented | Dispatch to `ebnf`, `json_schema`, or `pydantic`. `start` applies to EBNF. |
| `compile_ebnf(source, *, start=None, limits=None)` | Implemented | Return the immutable grammar IR directly. |
| `engine.new_parser()` | Implemented | Create an independent parser for a compiled grammar. |
| `engine.validate(data)` | Implemented | Assess complete UTF-8 text or bytes and return `ValidationResult`. |
| `GrammarEngine.from_json_schema(schema, *, limits=None)` | Implemented | Compile the supported structural subset of a JSON Schema mapping. |
| `GrammarEngine.from_pydantic(model, *, limits=None)` | Implemented | Compile from a Pydantic v2 model type and retain its final validator. |
| `engine.capabilities` | Implemented | Inspect profile restrictions and constraints that require application validation. |
| `engine.token_mask(parser, tokenizer)` | Implemented | Return a tuple of booleans indexed by model output token ID. |
| `engine.allowed_tokens(parser, tokenizer)` | Implemented | Return an immutable set of allowed token IDs. |
| `engine.mask_optimizer(tokenizer, *, cache=None)` | Implemented | Build a reusable trie and bounded caches for the grammar and vocabulary. |

Compilation is eager. EBNF syntax and static validation errors include a source line, column, and code point offset. An `IncrementalParser` gives atomic `advance` and `can_accept` operations, `is_complete`, `clone`, and `reset`. A resource-limit error is distinct from a false prefix decision. `validate` returns an `incomplete` issue for viable input that ends before acceptance, an `invalid_prefix` issue for rejected bytes or text, and an `invalid_unicode` issue for surrogate code points in a Python string.

The engine mask methods require a parser of its compiled grammar. To use a parser protocol implementation directly, call `sjn_grammar.constraints.exhaustive_mask(parser, vocabulary)`. `SyntheticTokenizer` takes an explicit `Vocabulary` and optional fixed prompt IDs. `HuggingFaceTokenizerAdapter(tokenizer, *, eos_ids=None, logits_size=None)` wraps a compatible fast tokenizer and snapshots its vocabulary. See the [token constraint documentation](token-constraints.md) for compatibility requirements.

The optional `optimizer=` keyword selects the optimized path in mask construction, generation, streaming, and `GrammarLogitsProcessor`. Direct mask consumers can call `optimizer.packed_mask(parser)`. [Optimized API and cache bounds](mask-optimization.md)

## Backends and generation

- `Backend.start(prompt_ids)` creates a `DecodeSession` scoped to one request. Its first `next_logits()` provides prefill logits. `append(token_id)` commits a generated ID before the next model step, and `close()` releases request state. The reference contract uses a sequence of scores for a simple model mock. A later tensor path can keep scores on-device.
- `engine.generate(backend=..., prompt=..., options=None, cancel=None)` returns `GenerationResult`. Use `GenerationOptions` for token budget, temperature, top-k, top-p, and seed. Temperature zero means greedy. The cancellation callback returns a boolean.
- `engine.stream(...)` yields `TokenEvent` values followed by a terminal `GenerationResult`. An event may have an empty text delta when a token ends inside a UTF-8 scalar. Closing the iterator releases the session. The final result identifies whether the emitted text is a successful structured output.
- `sjn_grammar.decoding.logits.GrammarLogitsProcessor` maintains independent parser states for fixed batch rows and derives grammar input from generated IDs only. The custom backend runs one sequence per session.

The result can carry partial text after failure. Consumers should check `status` before using `parsed`. A completed JSON null can legitimately have `parsed is None`. `schema_valid` and `application_valid` are `None` when those layers are unavailable or have not been checked. Pydantic validation issues carry an error code, input path, and message.

[Structured output behavior](structured-outputs.md)

## Usage

```python
from sjn_grammar import GenerationOptions, GrammarEngine
from sjn_grammar.backends import TransformersBackend

engine = GrammarEngine.from_ebnf('answer = "yes" | "no";')
backend = TransformersBackend(
    model_name="Qwen/Qwen2.5-0.5B-Instruct",
    device="cpu",
)
result = engine.generate(
    backend=backend,
    prompt="Does water freeze at 0 °C at standard pressure?",
    options=GenerationOptions(max_new_tokens=8, temperature=0.0),
)
```

The same options object works for generation and streaming. See [model integration](model-integration.md) for CPU setup, score ordering, and batching constraints.
