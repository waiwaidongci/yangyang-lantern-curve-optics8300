CREATE TABLE relabel_maps (
    id uuid PRIMARY KEY,
    original_dataset_id uuid NOT NULL REFERENCES datasets(id),
    relabeled_dataset_id uuid NOT NULL REFERENCES datasets(id),
    original_run_id uuid NOT NULL REFERENCES runs(id),
    entries_sha256 char(64) NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (original_dataset_id, relabeled_dataset_id, original_run_id)
);
CREATE TABLE relabel_entries (
    map_id uuid NOT NULL REFERENCES relabel_maps(id),
    new_id text NOT NULL,
    old_id text NOT NULL,
    credential text NOT NULL,
    PRIMARY KEY (map_id, new_id),
    UNIQUE (map_id, old_id),
    UNIQUE (map_id, credential)
);
