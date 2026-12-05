# Implementation status

Local platform implementation, December 5, 2026. Production cutover requires further verification. The existing hosted playground is a separate release.

| Area | Implemented and exercised locally | Outstanding |
| --- | --- | --- |
| Identity and tenancy | Signed session verification, workspace creation, memberships, organization API, scoped keys, rotation and revocation. PostgreSQL tests cover cross-tenant reads and writes, expired tokens, role checks and invitations. | Real Supabase registration, verification email, reset and OAuth on staging. Organization and invitation administration UI. |
| Contracts | JSON Schema and EBNF drafts, compilation, validation, immutable versions, content hashes, search and archive. | Monaco editor, broader templates, hybrid constraint analysis and breaking-change classification. |
| Inference | OpenRouter adapter, operator-approved compatible endpoint adapter, authenticated outbound native worker, exact revision binding, independent validation and bounded workspace admission. Local Qwen passed the worker round trip. | Verify external endpoints with customer-owned credentials. Distributed streaming, heartbeat/capacity dashboard and load/failure testing. |
| Developer integration | Deployment publication and rollback, Python and TypeScript invocation clients, REST API and OpenAPI. Chromium issued a key used by both SDKs over HTTP. | Expanded typed REST response models, additional language examples and public SDK releases. |
| Evaluation and usage | Persistent datasets, separate PostgreSQL-backed job runner, per-example exact match, pinned revisions, request metadata, audit events and measured mean latency. Tested with synthetic provider data. | Field-level rules, regression thresholds, comparative dashboards, deletion and retention policies, granular cost accounting. |
| Shipping | Compose definition, forward migrations, console build, CI configuration, operations documentation and wheel containing all four SQL migrations. | Staging restore and rollback rehearsal, independent security assessment, ingress abuse controls and hosted deployment. |
| Advanced features | Workspace request admission and API scopes. | General batch endpoints, signed webhooks, entitlements and live billing. |

### Verification evidence

Final full local run on December 5, 2026: **203 passed, 0 failed, 0 skipped in 89.50 seconds** with PostgreSQL, Chromium and the Qwen CPU snapshot enabled. JUnit output is in `.benchmarks/platform-release.xml` in the working copy. The separate Node SDK suite passed both tests.

- The original checkout had one disconnect timeout, 189 passes and four skipped tests. The pure ASGI access guard fixes the disconnect path.
- A real PostgreSQL 16 container exercised all four forward migrations and repeated migration application.
- Chromium exercised the console, the Python and TypeScript SDKs, a real HTTP API and PostgreSQL. Only the identity-provider response and upstream generation used test doubles.
- The native round trip loaded the local Qwen snapshot, executed token masking, returned the required EBNF text and validated it at the gateway. External provider availability and semantic extraction quality require separate checks.
- Ruff and strict mypy on the original native package passed. TypeScript checks, the configured production web build, both Node SDK tests, Compose configuration validation and isolated wheel build passed. The new Python control plane has no complete strict typing baseline.
- Historical benchmark measurements remain in the [research report](../research-report.md). No new throughput or accuracy benchmark is claimed.

### Operations

See the [engineering report](engineering-report.md), [setup, configuration and reproducible commands](runbook.md), [security model](security-threat-model.md) and [implementation backlog](implementation-plan.md). The new platform has not been deployed to production. No production secrets, DNS records or live databases were changed.
