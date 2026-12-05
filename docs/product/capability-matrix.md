# Enforcement and evidence

| Path | Constraint enforcement | Completion evidence | Validation and limits |
| --- | --- | --- | --- |
| Native Python engine | SJN masks logits using grammar and tokenizer | Generation result includes status and token metrics | Grammar acceptance and supported schema validation. Pydantic can add post-validation. |
| Existing native HTTP service | Same local engine with explicit registered backend | Bounded job, SSE or final result | Optional model dependencies and compatible tokenizer required |
| OpenRouter | Requests provider structured output | Requires provider finish reason stop and text | SJN validates normalized JSON locally. Provider availability is external. |
| Semantic or business correctness | No general guarantee | Requires domain-specific evidence | Compare with expected outputs or explicit rules |
| Compatibility between versions | Canonical equality can establish identity | General equivalence is unproven | Inspect schema changes before switching a deployment |

See [implementation status](IMPLEMENTATION_STATUS.md) for the verification level of each platform component.
