"""Run nine constrained-output examples with deterministic mock scores."""

import argparse
import json

from sjn_grammar import GrammarEngine, SyntheticTokenizer, Vocabulary
from sjn_grammar.backends import MockBackend


def closed_object(
    properties: dict[str, object], *, required: list[str] | None = None
) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties) if required is None else required,
        "additionalProperties": False,
    }


def show(label: str, engine: GrammarEngine, prompt: str, output: str) -> None:
    raw = output.encode()
    boundary = len(raw) // 2
    parts = (raw[:boundary], raw[boundary:]) if boundary else (raw,)
    eos = len(parts) + 1
    vocabulary = Vocabulary((b"\xff", *parts, None), frozenset({eos}))

    def scores(_prompt: tuple[int, ...], generated: tuple[int, ...]) -> list[float]:
        logits = [0.0] * (eos + 1)
        logits[0] = 100.0
        logits[min(len(generated) + 1, eos)] = 10.0
        return logits

    tokenizer = SyntheticTokenizer(vocabulary)
    result = engine.generate(backend=MockBackend(tokenizer, scores), prompt=prompt)
    if result.status != "completed" or result.text != output:
        raise RuntimeError(f"{label} ended with {result.status}: {result.validation}")
    print(f"{label}: {result.text}")


def show_json(
    label: str, schema: dict[str, object], prompt: str, output: object
) -> None:
    engine = GrammarEngine.from_json_schema(schema)
    show(label, engine, prompt, json.dumps(output, separators=(",", ":")))


def pydantic_example() -> None:
    from pydantic import BaseModel, Field

    class Product(BaseModel):
        name: str
        price: float = Field(gt=0)
        in_stock: bool
        tags: list[str]

    engine = GrammarEngine.from_pydantic(Product)
    show(
        "Pydantic product",
        engine,
        "Extract Tea. Price 2.5. In stock. Herbal.",
        '{"name":"Tea","price":2.5,"in_stock":true,"tags":["herbal"]}',
    )


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--pydantic", action="store_true", help="include the Pydantic example"
    )
    options = cli.parse_args()
    show_json(
        "Information extraction",
        closed_object({"name": {"type": "string"}, "years": {"type": "integer"}}),
        "Mira has worked as a Python engineer for four years.",
        {"name": "Mira", "years": 4},
    )
    show_json(
        "Structured agent response",
        closed_object({
            "status": {"enum": ["answered", "needs_input"]},
            "message": {"type": "string"},
        }),
        "A request arrived with no destination. Report what is needed.",
        {"status": "needs_input", "message": "Provide a destination."},
    )
    show_json(
        "Tool call",
        closed_object({
            "name": {"const": "lookup_city"},
            "arguments": closed_object({"city": {"type": "string"}}),
        }),
        "Look up Chennai.",
        {"name": "lookup_city", "arguments": {"city": "Chennai"}},
    )
    show_json(
        "Nested document extraction",
        closed_object({
            "invoice": {"type": "string"},
            "lines": {
                "type": "array",
                "minItems": 1,
                "items": closed_object({
                    "item": {"type": "string"},
                    "quantity": {"type": "integer"},
                }),
            },
        }),
        "INV-9 lists two filters.",
        {"invoice": "INV-9", "lines": [{"item": "filter", "quantity": 2}]},
    )
    show_json(
        "Classification", {"enum": ["positive", "negative"]},
        "Classify: this was wonderful.", "positive",
    )
    show_json(
        "Configuration",
        closed_object({
            "log_level": {"enum": ["info", "warning"]},
            "features": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        }),
        "Use warning logs and enable metrics.",
        {"log_level": "warning", "features": ["metrics"]},
    )
    show(
        "Restricted SQL",
        GrammarEngine.from_ebnf(
            's = "SELECT " ("id" | "name") " FROM products LIMIT " [1-9] ";";'
        ),
        "Show at most five product names.",
        "SELECT name FROM products LIMIT 5;",
    )
    show(
        "Domain-specific language",
        GrammarEngine.from_ebnf('s = "route " ("east" | "west") " priority " [1-3];'),
        "Route west at priority two.",
        "route west priority 2",
    )
    if options.pydantic:
        pydantic_example()


if __name__ == "__main__":
    main()
