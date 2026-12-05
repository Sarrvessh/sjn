# Token-mask optimization

Use one reusable optimizer for a compiled grammar and immutable vocabulary. The default engine path remains the exhaustive scanner. Selecting an optimizer enables the radix trie, bounded caches, and packed masks in generation and the Hugging Face logits processor.

```python
from sjn_grammar import GrammarEngine, MaskCacheConfig, SyntheticTokenizer, Vocabulary

engine = GrammarEngine.from_ebnf('s = "yes" | "no";')
tokenizer = SyntheticTokenizer(
    Vocabulary((b"yes", b"no", b"maybe", None), frozenset({3}))
)
optimizer = engine.mask_optimizer(tokenizer, cache=MaskCacheConfig())
parser = engine.new_parser()

assert optimizer.packed_mask(parser).data == b"\x03"
assert engine.allowed_tokens(parser, tokenizer, optimizer=optimizer) == {0, 1}
```

Pass the same optimizer as `optimizer=optimizer` to generation, streaming, or `GrammarLogitsProcessor`. A grammar or vocabulary mismatch raises an error. Set either cache's byte or entry limit to zero to disable it. An optimizer may be shared across requests with independent parser states. Cache keys retain exact generated prefixes while resident. Scope optimizers to the desired request or trust boundary.

## Radix trie and UTF-8 transactions

```text
build a byte trie of nonempty ordinary fragments
compress unary paths that do not end a token
walk from the current parser state
    advance once per visited edge
    prune invalid subtrees
    check pending UTF-8 at token endpoints
    add decoded token IDs and accepting EOS IDs
pack the selected IDs
```

The trie shares Earley work for token fragments with common prefixes. It preserves every ID when several vocabulary entries have the same bytes. Inside the trie, each path represents one speculative append. A split UTF-8 scalar's grammar viability is checked at a token endpoint without charging that check to descendant paths. This preserves the work accounting of a full-token reference transition.

If an overlong token exists or a trial hits a resource limit, the reference scanner decides the result. Its validation order matters when a token contains a malformed UTF-8 suffix: the exhaustive scanner rejects the invalid bytes before charging grammar work for the earlier portion. Failed mask construction never advances the live state.

Construction takes O(B) time and peak space for B vocabulary bytes plus token IDs. For a mask, the trie visits reachable edges and spends the sum of their parser transition and clone costs. The worst case may visit nearly every edge. Trie construction and the current clone's O(n) chart index copy still matter for working sets with little shared-prefix pruning.

## Caches and encodings

Transition memoization stores a decision per exact parser state and trie node. A stored rejection prunes a subtree. A stored leaf can contribute a token without replay. An accepted interior edge can still need replay to supply the parser state for its children. Mask caching stores a whole packed result and skips traversal on a hit.

The cache scope binds grammar identity and vocabulary identity. The key contains the exact committed bytes, parser limits, and work and item counters. Counters distinguish equivalent byte prefixes reached through different UTF-8 chunk boundaries. Cache entries never hold parser charts. Both caches use least-recently-used eviction with an entry bound and an accounted-byte bound. Byte accounting charges shared key objects per entry and excludes mapping overhead. The entry bound also limits that overhead.

Packed masks use one low-order-first bit per ID and zero padding bits in the final byte. Construction uses O(V/8 + A) work for V output slots and A allowed IDs. The Python sampler iterates set bits to avoid expanding an optimized mask. The Hugging Face adapter packs rows into one host buffer, transfers it once, and unpacks with tensor bit operations on the score device. The final masked logits and boolean tensor still use dense device storage. [PyTorch buffer API](https://docs.pytorch.org/docs/stable/generated/torch.frombuffer.html) · [PyTorch bitwise shift](https://docs.pytorch.org/docs/stable/generated/torch.bitwise_right_shift.html)

## Reproduce the benchmark

```shell
python benchmarks/mask_benchmark.py --repeat 9 --warmup 2 --seed 505 --output build/phase5-benchmark
```

The runner tests three synthetic vocabularies and rotates through three parser prefixes per workload. It verifies each timed mask against the exhaustive result outside the measured interval. Trie setup is reported separately. Transition-cache and mask-cache variants have independent settings and reuse the same prefix set after warm-up. The PyTorch experiment measures conversion from prepared masks, checks each output tensor, and uses one CPU thread. Set `--skip-tensor` for a core-only run. A CUDA run requires a compatible CUDA build.

The Phase 4 profiling run averaged 53.523 ms per scan over five scans of a 4,096-entry shared-prefix workload before implementation. Its cProfile run recorded 4,096 clones and 8,192 chart closures in one scan. Those warm-up measurements used a separate fixture from the Phase 5 ablations.

## Measured CPU results

Median mask-construction latency in milliseconds. Each cell uses 27 recorded calls after six warm-up calls. Cache columns are warm and repeatedly use the same three prefixes.

| Synthetic workload | Vocabulary | Exhaustive | Trie dense | Transition cache dense | Trie packed | Full mask cache packed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sparse literal | 4,096 | 32.743 | 0.172 | 0.037 | 0.162 | 0.0022 |
| Nested JSON | 16,384 | 353.498 | 0.521 | 0.175 | 0.499 | 0.0086 |
| Dense identifier | 1,024 | 962.918 | 726.565 | 36.660 | 731.010 | 0.0055 |

Trie setup ranged from 17 to 452 ms across runs. Shared invalid prefixes dominate the sparse and nested fixtures. The dense fixture allows most tokens, so it exercises much more of the trie. Full-mask caches had 30 hits and three misses per workload including warm-up, and retained 1,410 to 7,165 accounted bytes. At width 16,384, the Python dense tuple occupied 131,112 bytes and one packed mask occupied 2,129 bytes, including the packed object's bytes payload.

With eight rows and 16,384 IDs per row, median CPU tensor conversion took 18.516 ms for the dense batch, 2.664 ms for individual packed rows, and 1.416 ms for the packed batch. These measurements cover mask construction or CPU tensor conversion in isolation. The run used no real-model forward passes and measured no CUDA transfers.

[Raw CPU measurements (JSON)](../benchmarks/reports/phase5-cpu.json) · [Raw CPU measurements (CSV)](../benchmarks/reports/phase5-cpu.csv)
