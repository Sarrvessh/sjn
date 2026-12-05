# SJN Grammar milestones

Each milestone ends with a review of the changes, reproduction commands, actual test results, limitations, engineering concepts, and a small independent exercise. The repository is at the Phase 7 release review gate.

| Phase | Deliverable | Review gate |
| --- | --- | --- |
| 0 · Design and scaffold | Feasibility, architecture, formal semantics, parser ADR, typed contracts, packaging and setup | Build a wheel and sdist. Import the package without runtime extras. Run smoke tests, lint, and strict type checks. |
| 1 · Grammar runtime | Immutable CFG IR, EBNF compiler, static grammar diagnostics, incremental Earley recognition, transactional UTF-8 | Test recursive, ambiguous and nullable grammars. Compare bounded derivations with parser acceptance and prefix checks. Verify failed speculation and resource caps. |
| 2 · Token constraints | Synthetic vocabulary, verified Hugging Face tokenizer adapter, exhaustive mask and EOS handling | Compare mask entries with direct parser transitions. Cover split UTF-8, multiple terminals, reserved IDs, vocabulary holes and tokenizer incompatibility. |
| 3 · Model integration | Deterministic mock, sampler, custom autoregressive backend and Hugging Face logits processor | Test prompt exclusion, logit edge cases, seeded sampling and all stop statuses. Run one pinned small-model CPU smoke test, and record failures if model access or compatibility blocks it. |
| 4 · Structured outputs | JSON Schema and Pydantic compilation, final validation, capability reporting and examples | Verify supported-schema claims and unsupported-keyword errors. Exercise nested extraction, classification, agent and tool payloads, restricted SQL, a DSL and configuration generation. Document that SQL syntax does not establish semantics, authorization or execution safety. |
| 5 · Optimization | Trie traversal, transition memoization, bounded mask cache, packed bitsets and batched device transfer | Compare every optimized mask to the exhaustive oracle. Profile the baseline before changes and measure each optimization independently. |
| 6 · Production interfaces | Streaming, batch isolation, optional FastAPI API, observability and budgets | Verify cancellation, timeout, isolation and structured errors. Exercise SSE, model discovery, compile and validate calls, and the documented OpenAI-compatible subset. |
| 7 · Research and release | Comparative benchmarks, technical report, interactive playground, CI, release and contributor materials | Produce actual benchmark data and reproducible plots. Verify the playground uses runtime traces. Verify Windows and Linux packaging, choose release licensing, and finish security and contribution documentation. |

## Benchmark gate

Start with deterministic grammar and vocabulary microbenchmarks. Sweep vocabulary size, grammar size, nesting depth, output length, and batch size. Before profiling real models, pin model and tokenizer revisions, dependency versions, workload seeds, prompts and decoding configuration. Record hardware, OS, model size, warm-up and repeated trials, and whether accelerator timings are synchronized. Keep model runs separate from mask-only runs.

Export raw records as JSON and CSV. Measure compile time, first-token time, decode token latency, end-to-end latency and throughput. Include P50/P95/P99, transition and mask times, CPU memory, GPU memory when applicable, and cache hits and retained memory. Score syntax, supported schema, Pydantic validation, completion and task-specific semantic accuracy independently. Use differential token decisions to measure false allows and false rejects.

Compare unconstrained Hugging Face, SJN reference and SJN optimized paths. Add XGrammar, Outlines and LM Format Enforcer when the tokenizer and equivalent constraint inputs are supported. Record incompatibilities and separate results where exact equivalence cannot be established. Generate plots from raw result files.

## Phase 7 review exercise

Open the nested extraction rows in the raw model benchmark. Compare the generated text, EOS flag, schema validity, and processor time for the two SJN paths and Outlines. Explain why the lower elapsed time for an incomplete run says nothing about its completion rate. Then pick one incomplete continuation and use the playground to inspect which tokens remain viable.

## Phase 6 review exercise

Use a mock backend that waits on a threading event in its forward call. Set a one-worker limit, let the first request time out, and verify a second request still receives a busy response until the first worker exits. Repeat with a disconnected SSE client and inspect the operation outcomes.

## Phase 5 review exercise

Make a vocabulary with two IDs for the same UTF-8 fragment and a third ID for that fragment's first byte. Draw the compressed trie and predict the mask before and after that first byte. Set the full-mask cache to one entry and alternate those parser states. Verify that eviction changes the cache counters while both masks stay equal to the exhaustive result.

## Phase 4 review exercise

Compile a closed object with an optional string field followed by a required integer field. Write tests for skipping the first field, emitting both, and reversing their order. Then add a positive numeric bound to a Pydantic model and see which validation fields change when the generated integer is zero.

## Phase 3 review exercise

Use `MockBackend` to give an invalid token the highest logit every step. Generate with top-k set to one and verify that a legal token survives. Add a test where the token budget expires one byte before the grammar accepts, then increase it by one and verify the change in result status.

## Phase 0 review exercise

For `root = "[" [a-z]* "]";`, predict which tokens survive after emitting `[` if the vocabulary contains `a`, `a]`, `]`, `]]`, and EOS. Then write three small pytest cases that distinguish an accepting prefix, an extendable nonaccepting prefix, and a rejected speculative transition. Use the planned parser protocol for the test signatures.

## Phase 1 review exercise

Compile `s = "(" s ")" s | "";` and write a test that advances over `"(()"`, forks the parser, and completes each fork with a different valid suffix. Include a rejected suffix and verify that its parser can still consume the original valid suffix. Trace the item that advances an origin waiter when the first matching parenthesis closes.

## Phase 2 review exercise

Compile `s = "[é]" | "[]";` and build a six-slot vocabulary with `b"[\xc3"`, `b"\xa9]"`, `b"[]"`, `b""`, one gap, and EOS. Predict the mask at the start, after the split token, and after completing it. Add a token that matches an initial terminal and then violates the grammar. Verify that the scanner rejects it.
