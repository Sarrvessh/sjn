"""Build a radix-compressed trie for ordinary vocabulary fragments."""

from collections import deque
from dataclasses import dataclass, field

from sjn_grammar.tokenization.vocabulary import Vocabulary


@dataclass(slots=True)
class _BuilderNode:
    children: dict[int, int] = field(default_factory=dict)
    token_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class TrieNode:
    edges: tuple[tuple[bytes, int], ...]
    token_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class TokenTrie:
    nodes: tuple[TrieNode, ...]
    max_length: int

    @classmethod
    def build(cls, vocabulary: Vocabulary) -> "TokenTrie":
        raw = [_BuilderNode()]
        max_length = 0
        for token_id, fragment in enumerate(vocabulary.token_bytes):
            if not fragment:
                continue
            max_length = max(max_length, len(fragment))
            index = 0
            for byte in fragment:
                child = raw[index].children.get(byte)
                if child is None:
                    child = len(raw)
                    raw[index].children[byte] = child
                    raw.append(_BuilderNode())
                index = child
            raw[index].token_ids.append(token_id)

        empty = TrieNode((), ())
        result = [empty]
        pending = deque([(0, 0)])
        while pending:
            source, target = pending.popleft()
            edges = []
            for byte, child in raw[source].children.items():
                label = bytearray((byte,))
                while not raw[child].token_ids and len(raw[child].children) == 1:
                    byte, child = next(iter(raw[child].children.items()))
                    label.append(byte)
                edges.append((bytes(label), len(result)))
                pending.append((child, len(result)))
                result.append(empty)
            result[target] = TrieNode(tuple(edges), tuple(raw[source].token_ids))
        return cls(tuple(result), max_length)
