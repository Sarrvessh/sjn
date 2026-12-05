# Structured outputs

Phase 4 supports a closed subset of JSON Schema Draft 2020-12 and optional Pydantic v2 model validation. The compiler emits EBNF and reuses the same grammar IR, Earley recognizer, and token masks used for handwritten grammars.

~~~python
from sjn_grammar import GrammarEngine

engine = GrammarEngine.from_json_schema({
    "type": "object",
    "properties": {
        "label": {"enum": ["positive", "negative"]},
        "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    },
    "required": ["label"],
    "additionalProperties": False,
})
assert engine.validate('{"label":"positive","tags":["helpful"]}').schema_valid
~~~

## Supported profile

| Area | Constraints enforced during decoding |
| --- | --- |
| Objects | Named properties, required fields, optional fields, nested values, and closed objects. Keys appear in declaration order with one canonical spelling and no duplicates. Raw object schemas must specify additionalProperties false. |
| Arrays | One homogeneous items schema, nested arrays and objects, and minItems and maxItems. With maxItems zero, the items assertion is vacuous and the report records it as inactive. |
| Strings | JSON strings with standard escapes and valid Unicode scalar values. minLength and maxLength count Unicode scalars. A surrogate escape pair counts once. Isolated surrogate escapes are rejected. |
| Numbers | JSON decimal and exponent syntax for number. The general integer production accepts integral JSON lexemes such as 42 or -1. Formulations such as 42.0 can be schema-equivalent and lie outside that production. |
| Literals | Boolean and null types, enum and const with optional type filtering. Enum and const use a single compact JSON spelling per literal, preserving literal object key order. |
| References | Local root reference # and references to individual entries of root $defs. Productive recursive references are supported. Unused definitions do not affect the generated language. |
| Unions | anyOf without assertion siblings. The grammar accepts the union, including values matching multiple branches. |

Raw JSON Schema assertion keywords outside this profile raise SchemaCompilationError with a JSON Pointer. This includes numeric bounds, arbitrary patterns, cross-field dependencies, boolean schemas, type arrays, schema-valued additionalProperties, oneOf, and allOf. Exact oneOf requires counting branch matches. Intersection support would also need to account for constraints across branches. Metadata such as title and description is accepted. The language deliberately selects one representation from some schema-equivalent spellings. [JSON Schema validation vocabulary](https://json-schema.org/draft/2020-12/json-schema-validation) · [RFC 8259](https://www.rfc-editor.org/rfc/rfc8259)

## Compiler design

~~~text
validate the JSON-shaped schema and its size and nesting limits
queue the root schema and reserve its grammar rule
for each queued schema:
    verify supported assertion keywords for its shape
    lower supported assertions to named EBNF productions
    queue child schemas and memoize local reference targets
compile generated EBNF and reject nonproductive recursion
return the grammar and capability report
~~~

An object's tail state records the next property index and whether a key has already been emitted. This models optional fields and comma placement with at most two states per index. A bounded array or string uses a linear chain of positions through its maximum count. Unbounded repeats reuse a tail rule. The compiler tracks referenced definitions by path, so recursion adds references without expanding the schema tree. Grammar generation is linear in visited schema structure, literal size, property count, and expanded length bounds, plus the cost of the EBNF compiler. Source, generated grammar, nesting, and grammar-unit limits bound compilation.

## Validation and Pydantic

- Grammar acceptance covers the compiled byte language. For raw supported schemas, this establishes schema validity under the documented profile.
- Raw structured results use Python JSON data types with Decimal for fractional and exponent numbers. If the host JSON decoder cannot represent a valid value, generation returns validation_failed with a json_materialization issue.
- Pydantic generation derives the validation schema and retains its model validator. Known named model fields can be compiled as a closed shape when the model accepts or ignores extra fields. The capability report marks this restriction. Schema-valued additional properties still raise a compilation error.
- Pydantic-emitted numeric bounds, string patterns, and formats are reported as requiring post-validation. They do not affect token masks. Pydantic's actual validators determine the application result. Arbitrary JSON Schema metadata added to a model may have no corresponding model validator, so schema_valid stays unknown when post-validation assertions are present. Custom field and model validators run at the application layer.
- A Pydantic application error yields validation_failed, keeps the provisional text, and returns structured issue codes and paths. Successful Pydantic results carry the model instance. An EBNF engine has no schema capability report.

Call engine.capabilities to inspect restrictions and post-validation requirements. The validation result exposes grammar_valid, schema_valid, and application_valid separately. None indicates an unchecked or unknown layer. Only completed results should be consumed as successful structured outputs. [Pydantic validation API](https://pydantic.dev/docs/validation/latest/api/pydantic/base_model/)

## Examples

Run the core examples with `python examples/structured_outputs.py` and add `--pydantic` when the Pydantic extra is installed. The examples use deterministic scores to make mask decisions reproducible. They cover extraction, agent responses, tool arguments, nested documents, classifications, JSON configuration, a DSL, restricted SQL, and Pydantic models. SQL syntax alone does not establish semantic correctness, authorization, or execution safety.

Install `.[dev,pydantic]` and run these tests to exercise both schema adapters. The differential cases compare the accepted canonical representations with a Draft 2020-12 validator.

~~~shell
python -m pytest tests/unit/test_json_schema.py tests/differential/test_schema_oracle.py tests/integration/test_pydantic_schema.py
~~~
