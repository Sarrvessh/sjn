# SJN Grammar

The multi-tenant SJN platform is available for local development. It includes
a developer console, PostgreSQL schema registry, workspace keys, pinned deployments,
native workers, SDKs and evaluations. The live domain serves the earlier playground
described below. See the [platform setup and SDK examples](docs/product/runbook.md)
and [verification status](docs/product/IMPLEMENTATION_STATUS.md).

**Turn source text into structured JSON, then check it against your schema.**

[Open the workspace](https://sjn.sarveshpv.com) · [Deployment guide](docs/shipping.md) · [Security policy](SECURITY.md)

SJN is a password-protected web workspace powered by OpenRouter's
`stealth/tinsel-alpha`. Supply instructions and a supported JSON Schema, generate
an answer, inspect its validation status, and copy the resulting JSON.

The repository also includes a Python grammar engine with EBNF compilation,
incremental parsing, token masks, and optional local model adapters. The shipped
web interface uses OpenRouter only.

## What you can do

- Extract structured facts from unstructured source material.
- Generate nested objects and arrays with required fields and enum values.
- Load Quick answer and Incident report examples from the workspace.
- Validate structured output and copy formatted JSON.
- Run the same workspace locally, in a container, or on Vercel.

## How it works

1. Enter source text, instructions, and JSON Schema in the browser.
2. SJN checks request limits and compiles the schema before calling the provider.
3. The server sends the prompt and schema to OpenRouter as structured output.
4. SJN normalizes JSON object field order for its canonical grammar validation.
5. The page displays the provider output and validation result.

The API key stays on the server. Prompts and schemas are sent to OpenRouter.
Hosted generation relies on provider-side structured output; it does not expose
logits or perform local token masking. Schema validation checks structure, not
truthfulness, completeness of extraction, or business correctness.

## Run locally

Requires Python 3.11 or newer. Use a virtual environment.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[server]"
Copy-Item .env.example .env
```

Edit `.env` privately:

```dotenv
OPENROUTER_API_KEY=your-openrouter-key
SJN_ACCESS_PASSWORD=your-long-workspace-password
```

Start the server:

```powershell
.venv\Scripts\python.exe -m sjn_grammar.server --openrouter --port 8765
```

Open <http://127.0.0.1:8765/playground/> and enter the workspace password.
The CLI loads `.env` from the current directory by default. Process environment
variables take precedence; use `--env-file path/to/file` for another file.

On Linux/macOS, use `python3 -m venv .venv` and `.venv/bin/python` in the commands
above. Create `.env` with `cp .env.example .env`.

## Example: incident report extraction

Select **Incident report** to load the example schema, then use this fictional
source:

```text
Checkout failed for 47 minutes, affecting 183 fictional orders. Gateway timeouts
caused the outage. Switching to the backup gateway restored service. Severity
high. Extract the incident and propose exactly two follow-up actions.
```

The built-in schema requires a nested incident object and an array containing two
actions. A successful extraction should preserve `duration_minutes: 47`,
`affected_orders: 183`, and `severity: "high"`, with a root cause, mitigation, and
two proposed tasks. Wording may vary. Inspect the facts yourself even when the
page reports **Schema valid**.

For a small custom schema:

```json
{
  "type": "object",
  "properties": {
    "answer": {"type": "string", "enum": ["yes", "no"]}
  },
  "required": ["answer"],
  "additionalProperties": false
}
```

Use the prompt `Return answer yes.` Expected output: `{"answer":"yes"}`.

## Limits and recovery

- Hosted schemas must have an object at the root. The SJN compiler supports a
  bounded JSON Schema profile, not every JSON Schema keyword. See
  [structured outputs](docs/structured-outputs.md).
- Default server limits: 128 KiB request body, 32 KiB schema, 16 KiB prompt,
  2,048 generated tokens, one concurrent worker, and a 60-second deadline.
- Reasoning consumes the provider's token budget. Increase the budget for nested
  output if the provider returns an incomplete response.
- Provider errors, model availability, quotas, and timeouts can prevent generation.
  A free model is not a guarantee of unlimited access or continued availability.
- Stop cancels browser waiting; an already-sent provider request may still run.
- No persistent request history, individual user accounts, or billing is included.

## Deploy on Vercel

The root `app.py` exports the FastAPI application; `vercel.json` configures the
framework and function duration. Set these server-side environment variables in
Vercel before deploying:

| Variable | Purpose |
|---|---|
| `OPENROUTER_API_KEY` | Provider authentication |
| `SJN_ACCESS_PASSWORD` | Shared workspace password; required at startup |

The root URL redirects to `/playground/`. Configure your custom domain using the
DNS records returned by Vercel. The current deployed domain is
<https://sjn.sarveshpv.com>.

Secrets belong in Vercel's encrypted environment settings, never source files.
Production should use HTTPS. Shared password access is intended for a controlled
audience; configure gateway rate limits and provider spend limits before broad
distribution. See [release operations](docs/shipping.md).

## Run in a container

```sh
docker build -t sjn .
docker run --env-file .env -p 127.0.0.1:8000:8000 sjn
```

Open <http://127.0.0.1:8000/playground/>. The image runs as a non-root user and
excludes local secrets from its build context. Put a TLS reverse proxy in front
of any internet-facing container deployment.

## Development and verification

```powershell
.venv\Scripts\python.exe -m pip install -e ".[dev,server,telemetry]" httpx opentelemetry-sdk
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m mypy src/sjn_grammar
.venv\Scripts\python.exe -m build
```

The automated suite includes parser, schema, token-mask, property, differential,
HTTP integration, and functional tests. Hosted integration tests mock the provider;
they do not prove live provider availability. Optional local-model tests may skip
when model dependencies or a pinned snapshot are unavailable. Live OpenRouter
checks require credentials, network access, and provider usage.

## Python engine

```python
from sjn_grammar import GrammarEngine

engine = GrammarEngine.from_ebnf('answer = "yes" | "no";')
assert engine.validate("yes").grammar_valid
assert not engine.validate("maybe").grammar_valid
```

## Repository map

| Path | Contents |
|---|---|
| `app.py`, `vercel.json` | Hosted application entry and configuration |
| `src/sjn_grammar/server/` | API, password access, worker limits, provider integration |
| `src/sjn_grammar/playground/` | Browser workspace |
| `src/sjn_grammar/grammar/`, `parsers/`, `schema/` | Compilation and validation |
| `src/sjn_grammar/constraints/`, `decoding/` | Local token masks and generation |
| `tests/` | Automated checks |
| `benchmarks/`, `examples/`, `docs/` | Research, samples, and technical guidance |

## Further reading

- [Architecture](docs/architecture.md)
- [Grammar semantics](docs/grammar-semantics.md)
- [Structured output support](docs/structured-outputs.md)
- [Server API](docs/server.md)
- [Local model integration](docs/model-integration.md)
- [Token constraints](docs/token-constraints.md)
- [Benchmarks](docs/research-report.md)
- [Contributing](CONTRIBUTING.md)

Licensed under [Apache 2.0](LICENSE).
