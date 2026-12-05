"""Optional ASGI server for local constrained generation."""

from collections.abc import Mapping
from typing import TYPE_CHECKING

from sjn_grammar.contracts import Backend
from sjn_grammar.server.config import ServerConfig
from sjn_grammar.telemetry import Observer

if TYPE_CHECKING:
    from fastapi import FastAPI


def create_app(
    models: Mapping[str, Backend],
    *,
    config: ServerConfig | None = None,
    observer: Observer | None = None,
) -> "FastAPI":
    """Build an app serving the supplied backends under fixed model IDs."""
    try:
        from sjn_grammar.server.app import build_app
    except ImportError as error:
        raise ImportError(
            "Install sjn-grammar[server] to serve the HTTP API."
        ) from error
    return build_app(models, config or ServerConfig(), observer)


__all__ = ["ServerConfig", "create_app"]
