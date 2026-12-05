CREATE TABLE users (
    id uuid PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE workspaces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name varchar(100) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE workspace_members (
    workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('owner','administrator','developer','viewer')),
    PRIMARY KEY (workspace_id, user_id)
);
CREATE INDEX membership_user ON workspace_members(user_id);
CREATE TABLE api_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    name varchar(100) NOT NULL,
    prefix text NOT NULL,
    digest bytea NOT NULL UNIQUE,
    scopes text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    last_used_at timestamptz
);
CREATE INDEX keys_workspace ON api_keys(workspace_id, created_at);
CREATE TABLE schemas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces ON DELETE CASCADE,
    name varchar(100) NOT NULL,
    format text NOT NULL CHECK (format IN ('json_schema','ebnf')),
    definition text NOT NULL,
    archived boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id,id)
);
CREATE INDEX schemas_workspace ON schemas(workspace_id, updated_at DESC);
CREATE TABLE schema_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    schema_id uuid NOT NULL,
    version integer NOT NULL,
    format text NOT NULL,
    definition text NOT NULL,
    content_hash text NOT NULL,
    compiler_version text NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(workspace_id,id),
    UNIQUE(schema_id,version),
    FOREIGN KEY(workspace_id,schema_id) REFERENCES schemas(workspace_id,id)
);
CREATE FUNCTION reject_revision_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Published revisions are immutable';
END;
$$;
CREATE TRIGGER immutable_schema BEFORE UPDATE OR DELETE ON schema_versions
FOR EACH ROW EXECUTE FUNCTION reject_revision_change();

CREATE TABLE providers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces,
    name varchar(100) NOT NULL,
    model varchar(200) NOT NULL,
    encrypted_key bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(workspace_id,id)
);
CREATE TABLE deployments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces,
    name varchar(100) NOT NULL,
    active_revision integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(workspace_id,id)
);
CREATE TABLE deployment_versions (
    workspace_id uuid NOT NULL,
    deployment_id uuid NOT NULL,
    revision integer NOT NULL,
    schema_version_id uuid NOT NULL,
    provider_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(deployment_id,revision),
    FOREIGN KEY(workspace_id,deployment_id) REFERENCES deployments(workspace_id,id),
    FOREIGN KEY(workspace_id,schema_version_id) REFERENCES schema_versions(workspace_id,id),
    FOREIGN KEY(workspace_id,provider_id) REFERENCES providers(workspace_id,id)
);
ALTER TABLE deployments ADD FOREIGN KEY(id,active_revision)
REFERENCES deployment_versions(deployment_id,revision) DEFERRABLE INITIALLY DEFERRED;
CREATE TRIGGER immutable_deployment BEFORE UPDATE OR DELETE ON deployment_versions
FOR EACH ROW EXECUTE FUNCTION reject_revision_change();

CREATE TABLE generation_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    deployment_id uuid NOT NULL,
    revision integer NOT NULL,
    idempotency_key varchar(128),
    status text NOT NULL,
    elapsed_ms integer,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    FOREIGN KEY (workspace_id,deployment_id) REFERENCES deployments(workspace_id,id),
    FOREIGN KEY (deployment_id,revision) REFERENCES deployment_versions(deployment_id,revision),
    UNIQUE(workspace_id,idempotency_key)
);
CREATE INDEX requests_workspace_time ON generation_requests(workspace_id,created_at DESC);
CREATE TABLE audit_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces,
    actor_id uuid NOT NULL,
    action text NOT NULL,
    resource_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_workspace_time ON audit_logs(workspace_id,created_at DESC);
