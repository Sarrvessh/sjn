"""Compile a closed structural JSON Schema subset to the existing CFG runtime."""

import json
import math
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NoReturn
from urllib.parse import unquote

from sjn_grammar.config import GrammarLimits
from sjn_grammar.contracts import ValidationIssue
from sjn_grammar.exceptions import (
    GrammarValidationError,
    ResourceLimitError,
    SchemaCompilationError,
)
from sjn_grammar.grammar import Grammar, compile_ebnf
from sjn_grammar.schema.capabilities import SchemaCapabilities

_Path = tuple[str | int, ...]
_Schema = Mapping[str, Any]
_DIALECT = "https://json-schema.org/draft/2020-12/schema"
_ANNOTATIONS = {
    "title",
    "description",
    "default",
    "examples",
    "$comment",
    "deprecated",
    "readOnly",
    "writeOnly",
}
_DEFERRED = {
    "string": {"pattern", "format"},
    "number": {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
    },
    "integer": {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
    },
}
_FIELDS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items", "minItems", "maxItems"},
    "string": {"minLength", "maxLength"},
    "integer": set(),
    "number": set(),
    "boolean": set(),
    "null": set(),
}
_LEAF_RULES = {
    "jws": r"[ \t\n\r]*",
    "jint": r'"-"? ("0" | [1-9] [0-9]*)',
    "jhex": "[a-fA-F0-9]",
    "jbmp": "[0-9a-cA-Ce-fE-F] jhex jhex jhex | [dD] [0-7] jhex jhex",
    "jpair": r'[dD] [89aAbB] jhex jhex "\\u" [dD] [c-fC-F] jhex jhex',
    "jchar": r'[^"\\\u0000-\u001F] | "\\" (["\\/bfnrt] | "u" (jbmp | jpair))',
}


@dataclass(frozen=True, slots=True)
class CompiledSchema:
    grammar: Grammar
    capabilities: SchemaCapabilities


def compile_json_schema(
    schema: Mapping[str, object],
    limits: GrammarLimits,
    *,
    pydantic: bool = False,
) -> CompiledSchema:
    """Return an immutable grammar and its capability report."""
    if not isinstance(schema, Mapping):
        _error("expected a schema object", ())
    if len(schema) > limits.max_source_bytes:
        raise ResourceLimitError("schema bytes", limits.max_source_bytes)
    root = dict(schema)
    _check_document(root, limits)
    return _Compiler(root, limits, pydantic=pydantic).compile()


def _error(message: str, path: _Path) -> NoReturn:
    raise SchemaCompilationError(message, path)


def _quoted(text: str) -> str:
    escaped = []
    for char in text:
        if char in ('"', "\\"):
            escaped.append("\\" + char)
        elif ord(char) < 32:
            escaped.append(f"\\u{ord(char):04x}")
        else:
            escaped.append(char)
    return '"' + "".join(escaped) + '"'


def _check_document(root: dict[str, object], limits: GrammarLimits) -> None:
    """Bound and validate JSON-shaped input, including annotation and literal data."""
    pending: list[tuple[object, _Path]] = [(root, ())]
    size = 0
    while pending:
        value, path = pending.pop()
        if len(path) > limits.max_schema_depth:
            raise ResourceLimitError("schema depth", limits.max_schema_depth)
        if isinstance(value, (dict, list)):
            size += 2 + max(0, len(value) - 1)
            if isinstance(value, dict):
                size += len(value)  # One colon per property.
            if size > limits.max_source_bytes:
                raise ResourceLimitError("schema bytes", limits.max_source_bytes)
            if isinstance(value, dict):
                for key, child in value.items():
                    if not isinstance(key, str):
                        _error("JSON object keys must be strings", path)
                    size += _json_size(key, (*path, key), limits)
                    pending.append((child, (*path, key)))
            else:
                pending.extend((child, (*path, i)) for i, child in enumerate(value))
        else:
            size += _json_size(value, path, limits)
        if size > limits.max_source_bytes:
            raise ResourceLimitError("schema bytes", limits.max_source_bytes)


