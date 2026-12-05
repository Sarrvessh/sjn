"""Static playground assets and an explicit unconstrained debug run."""

from codecs import getincrementaldecoder
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from importlib.resources import files
from random import Random

from fastapi import Response

from sjn_grammar import (
    Backend,
    GenerationOptions,
    GrammarEngine,
    NoValidTokensError,
    ResourceLimitError,
)
from sjn_grammar.decoding.sampler import sample_token
from sjn_grammar.server.errors import APIError

ASSETS = {
    "index.html": "text/html",
    "app.js": "text/javascript",
    "styles.css": "text/css",
}


def asset(name: str) -> Response:
    if name not in ASSETS:
        raise APIError(404, "not_found", "Playground asset was not found.")
    data = files("sjn_grammar").joinpath("playground", name).read_bytes()
    return Response(
        data,
        media_type=ASSETS[name],
        headers={
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


def compare(
    engine: GrammarEngine,
    backend: Backend,
    prompt: str,
    options: GenerationOptions,
    cancel: Callable[[], bool],
) -> dict[str, object]:
    tokenizer = backend.tokenizer
    vocabulary = tokenizer.vocabulary
    unrestricted = (True,) * len(vocabulary.token_bytes)
    rng = Random(options.seed)
    decoder = getincrementaldecoder("utf-8")("replace")
    pieces = []
    count = 0
    stopped = False
    if options.max_new_tokens and not cancel():
        with closing(backend.start(tokenizer.encode_prompt(prompt))) as session:
            for _ in range(options.max_new_tokens):
                if cancel():
                    break
                logits = session.next_logits()
                if cancel():
                    break
                try:
                    token = sample_token(logits, unrestricted, options, rng)
                except NoValidTokensError as error:
                    raise APIError(
                        422, "no_valid_tokens", "The model has no finite score."
                    ) from error
                count += 1
                if token in vocabulary.eos_ids:
                    stopped = True
                    break
                fragment = vocabulary.token_bytes[token]
                if fragment:
                    pieces.append(decoder.decode(fragment))
                session.append(token)
    text = "".join(pieces) + decoder.decode(b"", final=True)
    try:
        validation = engine.validate(text)
    except ResourceLimitError as error:
        raise APIError(422, "resource_limit", str(error)) from error
    return {
        "text": text,
        "status": "eos" if stopped else "token_limit_reached",
        "tokens": count,
        "validation": asdict(validation),
    }
