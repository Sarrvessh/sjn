from itertools import product

from sjn_grammar import GrammarEngine


def test_finite_language_accepted_words_and_all_single_byte_extensions() -> None:
    engine = GrammarEngine.from_ebnf('s = ("a" | "é") ("x" | "") [0-1]? | "🚀";')
    language = {
        (head + middle + tail).encode()
        for head, middle, tail in product(("a", "é"), ("x", ""), ("0", "1", ""))
    } | {"🚀".encode()}
    prefixes = {word[:length] for word in language for length in range(len(word) + 1)}
    for prefix in sorted(prefixes):
        parser = engine.new_parser()
        assert parser.advance(prefix), prefix
        assert parser.is_complete() == (prefix in language), prefix
        for byte in range(256):
            suffix = bytes((byte,))
            expected = prefix + suffix in prefixes
            assert parser.can_accept(suffix) == expected, (prefix, suffix)
            fork = parser.clone()
            assert fork.advance(suffix) == expected, (prefix, suffix)
            if expected:
                assert fork.is_complete() == (prefix + suffix in language)
            else:
                assert fork.is_complete() == parser.is_complete()


def test_recursive_ambiguous_language_against_balance_oracle() -> None:
    engine = GrammarEngine.from_ebnf('s = s s | "(" s ")" | "";')
    for length in range(8):
        for symbols in product("()", repeat=length):
            balance = 0
            viable = True
            for symbol in symbols:
                balance += 1 if symbol == "(" else -1
                viable = viable and balance >= 0
            parser = engine.new_parser()
            assert parser.advance("".join(symbols).encode()) == viable, symbols
            if viable:
                assert parser.is_complete() == (balance == 0), symbols
