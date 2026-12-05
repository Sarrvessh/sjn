# SJN release operations

SJN provides an OpenRouter structured-generation workspace. It sends prompts and
JSON Schema to Tinsel Alpha, then validates the output using SJN. Object fields
are normalized to schema order for validation. Hosted inference does not expose
token logits or local token traces. Supported schema keywords remain bounded by
the SJN compiler; unsupported schemas are rejected before inference.

## Local startup

Install `pip install -e ".[server]"`, set the key in `.env`, then run:

```powershell
.venv\Scripts\python.exe -m sjn_grammar.server --openrouter --env-file .env --port 8765
```

Visit `/playground/`. The Quick answer and Incident report examples are built in.
Use a larger token budget for nested output; reasoning consumes this budget too.

## Container

```sh
docker build -t sjn .
docker run --env-file .env -p 127.0.0.1:8000:8000 sjn
```

The image runs as a non-root user. The API key is injected at runtime and excluded
from the build context. Never bake it into an image.

## Public release gate

This workspace uses a shared server-side provider key. Before exposing it publicly,
place it behind authenticated access, TLS, request rate limits, and provider spend
limits. An unrestricted endpoint would allow visitors to spend your API credits.
The current application does not provide customer accounts, billing, per-customer
quotas, or persistent history. These are required for a public multi-customer SaaS
release; the supplied container supports a protected internal deployment.

Probe `/playground/` for HTTP readiness. Verify provider readiness with a synthetic
Quick answer request after each deployment. Provider errors or exhausted budgets
must display as failures, never as verified output. Browser Stop aborts waiting;
it does not guarantee cancellation or refund of a provider request already sent.

Run `python -m pytest -q` in the project environment before release. The live
provider tests require network access and incur provider usage. Keep secrets out
of logs, backups, screenshots, and source control. Rotate a key if exposed.
