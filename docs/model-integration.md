# Autoregressive model integration

Phase 3 adds a dependency-free sampling loop and mock backend. The optional Transformers integration adds a PyTorch backend and a callable for Hugging Face LogitsProcessorList. Both paths use the exhaustive token scanner.

## Custom inference loop

~~~text
open an independent parser and seeded RNG
while the request has token budget:
    check cancellation
    build the grammar mask from the current parser
    if no token is allowed: return no_valid_tokens
    initialize the model session on the first step
    obtain next-token logits from the session
    check cancellation and sample from allowed finite scores
    if EOS: emit its event and finish
    commit bytes to the parser and ID to the model session
    emit completed UTF-8 text and timing
finish successfully at the budget only if the parser accepts
close the model session on every exit
~~~

**Prefill** sends the full encoded prompt through the model and retains the resulting keys and values. The last position supplies logits for the first continuation token. **Decode** sends one newly committed ID with the stored KV cache and a full-length attention mask. Each request owns its cache, grammar state, byte decoder, and RNG. The reference backend keeps one active sequence per session and moves the last logit row to CPU for the Python sampler. Tensor-native sampling and custom-loop model batching are later work. [Transformers cache documentation](https://huggingface.co/docs/transformers/v4.45.2/en/kv_cache)

Stream events can have an empty text delta for a partial UTF-8 scalar or EOS. The terminal result carries the text, the continuation IDs excluding EOS, and token events including any EOS. Cancellation is cooperative between mask scans and model calls. Closing a stream releases its session. The first step's forward timing includes prompt encoding and session setup. Later timings cover the decode forward and score extraction.

## Sampling and probability

The grammar removes disallowed IDs before sampling. With temperature T > 0, the weight for an allowed finite score s is exp((s − max_allowed_score) / T). Nucleus sampling keeps the shortest descending prefix whose cumulative weight reaches the chosen fraction of total weight after any top-k filtering. A request seed initializes a private Python RNG. Temperature zero uses greedy selection, with ties broken by ascending token ID.

An allowed NaN or positive infinity yields invalid_logits. Negative infinity has zero mass. If all candidates are blocked or have zero mass, generation returns no_valid_tokens. Parser budget exceptions map to resource_limit_reached. Incomplete token-limit output remains available as provisional text. Backend exceptions such as missing KV-cache output propagate to the caller. Selection takes O(V) time over V logits, plus O(A log A) when ordering A finite allowed scores for top-k or top-p. Score and mask storage are linear in vocabulary width.

## Hugging Face generation

Configure GrammarLogitsProcessor with the grammar, tokenizer adapter, prompt width, batch size, and any pad token. Set the prompt width to the entire rectangular input width, including left padding. Set a common pad token for finished rows in batched runs.

The processor slices out generated IDs, replays revised histories when necessary, and checks EOS acceptance. It preserves independent parser states across rows and applies one boolean tensor mask to the logits. Disallowed scores become negative infinity. After EOS, a finished row accepts its pad ID while peers continue. Use a dedicated processor per active batch. Beam and multiple return sequence expansion, right-padded decoder-only batches, and finished-row compaction are outside the initial contract. When Hugging Face stops at its token budget, validate the final continuation text before treating it as a successful structured result. Later logit processors must preserve already masked IDs. [Transformers LogitsProcessor documentation](https://huggingface.co/docs/transformers/v4.45.2/en/internal/generation_utils)

## Run the pinned CPU integration

Use a compatible PyTorch CPU build and install the Transformers and development extras. The no-download suite uses a deterministic mock and, with the extra installed, a tiny randomly initialized GPT-2 model. The test checks that each cached decode call receives one token and a prior cache. Download the optional snapshot separately to exercise an open-weight model.

~~~python
from huggingface_hub import snapshot_download

snapshot_download(
    "Qwen/Qwen2.5-0.5B-Instruct",
    revision="7ae557604adf67be50417f59c2c2f167def9a775",
    allow_patterns=[
        "config.json",
        "generation_config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
    ],
    local_dir="build/phase3-qwen-model",
)
~~~

Point SJN_QWEN_MODEL_DIR at the snapshot. Then run the test with no network access required. [Pinned Qwen snapshot](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775)

~~~powershell
$env:SJN_QWEN_MODEL_DIR = (Resolve-Path build/phase3-qwen-model).Path
python -m pytest -s tests/integration/test_huggingface_tokenizer.py -k qwen_model
~~~

~~~bash
export SJN_QWEN_MODEL_DIR="$PWD/build/phase3-qwen-model"
python -m pytest -s tests/integration/test_huggingface_tokenizer.py -k qwen_model
~~~
