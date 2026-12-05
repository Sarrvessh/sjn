# Decoding playground

The playground is configured for the hosted OpenRouter path only: enter a prompt,
select **JSON Schema**, and choose **Run with Tinsel Alpha**. The local model and
unconstrained comparison controls are intentionally not part of the user flow.

Sample input:

Prompt: `Classify this support ticket.`

JSON Schema:

```json
{
  "type": "object",
  "properties": {
    "category": {"type": "string", "enum": ["billing", "technical", "account"]},
    "urgent": {"type": "boolean"}
  },
  "required": ["category", "urgent"],
  "additionalProperties": false
}
```

Expected shape (the exact category depends on the prompt):

```json
{"category":"technical","urgent":false}
```

Flow: the browser posts the prompt and schema to `/playground/openrouter`; the
server validates limits, sends the schema as OpenRouter `response_format` for
`stealth/tinsel-alpha`, receives structured JSON, then validates the returned
text with SJN before displaying it. The API key remains server-side in
`OPENROUTER_API_KEY`.

## OpenRouter Tinsel Alpha

Set `OPENROUTER_API_KEY` in the server process environment before launching the server. The key stays on the server and is not sent to the browser. For example, in PowerShell:

```powershell
$env:OPENROUTER_API_KEY = 'your-key-here'
python -m sjn_grammar.server --demo --playground
```

Select JSON Schema and choose **Run Tinsel Alpha**. The request sends the prompt and schema to OpenRouter's `stealth/tinsel-alpha` model and validates the returned text with SJN. OpenRouter applies its own structured-output constraint. SJN does not receive hosted model logits, so its token masks and token trace are unavailable for this route. A schema-valid response can still use a different property order or literal spelling from SJN's canonical grammar and be reported as rejected by SJN. The hosted call requires an API key and network access.

The optional FastAPI server can serve the playground from the installed wheel. Start with the deterministic demo.

```shell
python -m pip install -e ".[server]"
sjn-grammar-server --demo --playground
```

Open [the local playground](http://127.0.0.1:8000/playground/). Select a registered model, edit the prompt and JSON Schema or EBNF, and run constrained generation. The compile time is measured in the compile endpoint. Token steps show the parser state before sampling, candidate scores before and after masking, and a reason for each listed decision. The top list uses the highest finite scores, with up to six candidates per view. Use Previous and Next to inspect the trace after generation.

Run unconstrained makes an explicit separate model call and validates the resulting text using the currently selected grammar. The displayed text is reconstructed from ordinary vocabulary bytes. Reserved IDs are omitted, and malformed bytes use UTF-8 replacement characters. The independent comparison leaves the constrained endpoint and its success rules intact.

For real inference, install the Transformers extra and use the [pinned local model](model-integration.md).

```shell
sjn-grammar-server --model build/phase3-qwen-model --model-id qwen --local-files-only --optimized-masks --playground
```

The optional diagnostic payload includes content-bearing token fragments and scores. Keep the playground local or place it behind an authenticated boundary. Standard runtime telemetry does not include that payload. [Server and deployment limits](server.md)
