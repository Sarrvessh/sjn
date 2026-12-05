ALTER TABLE providers ADD COLUMN backend text NOT NULL DEFAULT 'openrouter'
    CHECK (backend IN ('openrouter','native'));
ALTER TABLE providers ALTER COLUMN encrypted_key DROP NOT NULL;
ALTER TABLE providers ADD CONSTRAINT provider_secret_kind CHECK
    ((backend='native' AND encrypted_key IS NULL) OR (backend='openrouter' AND encrypted_key IS NOT NULL));
CREATE TABLE inference_workers (
    provider_id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL,
    digest bytea NOT NULL UNIQUE,
    last_seen timestamptz,
    revoked boolean NOT NULL DEFAULT false,
    FOREIGN KEY(workspace_id,provider_id) REFERENCES providers(workspace_id,id)
);
CREATE TABLE native_jobs (
    id uuid PRIMARY KEY REFERENCES generation_requests,
    provider_id uuid NOT NULL REFERENCES inference_workers(provider_id),
    state text NOT NULL CHECK (state IN ('queued','claimed','finished','cancelled')),
    payload bytea,
    result bytea,
    expires_at timestamptz NOT NULL
);
CREATE INDEX native_queue ON native_jobs(provider_id,state,expires_at);
