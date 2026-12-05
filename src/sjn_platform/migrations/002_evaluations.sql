CREATE TABLE evaluation_datasets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces,
    name varchar(100) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(workspace_id,id)
);
CREATE TABLE evaluation_dataset_items (
    dataset_id uuid NOT NULL REFERENCES evaluation_datasets,
    position integer NOT NULL,
    input text NOT NULL,
    expected jsonb NOT NULL,
    PRIMARY KEY(dataset_id,position)
);
CREATE TABLE evaluation_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    dataset_id uuid NOT NULL,
    deployment_id uuid NOT NULL,
    revision integer NOT NULL,
    actor_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'queued',
    total integer NOT NULL,
    exact_matches integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    heartbeat timestamptz,
    FOREIGN KEY(workspace_id,dataset_id) REFERENCES evaluation_datasets(workspace_id,id),
    FOREIGN KEY(workspace_id,deployment_id) REFERENCES deployments(workspace_id,id),
    FOREIGN KEY(deployment_id,revision) REFERENCES deployment_versions(deployment_id,revision)
);
CREATE INDEX evaluations_queue ON evaluation_runs(status,created_at);
CREATE INDEX evaluations_workspace ON evaluation_runs(workspace_id,created_at DESC);
CREATE TABLE evaluation_results (
    run_id uuid NOT NULL REFERENCES evaluation_runs,
    position integer NOT NULL,
    request_id uuid REFERENCES generation_requests,
    outcome text NOT NULL,
    exact_match boolean NOT NULL,
    elapsed_ms integer,
    PRIMARY KEY(run_id,position)
);
