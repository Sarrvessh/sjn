# Feasibility and architecture

## Feasibility assessment

An independent Python recognizer, synthetic tokenizer, and deterministic model mock are feasible on a Windows CPU. The initial scanner trades latency for a simple correctness oracle. Real-model feasibility depends on CPU inference cost, vocabulary size, grammar shape, and output length. Exhaustive scanning of a large vocabulary against an ambiguous grammar may dominate token latency even when model inference itself fits in memory. No real-time latency target is assumed.

The development host reports Windows build 26300, AMD64, Python 3.11.9, 20 logical CPUs, and an RTX 3050 Ti Laptop GPU with 4,096 MiB VRAM. The installed PyTorch package reports a CPU build. Host RAM and CUDA execution were not verified. CPU is the default, and CUDA support will depend on a compatible PyTorch wheel and available VRAM.

The first proposed end-to-end model is Qwen2.5-0.5B-Instruct with an explicitly pinned revision and short generations. Its advertised 0.49 billion parameters imply about 1.96 GB in FP32 weights alone. Model loading, activations, the KV cache, the tokenizer, and Python allocations add to that estimate. A 1.5B model would need roughly 6 GB in FP32 weights alone. SmolLM2-360M-Instruct is a lower-weight fallback if its tokenizer contract can be verified. These are planning estimates. [Qwen model card](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)

## Component boundaries

```mermaid
flowchart TD
    EBNF --> Compiler
    JSON["JSON Schema"] --> Compiler
    Pydantic --> JSON
    Compiler --> IR["Immutable grammar IR"]
    IR --> Parser["Per-request Earley parser"]
    Tokenizer["Verified tokenizer vocabulary"] --> Mask["Token constraint engine"]
    Parser --> Mask
    Backend["Model session and KV cache"] --> Sampler["Masked sampler"]
    Mask --> Sampler
    Sampler --> Commit["Commit token bytes and ID"]
    Commit --> Parser
    Commit --> Backend
    Commit --> Stream["Streaming text and timing"]
    Parser --> Validate["Final validation and status"]
```

| Module | Responsibility | State and limits |
| --- | --- | --- |
| `grammar` | Parse EBNF, normalize to IR, check references, reachability, productivity and nullability | Immutable productions, stable rule IDs, source spans. Cap source size, nesting and production expansion. |
| `parsers` | Recognize UTF-8 prefixes and accepting states | Per-request chart and pending bytes. Cap input bytes, chart items and closure work. |
| `schema` | Compile structural JSON Schema and validate Pydantic output | Include schema paths in unsupported-keyword errors. Cap input depth and compiled grammar size. |
| `tokenization` | Map model token IDs to append-only bytes and reserved token kinds | Freeze vocabulary per adapter. Verify decoder configuration, vocabulary gaps, EOS IDs and output dimensions. |
| `constraints` | Construct exact masks over the supported vocabulary | Start with exhaustive speculative scanning. Introduce tries and bounded caches after differential verification. |
| `decoding` | Apply masks, sample, handle termination and report timings | Own seed and parser per request. Distinguish dead ends, resource limits and invalid logits. |
| `backends` | Prefill prompt IDs and advance the model session | Own the attention state and KV cache per request. Keep Torch tensors out of the formal grammar runtime. |

Compiled grammars and vocabularies may be shared. Each request owns its chart, pending UTF-8 bytes, random number generator, and model session. Parser limits raise a distinct resource error because an abandoned search cannot establish grammar rejection. Check cancellation between units of work and close sessions in a finally block. A synchronous model forward may delay cancellation until it returns. Avoid collecting prompts and generated content in default telemetry. Track compile, transition, mask, forward, sample and validation times separately, and include resource and failure status.

## Token constraint design

Phase 2 implements the exhaustive scanner and the standalone ByteLevel adapter. See [token constraints](token-constraints.md) for the supported decoder configurations and the offline smoke test.

For the first Hugging Face adapter, verify fast ByteLevel decoder configurations and reverse their byte-to-symbol mapping on the serialized vocabulary. Independent token decoding can insert replacement characters for split UTF-8 or apply decoder cleanup that changes earlier text. Validate token sequences against the tokenizer with cleanup disabled on complete UTF-8, including leading spaces, punctuation, added tokens, and split code points. Reject unsupported decoder pipelines and unclassified added tokens with a compatibility error. Resolve EOS from model and tokenizer configuration, treat all other special tokens as unavailable, and check the model's output vocabulary dimension for inaccessible IDs. [Hugging Face decoder reference](https://huggingface.co/docs/tokenizers/api/decoders)

