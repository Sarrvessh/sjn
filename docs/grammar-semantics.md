# Formal grammar semantics

## Grammar and language

A grammar is a tuple (N, Σ, P, S). N contains named nonterminals, Σ contains Unicode scalar values, P contains productions A → α where A is in N and α is a finite sequence of terminals and nonterminals, and S is the start rule. A terminal symbol in the IR matches one scalar and may represent a set of scalars using sorted, disjoint inclusive intervals. The empty sequence ε consumes zero scalars. A string belongs to the language when S can derive it in finitely many steps.

Recognition is case-sensitive and preserves Unicode code points exactly. Surrogate code points and malformed UTF-8 bytes are invalid. UTF-8 encoding defines the byte language accepted at the parser boundary. For bytes p, a prefix is viable exactly when some finite byte suffix q makes pq a member of that language. A complete prefix is viable with q empty. Completeness can coexist with the ability to consume more bytes.

## EBNF dialect

```ebnf
rule         = identifier "=" alternatives ";" ;
alternatives = sequence ("|" sequence)* ;
sequence     = element* ;
element      = atom ("?" | "*" | "+")? ;
atom         = identifier | literal | class | "(" alternatives ")" ;
```

- An identifier uses ASCII letters or underscore at the start, then ASCII letters, digits or underscore. The first rule is the default start rule. The caller may select another rule explicitly.
- Literals use double quotes. Classes use brackets and inclusive ranges such as `[a-z0-9]`. Leading `^` complements a class over Unicode scalars. Empty class denotations and reversed ranges are errors. Treat `-`, `]` and `^` as literals when escaped in a class.
- Escapes are `\\`, `\"`, `\n`, `\r`, `\t`, `\uXXXX`, and `\UXXXXXXXX`. Class literals additionally allow `\-`, `\]` and `\^`. Fixed-width hex escapes must denote individual scalars.
- Juxtaposition forms a sequence. Parentheses group expressions. Postfix operators apply to the preceding atom. An empty alternative or `""` denotes ε. ASCII space, tab, LF and CR outside terminals are ignored. Generated whitespace must be specified inside terminals.
- Counted repeats, semantic predicates, lookaround, imports, and implicit token skipping lie outside the first dialect. Diagnostics should identify unsupported syntax and source location.

## Normalization and validation

```text
parse rules with balanced group and terminal delimiters
resolve the start rule and all references
lower groups and operators into fresh internal rules
compute productive and nullable rules to a fixed point
walk nonterminal references from the start rule for reachability
reject undefined references, unreachable rules and nonproductive rules
freeze productions, terminal interval sets and rule indexes
```

A quoted multi-scalar literal becomes a sequence of scalar terminals. Alternatives become multiple productions. For an atom X, lower `X?` to R → ε | X and `X*` to R → ε | X R. Lower `X+` to X R inline, using the same repetition rule. Helpers use internal IDs distinct from user rules. This avoids distributing every nested alternative over surrounding sequences. Nullable repetition can produce infinitely many derivations for one string. Earley item deduplication still reaches a finite closure at each position. Productivity requires some finite terminal derivation, which may be ε. Recursion is valid when productive. An empty-language start rule and any other nonproductive rule are errors under the initial strict policy.

Let G be normalized grammar size, measured as productions plus symbol occurrences and stored class intervals. Productivity and nullability each use reverse occurrence indexes and outstanding-symbol counters, taking O(G) time and auxiliary storage. Graph reachability takes O(G) time. Interval merging costs O(r log r) for a class with r source ranges.

## Incremental Earley recognition

An item (rule ID, dot, origin) records which production is in progress, where its unconsumed suffix starts, and which column began the production. The current column index records how many Unicode scalars have been consumed. Historical columns support lookups for completion. An augmented rule S′ → S anchors acceptance.

```text
initialize column 0 with (S′ → • S, origin 0)
close(column):
    process each distinct inserted item on an agenda
    predict alternatives if the dot precedes a nonterminal
    advance origin waiters on completion across columns
    advance a waiter immediately when its next nonterminal is nullable
    stop when no new items remain or the work limit is reached
for each decoded scalar:
    scan all matching terminal items into a new column
    close the new column
accept if the final column contains (S′ → S •, origin 0)
```

A closed chart with an accepting item is viable. A closed chart that can scan at least one scalar is also viable because all grammar symbols are productive and every predicted item has a reachable chain of waiting callers. The compiler computes nullability once. Advancing any waiter over a known nullable symbol makes zero-width completion independent of agenda order. Consuming completions look up indexed waiters in the item's origin column, including columns created earlier in the same trial. A failed speculative transition discards trial columns and any pending UTF-8 state. Clones copy the chart index and share immutable closed columns. A viable prefix may correspond to many derivations. The recognizer stores no parse trees.

The UTF-8 layer emits completed scalars and retains up to three pending bytes. For a partial scalar, derive the interval of possible legal scalars from the existing leading and continuation bytes, enforcing canonical UTF-8 ranges. The prefix survives only when this interval intersects an expected terminal class from the closed chart. A complete grammar parse followed by a partial scalar without an available terminal is invalid. Checking UTF-8 well-formedness alone would accept some dead prefixes.

## Runtime limits and cost

For a fixed grammar, Earley recognition uses O(n³) worst-case time and O(n²) chart space over n scalars. Each scanner check takes O(log r) time for a terminal with r intervals. A clone costs O(n) time and references. A speculative append shares the existing chart index and allocates only its trial columns and UTF-8 decoded chunk.

`GrammarLimits` caps source bytes, group depth, normalized grammar units, input bytes including pending UTF-8, chart items, and parser work. The chart-item limit counts distinct items introduced over the active parse. Parser work counts enqueue attempts, scanner checks, and partial-scalar checks, so byte-by-byte calls may spend more work than whole-chunk calls. Failed or speculative calls leave the live counters unchanged. `ResourceLimitError` reports budget exhaustion separately from a false prefix decision.

## Worked example

```ebnf
start = "(" start ")" | [α-ω]+ | "" ;
```

- The empty byte stream is complete via ε. It can also accept an opening parenthesis or a Greek letter.
- After `(`, the prefix is incomplete. The inner nullable rule also makes `)` a legal next scalar.
- The bytes for α are `CE B1`. After `( CE`, where the latter is a raw byte, the prefix stays viable because some completions of CE lie in the class. EOS remains blocked.
- Adding `B1 29` completes `(α)` in one speculative token transition even though that token crosses a UTF-8 boundary and includes a delimiter.
- A lone `F0` after `(` is UTF-8-incomplete and grammar-invalid because all scalar completions of F0 are above the grammar's expected range. If speculation fails, the parser still reflects just `(`.
