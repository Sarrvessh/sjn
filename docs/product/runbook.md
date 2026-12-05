# Run the platform

Use PostgreSQL 16 and a Supabase Auth project with email confirmation, asymmetric JWT signing, recovery email and redirect URLs configured for the console origin. Set the platform variables in .env.example privately. Preserve any existing .env file.

| Variable | Purpose |
| --- | --- |
| SJN_DB_PASSWORD | URL-safe local Compose database password |
| SJN_DATABASE_URL | PostgreSQL DSN for direct Python processes. Compose supplies its own. |
| SJN_AUTH_ISSUER | https://PROJECT.supabase.co/auth/v1 |
| SJN_CREDENTIAL_KEY | Fernet encryption key shared by API and evaluation worker. Back up separately. |
| VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY | Public browser configuration supplied at build time |
| SJN_KEY_MODE | test or live, with separate databases |
| SJN_COMPATIBLE_ENDPOINTS | Operator JSON mapping workspace UUID → endpoint name → fixed HTTPS chat completions URL |
| SJN_WORKER_TOKEN, SJN_API_URL, SJN_MODEL_DIR, SJN_MODEL_ID, SJN_DEVICE | Outbound native worker token, API origin, verified local model snapshot, registered model name and device |

Generate a credential key locally with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` in a private terminal. Run `docker compose up --build`. Open http://localhost:8080. The PostgreSQL volume persists across restarts. Migrations run before the API and evaluation worker start. See the generated API inventory at http://localhost:8010/docs and readiness at /health/ready.

## Development on Windows

Set the database URL, issuer and encryption key in the process environment. Use separate terminals for each long-lived service.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[platform,dev,telemetry]" httpx opentelemetry-sdk
.venv\Scripts\python -m sjn_platform.database
.venv\Scripts\python -m uvicorn sjn_platform.api:app --port 8010
.venv\Scripts\python -m sjn_platform.worker
npm.cmd --prefix apps/web ci
npm.cmd --prefix apps/web run dev
```

## Make an application request

Sign in, create a workspace, configure OpenRouter using a workspace-owned key, then save and publish a schema. Create a deployment pinned to that version and provider. Generate a response and inspect its validation. Issue an invocation key and save its one-time value in the calling application's secret store. The key resolves its workspace automatically. Interactive REST calls carry the user's bearer token and X-Workspace-ID.

```python
import os
from sjn_client import SJN

client = SJN(os.environ["SJN_API_URL"], os.environ["SJN_API_KEY"])
reply = client.invoke(os.environ["SJN_DEPLOYMENT_ID"], "Return answer yes.")
print(reply["data"], reply["schema_version_id"])
```

Install packages/typescript-client as a local dependency in a server-side application.

```ts
import { SJN } from "@sjn/client";
const client = new SJN(process.env.SJN_API_URL!, process.env.SJN_API_KEY!);
const result = await client.invoke(process.env.SJN_DEPLOYMENT_ID!, "Return answer yes.");
```

Repeated Idempotency-Key submissions return 409 with the prior request ID. Generation records contain metadata. Explicit dataset uploads persist inputs and expected outputs. Run evaluations against the same dataset to compare exact matches. Export per-example results as JSON using /v1/evaluations/{id}/results.

## Native workers

POST /v1/workers with a workspace administrator session, name and model ID. Save the one-time worker token on the inference machine. Install the platform and transformers extras, set the worker variables above and run `python -m sjn_platform.native_worker`. Managed inference passes content through the control plane and transiently stores encrypted job content. For fully private direct inference use `python -m sjn_grammar.server --model /local/snapshot --model-id local --local-files-only --optimized-masks` on loopback. See [local inference](../server.md).

## Recovery and deployment

Serve the web bundle with same-origin routes for /v1 and /health pointing to a persistent API host. Deploy evaluation and inference workers separately. Use TLS, private PostgreSQL and restricted egress. Before migration, back up with pg_dump -Fc using a private connection. Rehearse pg_restore into a separate empty database. Verify memberships, stored contract order and a pinned invocation with the matching encryption key. Roll back a deployment using POST /v1/deployments/{id}/versions/{revision}/activate. Rehearse application rollback against a compatible database snapshot.

## Verification

Use a disposable PostgreSQL database with SJN_TEST_DATABASE_URL. Tests create resources and consume queued jobs. For optional model checks set SJN_QWEN_MODEL_DIR and SJN_QWEN_TOKENIZER_DIR. For browser checks set SJN_BROWSER_TEST=1 and optionally SJN_CHROMIUM_PATH.

```sh
python -m pip install -e ".[dev,platform,telemetry,transformers]" httpx opentelemetry-sdk playwright
python -m playwright install chromium
npm --prefix apps/web ci
python -m pytest -q -rs --junitxml=build/test-results.xml
python -m ruff check .
python -m mypy src/sjn_grammar
npm --prefix apps/web run build
npm --prefix packages/typescript-client test
```