```text
reference_mask(parser, vocabulary):
    allowed = all_false(length(vocabulary))
    for id in output_token_ids:
        if id is EOS:
            allowed[id] = parser.is_complete()
        else if id has nonempty ordinary bytes:
            candidate = parser.clone()
            allowed[id] = candidate.advance(bytes_for(id))
    return allowed
```

A valid grammar prefix can still be stranded by the tokenizer vocabulary or the remaining token budget. EOS is allowed only at acceptance with no pending UTF-8 bytes. Ordinary tokens emitting zero bytes are disabled to prevent loops without grammar progress.

For vocabulary size V, token lengths Lᵢ, clone cost C, and speculative parser cost T(Lᵢ), a scan costs O(V + sum(C + T(Lᵢ))) in the worst case. The mask uses O(V) bits when packed. A trie takes O(total vocabulary bytes + V) storage and allows an explored edge to advance the parser once for all tokens sharing that prefix. False prefixes prune entire subtrees. A later cache must key on grammar identity, full chart history or equivalent immutable state identity, pending UTF-8, and any tokenizer and limit settings that affect the result. The current chart alone can lose completion information from earlier origin columns. Bound entries and retained bytes and distinguish cache misses from rejection.

## Autoregressive decoding and validation

Prefill processes the prompt once and constructs the initial KV cache. The first next-token logits are taken at the last real prompt position. Decode commits each sampled token and reuses cached keys and values when evaluating the next token. The text grammar starts at the first generated byte. Hugging Face logits processors must track generated suffixes per row, replay when needed, and handle or explicitly reject unsupported beam or padding configurations. The custom session begins with one request. The tensor-native batching path can be designed against measured transfer overhead. [Hugging Face caching explanation](https://huggingface.co/docs/transformers/v5.4.0/cache_explanation)

```text
session = backend.start(encode_prompt(prompt))
until token budget or cancellation:
    logits = session.next_logits()
    allowed = reference_mask(parser, vocabulary)
    sample only from viable IDs with usable scores
    if EOS: finish with final validation
    commit token bytes and ID
    stream any newly completed Unicode scalars
if token budget exhausted: validate only if parser is accepting
always close session
```

With temperature τ > 0, before top-k and top-p, a viable token i has probability exp(logitᵢ / τ) divided by the sum over viable tokens. Disallowed tokens have zero mass. Greedy decoding selects a maximum among viable scores. Apply top-k and then top-p inside the masked distribution. Use stable normalization, reject NaN and positive infinity on viable entries, and return an explicit status if no viable entry has a finite score. Seeds control the request sampler within a fixed execution configuration. A token-limit stop can succeed if the parser is accepting and final validation succeeds. Cancellation returns its own status. Streamed text is provisional until the terminal result.

## JSON Schema and Pydantic scope

Phase 4 implements the structural profile and capability report described in [structured outputs](structured-outputs.md). The documented profile governs the supported keywords and explicit post-validation behavior.

Object compilation uses a linear chain indexed by field position and whether a prior field was emitted. Local references point to shared grammar rules. Grammar acceptance establishes the supported structural constraints, and Pydantic model validation runs when the continuation completes. [Pydantic JSON Schema documentation](https://pydantic.dev/docs/validation/latest/concepts/json_schema/)

## Dependency and compatibility plan

| Area | Phase 0 decision |
| --- | --- |
| Python and packaging | Setuptools src layout and PEP 517 build. Python 3.11 is the initial test environment. Add newer versions to the supported matrix after verification. |
| Platforms | Native Windows CPU first, Linux CPU in CI when introduced, WSL2 expected to follow Linux packaging. |
| Core | Standard library only. |
| Development | pytest, Hypothesis, Ruff, mypy and build in the dev extra. |
| Pydantic | Optional v2 extra for validation-mode schema generation and final model validation. |
| Transformers | Optional PyTorch and Transformers 4.x extra. Declare a provisional model-compatible range and tighten it against the real integration matrix. CPU builds are the default target. Select CUDA wheels using PyTorch's platform and compute instructions in a separate environment. |
| Production interface | FastAPI and Prometheus use the optional server extra. OpenTelemetry uses an optional observer and a caller-configured exporter. |
| Deferred | Benchmark competitors and frontend dependencies enter with the research and release milestone. |

Use separate environments for CPU and CUDA measurement. The future reproducible benchmark profile will freeze exact dependency and model/tokenizer revisions. The workspace's existing library versions are observations rather than the tested compatibility matrix. [Setuptools pyproject configuration](https://setuptools.pypa.io/en/latest/userguide/pyproject_config.html) · [PyTorch installation selector](https://pytorch.org/get-started/locally/)
