# Platform architecture

The control plane uses a separate FastAPI application and database. The existing native runtime remains independently installable. A platform API key identifies exactly one workspace. For interactive sessions the client selects a workspace, and the API resolves membership for the signed identity on each request.

```mermaid
flowchart LR
    Browser --> Auth[Supabase Auth]
    Browser --> API[Platform API]
    SDK --> API
    API --> DB[(PostgreSQL)]
    API --> Compiler[SJN compiler and validator]
    API --> Hosted[OpenRouter structured output]
    API --> Compatible[Approved compatible endpoint]
    Browser --> API
    Worker[Outbound native worker] --> API
    Worker --> Engine
    Evaluation[Evaluation worker] --> DB
    Native[Existing native inference service] --> Engine[SJN masks and local model]
```

Use PostgreSQL transactions for version publication, deployment selection and credential changes. Use SQL migrations and psycopg for explicit ownership predicates and row locks. Store JSON contract source as JSON text with preserved key order. PostgreSQL JSONB normalizes object order, which would change the accepted native grammar. Permission scopes and telemetry can use PostgreSQL arrays and ordinary scalar columns.

Identity is delegated to Supabase Auth with asymmetric signing keys. The API trusts a configured issuer, JWKS endpoint and audience. The browser receives only public authentication configuration. The legacy shared password grants no platform permission.

Generation resolves the exact deployed contract before calling inference. Persist request identifiers, revision, backend, timing and outcome. Prompt and output content stay out of the request ledger. Recovering an ambiguous upstream result must never automatically submit a second call.

Native workers register against one workspace provider and claim encrypted jobs through an outbound connection. The API recompiles the pinned contract and validates returned text. Operators trust a registered worker to report its local measurements accurately. Evaluations pin the deployment revision when queued. PostgreSQL row locks serialize claims and admission. See the [capability matrix](capability-matrix.md).

## Database relationships

```mermaid
erDiagram
    USERS ||--o{ WORKSPACE_MEMBERS : joins
    ORGANIZATIONS ||--o{ WORKSPACES : contains
    WORKSPACES ||--o{ WORKSPACE_MEMBERS : authorizes
    WORKSPACES ||--o{ API_KEYS : issues
    WORKSPACES ||--o{ SCHEMAS : owns
    SCHEMAS ||--o{ SCHEMA_VERSIONS : publishes
    SCHEMA_VERSIONS ||--o{ DEPLOYMENT_VERSIONS : pins
    PROVIDERS ||--o{ DEPLOYMENT_VERSIONS : serves
    DEPLOYMENTS ||--|{ DEPLOYMENT_VERSIONS : versions
    DEPLOYMENT_VERSIONS ||--o{ GENERATION_REQUESTS : invokes
    EVALUATION_DATASETS ||--|{ EVALUATION_DATASET_ITEMS : contains
    EVALUATION_DATASETS ||--o{ EVALUATION_RUNS : scores
    EVALUATION_RUNS ||--o{ EVALUATION_RESULTS : records
    INFERENCE_WORKERS ||--o{ NATIVE_JOBS : claims
```
