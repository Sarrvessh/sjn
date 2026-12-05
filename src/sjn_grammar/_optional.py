"""Lazy imports for the optional Transformers integration."""

from importlib import import_module
from types import ModuleType


def require_model_package(name: str) -> ModuleType:
    try:
        return import_module(name)
    except ImportError as error:
        raise ImportError(
            f"Install sjn-grammar[transformers] to use the {name} integration."
        ) from error
