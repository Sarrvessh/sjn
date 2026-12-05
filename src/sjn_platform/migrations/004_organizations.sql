CREATE TABLE organizations(
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name varchar(100) NOT NULL,
    owner_id uuid NOT NULL REFERENCES users, created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE workspaces ADD COLUMN organization_id uuid REFERENCES organizations;
CREATE INDEX org_owner ON organizations(owner_id);
CREATE TABLE invitations(
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES workspaces,
    role text NOT NULL CHECK(role IN ('administrator','developer','viewer')),
    email text NOT NULL, digest bytea NOT NULL UNIQUE, expires_at timestamptz NOT NULL,
    accepted_at timestamptz, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX invites_workspace ON invitations(workspace_id,created_at DESC);
ALTER TABLE providers ADD COLUMN disabled boolean NOT NULL DEFAULT false;
ALTER TABLE providers ADD COLUMN endpoint_name text;
ALTER TABLE providers DROP CONSTRAINT providers_backend_check, DROP CONSTRAINT provider_secret_kind;
ALTER TABLE providers ADD CHECK(backend IN ('openrouter','native','compatible'));
ALTER TABLE providers ADD CHECK(disabled OR backend='native' OR encrypted_key IS NOT NULL);