def _json_size(value: object, path: _Path, limits: GrammarLimits) -> int:
    if value is not None and not isinstance(value, (str, bool, int, float)):
        _error("expected a JSON primitive, array, or object", path)
    if isinstance(value, str) and len(value) > limits.max_source_bytes:
        raise ResourceLimitError("schema bytes", limits.max_source_bytes)
    try:
        return len(
            json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        )
    except (TypeError, ValueError) as error:
        raise SchemaCompilationError("expected a finite JSON value", path) from error


class _Compiler:
    def __init__(self, root: _Schema, limits: GrammarLimits, *, pydantic: bool) -> None:
        self.root = root
        self.limits = limits
        self.pydantic = pydantic
        self.pending: deque[tuple[str, object, _Path]] = deque()
        self.named_refs: dict[_Path, str] = {(): "value"}
        self.next_id = 0
        self.lines: list[str] = []
        self.source_bytes = 0
        self.leaves: set[str] = set()
        self.restrictions: list[ValidationIssue] = []
        self.deferred: list[ValidationIssue] = []

    def compile(self) -> CompiledSchema:
        self._emit("root", "jws value jws")
        self._leaf("jws")
        self.pending.append(("value", self.root, ()))
        while self.pending:
            rule, schema, path = self.pending.popleft()
            self._emit(rule, self._expression(schema, path))
        try:
            grammar = compile_ebnf("\n".join(self.lines), limits=self.limits)
        except GrammarValidationError as error:
            raise SchemaCompilationError(
                "schema contains a recursive branch with no finite JSON derivation"
            ) from error
        capabilities = SchemaCapabilities(
            "pydantic" if self.pydantic else "json_schema",
            tuple(self.restrictions),
            tuple(self.deferred),
        )
        return CompiledSchema(grammar, capabilities)

    def _expression(self, schema: object, path: _Path) -> str:
        if not isinstance(schema, dict):
            _error("expected a schema object, boolean schemas are unsupported", path)
        assertions = set(schema) - _ANNOTATIONS
        if not path:
            if "$schema" in schema and schema["$schema"] != _DIALECT:
                _error("only the Draft 2020-12 dialect is supported", ("$schema",))
            if "$defs" in schema and not isinstance(schema["$defs"], dict):
                _error("expected an object", ("$defs",))
            assertions -= {"$schema", "$defs"}

        if "$ref" in assertions:
            self._keywords(assertions, {"$ref"}, path)
            return self._reference(schema["$ref"], (*path, "$ref"))
        if "anyOf" in assertions:
            self._keywords(assertions, {"anyOf"}, path)
            alternatives = schema["anyOf"]
            if not isinstance(alternatives, list) or not alternatives:
                _error("expected a nonempty list of schemas", (*path, "anyOf"))
            return " | ".join(
                self._node(child, (*path, "anyOf", i))
                for i, child in enumerate(alternatives)
            )
        kind = schema.get("type")
        if "type" in assertions and (not isinstance(kind, str) or kind not in _FIELDS):
            _error("expected one supported explicit type", (*path, "type"))
        if "const" in assertions or "enum" in assertions:
            return self._literals(schema, assertions, path)
        if not isinstance(kind, str):
            self._keywords(assertions, set(), path)
            _error("expected type, const, enum, anyOf or a local reference", path)

        deferred = _DEFERRED.get(kind, set()) if self.pydantic else set()
        self._keywords(assertions, {"type"} | _FIELDS[kind] | deferred, path)
        for keyword in sorted(assertions & deferred):
            keyword_path = (*path, keyword)
            value = schema[keyword]
            if kind == "string":
                if not isinstance(value, str):
                    _error("expected a string value", keyword_path)
            elif type(value) not in (int, float):
                _error("expected a numeric value", keyword_path)
            elif keyword == "multipleOf" and value <= 0:
                _error("multipleOf must be positive", keyword_path)
            self.deferred.append(
                ValidationIssue(
                    "post_validation",
                    "Requires Pydantic model validation",
                    keyword_path,
                )
            )
        if kind == "object":
            return self._object(schema, path)
        if kind == "array":
            return self._array(schema, path)
        if kind == "string":
            return self._string(schema, path)
        if kind == "boolean":
            return '"true" | "false"'
        if kind == "null":
            return '"null"'
        integer = self._leaf("jint")
        if kind == "integer":
            return integer
        return r'jint ("." [0-9]+)? ([eE] [+\-]? [0-9]+)?'

    def _literals(self, schema: _Schema, assertions: set[str], path: _Path) -> str:
        self._keywords(assertions, {"type", "enum", "const"}, path)
        values = schema.get("enum", [schema.get("const")])
        if not isinstance(values, list) or not values:
            _error("expected a nonempty list of JSON values", (*path, "enum"))
        if "const" in schema and "enum" in schema:
            _error("combining enum and const is unsupported", (*path, "const"))
        kind = schema.get("type")
        try:
            selected = [
                self._literal(value)
                for value in values
                if kind is None or _literal_has_type(value, kind)
            ]
        except RecursionError as error:
            message = "JSON literal exceeds nesting limits"
            raise SchemaCompilationError(message, path) from error
        if not selected:
            _error("enum or const has no values of the declared type", path)
        self.restrictions.append(
            ValidationIssue(
                "canonical_literals",
                "Enum and const use canonical JSON spellings",
                path,
            )
        )
        return " | ".join(dict.fromkeys(selected))

    def _literal(self, value: object) -> str:
        return _quoted(
            json.dumps(
                value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )
        )

    def _object(self, schema: _Schema, path: _Path) -> str:
        props = schema.get("properties", {})
        if not isinstance(props, dict):
            _error("expected an object", (*path, "properties"))
        additional = schema.get("additionalProperties", True)
        if additional is not False:
            if not (self.pydantic and additional is True and "properties" in schema):
                _error(
                    "expected additionalProperties: false",
                    (*path, "additionalProperties"),
                )
            self.restrictions.append(
                ValidationIssue(
                    "closed_model_shape",
                    "Generated objects contain only named model fields",
                    (*path, "additionalProperties"),
                )
            )
        required = schema.get("required", [])
        if not isinstance(required, list) or any(
            not isinstance(k, str) for k in required
        ):
            _error("expected a list of unique property names", (*path, "required"))
        required_set = set(required)
        if len(required) != len(required_set) or required_set - props.keys():
            _error("required names must be unique and declared", (*path, "required"))
        if props:
            self.restrictions.append(
                ValidationIssue(
                    "canonical_property_order",
                    "Keys use schema declaration order and canonical spelling",
                    path,
                )
            )
        state = {False: self._fresh()} if props else {False: '""'}
        initial = state[False]
        for i, (name, child) in enumerate(props.items()):
            value = self._node(child, (*path, "properties", name))
            pair = f'{self._literal(name)} jws ":" jws {value} jws'
            optional = name not in required_set
            last = i == len(props) - 1
            following: dict[bool, str] = {True: '""' if last else self._fresh()}
            if optional and False in state:
                following[False] = '""' if last else self._fresh()
            for emitted, rule in state.items():
                separator = '"," jws ' if emitted else ""
                expr = f"{separator}{pair} {following[True]}"
                if optional:
                    expr += f" | {following[emitted]}"
                self._emit(rule, expr)
            state = following
        return f'"{{" jws {initial} "}}"'

    def _array(self, schema: _Schema, path: _Path) -> str:
        if "items" not in schema:
            _error("expected a single homogeneous items schema", (*path, "items"))
        if not isinstance(schema["items"], dict):
            _error("expected a schema object", (*path, "items"))
        minimum, maximum = self._bounds(schema, path, "Items")
        if maximum == 0:
            self.restrictions.append(
                ValidationIssue(
                    "inactive_items",
                    "maxItems=0 makes the items schema inapplicable",
                    (*path, "items"),
                )
            )
            return '"[" jws "]"'
        value = self._node(schema["items"], (*path, "items"))
        body = self._sequence(f"{value} jws", '"," jws ', minimum, maximum)
        return f'"[" jws {body} "]"'

    def _string(self, schema: _Schema, path: _Path) -> str:
        minimum, maximum = self._bounds(schema, path, "Length")
        body = '""'
        if maximum != 0:
            for name in ("jhex", "jbmp", "jpair", "jchar"):
                self._leaf(name)
            body = self._sequence("jchar", "", minimum, maximum)
        quote = _quoted('"')
        return f"{quote} {body} {quote}"

    def _bounds(
        self, schema: _Schema, path: _Path, suffix: str
    ) -> tuple[int, int | None]:
        low, high = f"min{suffix}", f"max{suffix}"
        minimum, maximum = schema.get(low, 0), schema.get(high)
        for keyword, count in ((low, minimum), (high, maximum)):
            if keyword == high and keyword not in schema:
                continue
            if type(count) is not int or count < 0:
                _error("expected a nonnegative integer", (*path, keyword))
            if count > self.limits.max_grammar_units:
                raise ResourceLimitError("grammar units", self.limits.max_grammar_units)
        if maximum is not None and minimum > maximum:
            _error(f"{high} must be at least {low}", (*path, high))
        return minimum, maximum

    def _sequence(
        self, item: str, separator: str, minimum: int, maximum: int | None
    ) -> str:
        if separator == "" and minimum == 0 and maximum is None:
            return f"{item}*"
        required = [item if i == 0 else separator + item for i in range(minimum)]
        if maximum is None:
            tail = f"({separator}{item})*"
            if not minimum:
                tail = f"({item} {tail})?"
        else:
            tail = '""'
            for i in range(maximum - 1, minimum - 1, -1):
                step = item if i == 0 else separator + item
                rule = self._fresh()
                self._emit(rule, f'{step} {tail} | ""')
                tail = rule
        return " ".join((*required, tail))

    def _reference(self, ref: object, path: _Path) -> str:
        if not isinstance(ref, str) or not ref.startswith("#"):
            _error("expected a local reference", path)
        if ref == "#":
            return "value"
        if re.search(r"%(?![0-9a-fA-F]{2})", ref):
            _error("invalid percent escape in local reference", path)
        try:
            pointer = unquote(ref[1:], errors="strict")
        except UnicodeDecodeError as error:
            raise SchemaCompilationError(
                "local reference must be UTF-8", path
            ) from error
        parts = pointer.split("/")
        if (
            len(parts) != 3
            or parts[:2] != ["", "$defs"]
            or re.search(r"~(?![01])", parts[2])
        ):
            _error("expected a reference to a top-level $defs entry", path)
        key = parts[2].replace("~1", "/").replace("~0", "~")
        definitions = self.root.get("$defs", {})
        if key not in definitions:
            _error("unresolved local reference", path)
        target: _Path = ("$defs", key)
        if target not in self.named_refs:
            self.named_refs[target] = self._node(definitions[key], target)
        return self.named_refs[target]

    @staticmethod
    def _keywords(actual: set[str], supported: set[str], path: _Path) -> None:
        for keyword in sorted(actual - supported):
            _error(f"unsupported keyword {keyword!r} in this schema", (*path, keyword))

    def _fresh(self) -> str:
        self.next_id += 1
        return f"r{self.next_id}"

    def _node(self, child: object, path: _Path) -> str:
        name = self._fresh()
        self.pending.append((name, child, path))
        return name

    def _leaf(self, name: str) -> str:
        if name not in self.leaves:
            self.leaves.add(name)
            self._emit(name, _LEAF_RULES[name])
        return name

    def _emit(self, name: str, expr: str) -> None:
        line = f"{name} = {expr};"
        self.source_bytes += len(line.encode("utf-8")) + bool(self.lines)
        if self.source_bytes > self.limits.max_source_bytes:
            raise ResourceLimitError(
                "generated grammar bytes", self.limits.max_source_bytes
            )
        self.lines.append(line)


def _literal_has_type(value: object, kind: str) -> bool:
    if kind == "integer":
        return type(value) is int or isinstance(value, float) and value.is_integer()
    if kind == "number":
        return type(value) is int or isinstance(value, float) and math.isfinite(value)
    return isinstance(
        value,
        {
            "null": type(None),
            "boolean": bool,
            "string": str,
            "array": list,
            "object": dict,
        }[kind],
    )
