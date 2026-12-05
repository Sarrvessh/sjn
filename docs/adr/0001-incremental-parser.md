# ADR 0001 — Use incremental Earley recognition

**Status** — Implemented in Phase 1.

**Context.** The parser must support arbitrary user CFGs within limits, including ambiguous, left-recursive, and nullable grammars. The decoding engine needs prefix decisions after every token fragment, rollback for rejected candidates, and an exact acceptance signal for EOS.

| Option | Strengths | Trade-offs for this engine |
| --- | --- | --- |
| Deterministic LL | Simple predictive stack and linear recognition for eligible grammars. | Predictive conflicts and left recursion require rejection or grammar rewriting. |
| Deterministic LR | Linear recognition for eligible grammars. Supports left recursion and works well with generated tables. | Ambiguous or conflicting grammars require rejection or conflict resolution. Prefix viability with reductions and EOF needs careful handling. |
| Direct pushdown-automaton simulation | CFG-equivalent with nondeterminism. A deterministic stack can be compact for eligible grammars. | General simulation must share equivalent configurations and prevent unbounded epsilon expansion. Left recursion can grow naive stacks without consuming input. |
| Earley recognition | General CFG recognition with indexed chart items, natural incremental columns, explicit completion. | Chart retention and completion joins can be expensive. Nullable bookkeeping and viable-prefix tests need dedicated tests. |

**Decision.** Use Earley recognition with a closed column per scalar, deduplicated items, and stable origin references. Precomputed nullability advances waiters over zero-width children independent of insertion order. Consuming completions use the origin column's waiter index. A speculative byte append builds temporary columns and carries its own pending UTF-8 bytes. This keeps recognition separate from tokenization and supports differential testing against independent language recognizers.

**Complexity.** For fixed grammar and n consumed scalars, Earley recognition has O(n³) worst-case time and O(n²) chart storage. Earley's published sharper bounds apply to his algorithm under the corresponding grammar conditions. They are historical context for benchmark design. No sharper bound is assumed for the first implementation. With D distinct dotted production positions, the chart stores up to O(D(n+1)²) items because each column can hold every origin and dot combination. Completion joins dominate work on ambiguous inputs. Limit chart items and closure operations, and report any exhaustion separately from a rejection. [Earley, 1970](https://disi.unitn.it/~bernardi/Courses/CompLing/Papers/earley70.pdf)

**Revisit when.** Profile the reference implementation before adding a specialized fast path. Revisit if known deterministic schemas dominate measured workloads and a second recognizer can be tested for byte-prefix equivalence with Earley.
