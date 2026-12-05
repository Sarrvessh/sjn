"""Contract compilation and ordered, immutable source representation."""

import hashlib
import json

from fastapi import HTTPException

from sjn_grammar import GrammarEngine, ResourceLimitError


def source(fmt, definition):
    if fmt == "ebnf" and isinstance(definition, str):
        raw = definition
    elif fmt == "json_schema" and isinstance(definition, dict):
        raw = json.dumps(
            definition, ensure_ascii=True, separators=(",", ":"), allow_nan=False
        )
    else:
        raise HTTPException(422, "Definition must match its format")
    if len(raw.encode()) > 32768:
        raise HTTPException(413, "Contract exceeds 32 KiB")
    return raw


def compile_contract(fmt, raw):
    try:
        if fmt == "ebnf":
            return GrammarEngine.from_ebnf(raw)
        return GrammarEngine.from_json_schema(json.loads(raw))
    except (ValueError, RecursionError, ResourceLimitError) as exc:
        raise HTTPException(
            422, {"code": "unsupported_schema", "message": str(exc)[:500]}
        ) from None


def hash_source(fmt, raw):
    return hashlib.sha256((fmt + "\0" + raw).encode()).hexdigest()
