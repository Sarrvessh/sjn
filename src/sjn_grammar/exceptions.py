"""Errors raised by the grammar compiler and runtime."""


class GrammarError(ValueError):
    """Base class for invalid grammar source."""

    def __init__(self, message: str, source: str, offset: int) -> None:
        self.offset = offset
        prefix = source[:offset].replace("\r\n", "\n").replace("\r", "\n")
        self.line = prefix.count("\n") + 1
        self.column = len(prefix.rpartition("\n")[2]) + 1
        super().__init__(f"line {self.line}, column {self.column}: {message}")


class GrammarSyntaxError(GrammarError):
    """Invalid or unsupported EBNF syntax."""


class GrammarValidationError(GrammarError):
    """A grammar violates a static language constraint."""


class ResourceLimitError(RuntimeError):
    """An operation exhausted its configured budget."""

    def __init__(self, resource: str, limit: int) -> None:
        self.resource = resource
        self.limit = limit
        super().__init__(f"{resource} limit exceeded ({limit})")


class TokenizerCompatibilityError(ValueError):
    """A tokenizer cannot supply a verified append-only token vocabulary."""


class NoValidTokensError(RuntimeError):
    """No grammar-allowed token has a finite score."""


class InvalidLogitsError(ValueError):
    """Model scores have an incompatible shape or invalid numeric values."""


class InvalidPrefixError(ValueError):
    """A caller supplied a generated token history that violates constraints."""


class SchemaCompilationError(ValueError):
    """A schema is invalid or uses a construct outside the supported subset."""

    def __init__(self, message: str, path: tuple[str | int, ...] = ()) -> None:
        self.path = path
        self.pointer = "".join(
            "/" + str(part).replace("~", "~0").replace("/", "~1") for part in path
        )
        super().__init__(f"#{self.pointer}: {message}")
