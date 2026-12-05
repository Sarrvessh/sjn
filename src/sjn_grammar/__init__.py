"""Grammar compilation, recognition and constrained generation."""

from sjn_grammar.config import GrammarLimits
from sjn_grammar.constraints import (
    MaskCacheConfig,
    MaskCacheStats,
    MaskOptimizer,
    PackedMask,
)
from sjn_grammar.contracts import (
    Backend,
    DecodeSession,
    GenerationOptions,
    GenerationResult,
    GenerationStatus,
    IncrementalParser,
    TokenEvent,
    TokenizerAdapter,
    ValidationIssue,
    ValidationResult,
    Vocabulary,
)
from sjn_grammar.engine import GrammarEngine
from sjn_grammar.exceptions import (
    GrammarError,
    GrammarSyntaxError,
    GrammarValidationError,
    InvalidLogitsError,
    InvalidPrefixError,
    NoValidTokensError,
    ResourceLimitError,
    SchemaCompilationError,
    TokenizerCompatibilityError,
)
from sjn_grammar.grammar import Grammar, compile_ebnf
from sjn_grammar.parsers import EarleyParser
from sjn_grammar.schema.capabilities import SchemaCapabilities
from sjn_grammar.tokenization import HuggingFaceTokenizerAdapter, SyntheticTokenizer

__all__ = [
    "Backend",
    "DecodeSession",
    "EarleyParser",
    "GenerationOptions",
    "GenerationResult",
    "GenerationStatus",
    "Grammar",
    "GrammarEngine",
    "GrammarError",
    "GrammarLimits",
    "GrammarSyntaxError",
    "GrammarValidationError",
    "HuggingFaceTokenizerAdapter",
    "IncrementalParser",
    "InvalidLogitsError",
    "InvalidPrefixError",
    "MaskCacheConfig",
    "MaskCacheStats",
    "MaskOptimizer",
    "NoValidTokensError",
    "PackedMask",
    "ResourceLimitError",
    "SchemaCapabilities",
    "SchemaCompilationError",
    "SyntheticTokenizer",
    "TokenEvent",
    "TokenizerAdapter",
    "TokenizerCompatibilityError",
    "ValidationIssue",
    "ValidationResult",
    "Vocabulary",
    "compile_ebnf",
]
