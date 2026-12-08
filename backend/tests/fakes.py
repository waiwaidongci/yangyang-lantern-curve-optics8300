"""In-memory stand-ins for the models layer, so services and routes can be
exercised without a live PostgreSQL. Each fake mirrors the signature of the
real function in src/models/."""
import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4


class FakePool:
    @contextmanager
    def connection(self):
        yield object()


def _now():
    return datetime.now(timezone.utc)


class Store:
    def __init__(self):
        self.datasets = {}
        self.runs = {}
        self.reviews = {}
        self.maps = {}
        self.entries = {}
        self.audit = []

    def add_dataset(self, name, rows):
        checksum = hashlib.sha256(
            json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        dataset = {
            "id": uuid4(), "name": name, "checksum": checksum, "rows": rows,
            "row_count": len(rows), "created_by": None, "created_at": _now(),
        }
        self.datasets[dataset["id"]] = dataset
        return dataset

    def add_run(self, dataset_id, report=None, state="succeeded"):
        run = {
            "id": uuid4(), "dataset_id": dataset_id, "created_by": uuid4(),
            "state": state, "request_key": None, "parameters": {"xi": 0.07},
            "attempts": 1, "claim_token": None, "lease_until": None,
            "report": report, "failure": None, "created_at": _now(), "finished_at": _now(),
        }
        self.runs[run["id"]] = run
        return run

    def add_review(self, run_id, verdict="approve"):
        review = {
            "run_id": run_id, "verdict": verdict, "reviewer": "reviewer",
            "note": "demo review note", "created_at": _now(),
        }
        self.reviews[run_id] = review
        return review

    # ---- fakes for src.models functions -------------------------------------
    def datasets_retrieve(self, conn, dataset_id):
        return self.datasets.get(dataset_id)

    def runs_retrieve(self, conn, run_id, lock=False):
        return self.runs.get(run_id)

    def runs_latest_succeeded(self, conn, dataset_id):
        candidates = [
            run for run in self.runs.values()
            if run["dataset_id"] == dataset_id and run["state"] == "succeeded"
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda run: (run["created_at"], run["id"].int))

    def reviews_retrieve(self, conn, run_id):
        return self.reviews.get(run_id)

    def maps_insert(self, conn, original_id, relabeled_id, run_id, digest, actor_id):
        if self.maps_by_natural_key(conn, original_id, relabeled_id, run_id) is not None:
            return None
        mapping = {
            "id": uuid4(), "original_dataset_id": original_id,
            "relabeled_dataset_id": relabeled_id, "original_run_id": run_id,
            "entries_sha256": digest, "created_by": actor_id, "created_at": _now(),
        }
        self.maps[mapping["id"]] = mapping
        self.entries[mapping["id"]] = []
        return mapping

    def maps_by_natural_key(self, conn, original_id, relabeled_id, run_id):
        for mapping in self.maps.values():
            if (
                mapping["original_dataset_id"] == original_id
                and mapping["relabeled_dataset_id"] == relabeled_id
                and mapping["original_run_id"] == run_id
            ):
                return mapping
        return None

    def maps_retrieve(self, conn, map_id):
        return self.maps.get(map_id)

    def maps_latest(self, conn, dataset_id, limit, offset):
        maps = sorted(self.maps.values(), key=lambda m: (m["created_at"], m["id"].int), reverse=True)
        if dataset_id is not None:
            maps = [
                m for m in maps
                if m["original_dataset_id"] == dataset_id or m["relabeled_dataset_id"] == dataset_id
            ]
        return maps[offset:offset + limit]

    def maps_insert_entries(self, conn, map_id, entries):
        stored = self.entries[map_id]
        new_ids = {e["new_id"] for e in stored}
        old_ids = {e["old_id"] for e in stored}
        credentials = {e["credential"] for e in stored}
        for entry in entries:
            assert entry["new_id"] not in new_ids, "duplicate new_id"
            assert entry["old_id"] not in old_ids, "duplicate old_id"
            assert entry["credential"] not in credentials, "shared credential"
            stored.append(dict(entry))

    def maps_entries(self, conn, map_id):
        return sorted(self.entries[map_id], key=lambda e: e["new_id"])

    def maps_entry_by_old(self, conn, map_id, old_id):
        for entry in self.entries[map_id]:
            if entry["old_id"] == old_id:
                return dict(entry)
        return None

    def audit_record(self, conn, actor_id, action, resource, details):
        self.audit.append({"actor_id": actor_id, "action": action, "resource": str(resource), "details": details})


def install(monkeypatch, store):
    """Patch every models function the relabel service touches, plus the pool."""
    monkeypatch.setattr("src.services.relabel.pool", FakePool())
    monkeypatch.setattr("src.models.datasets.retrieve", store.datasets_retrieve)
    monkeypatch.setattr("src.models.runs.retrieve", store.runs_retrieve)
    monkeypatch.setattr("src.models.runs.latest_succeeded_for_dataset", store.runs_latest_succeeded)
    monkeypatch.setattr("src.models.reviews.retrieve", store.reviews_retrieve)
    monkeypatch.setattr("src.models.relabel.insert_map", store.maps_insert)
    monkeypatch.setattr("src.models.relabel.by_natural_key", store.maps_by_natural_key)
    monkeypatch.setattr("src.models.relabel.retrieve", store.maps_retrieve)
    monkeypatch.setattr("src.models.relabel.latest", store.maps_latest)
    monkeypatch.setattr("src.models.relabel.insert_entries", store.maps_insert_entries)
    monkeypatch.setattr("src.models.relabel.entries", store.maps_entries)
    monkeypatch.setattr("src.models.relabel.entry_by_old", store.maps_entry_by_old)
    monkeypatch.setattr("src.models.audit.record", store.audit_record)
    return store


def make_report(rows, family_of=None):
    family_of = family_of or (lambda row: f"F-{row['template_series']}")
    records = [
        {
            "id": row["id"], "template_series": row["template_series"],
            "fold_family": family_of(row), "closest_family": family_of(row),
            "family_exemplar_id": rows[0]["id"], "is_exemplar": False,
            "edge_offset_mm": row["edge_offset_mm"], "arc_after_open_mm": row["arc_after_open_mm"],
            "support_ratio": 0.5, "review": False,
        }
        for row in rows
    ]
    return {
        "dataset_sha256": hashlib.sha256(b"demo").hexdigest(),
        "observations": len(rows),
        "metrics": {"holdout_supported_share": 0.9},
        "diagnostics": {},
        "handoff": {"review_ids": []},
        "artifact": {"columns": list(records[0]), "records": records},
    }


def make_rows(count, prefix="xy-fold"):
    return [
        {
            "id": f"{prefix}-{i + 1:03d}", "template_series": f"XY-{i % 6 + 1}",
            "span_mm": 210.0 + i, "collapsed_mm": 19.0 + i / 10,
            "arc_after_open_mm": 240.0 + i, "edge_offset_mm": 1.0 + i / 100,
        }
        for i in range(count)
    ]
