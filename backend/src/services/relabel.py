from src.database import pool
from src.domain import relabel as domain
from src.enums import RunState, Verdict
from src.errors import Problem
from src.models import audit, datasets, relabel as maps, reviews, runs


def _dataset_or_404(conn, dataset_id):
    dataset = datasets.retrieve(conn, dataset_id)
    if dataset is None:
        raise Problem(404, "dataset_missing", "Observation batch was not found.")
    return dataset


def create(data, actor_id):
    if data.original_dataset_id == data.relabeled_dataset_id:
        raise Problem(422, "relabel_same_dataset", "Original and relabeled batches must differ.")
    entries = [entry.model_dump() for entry in data.entries]
    for field, code in (("new_id", "entries_duplicate_new_id"), ("old_id", "entries_duplicate_old_id"), ("credential", "credential_shared")):
        values = [entry[field] for entry in entries]
        if len(set(values)) != len(values):
            raise Problem(422, code, f"Each entry must use a distinct {field}; duplicates are not allowed.")
    digest = domain.entries_digest(entries)
    with pool.connection() as conn:
        original = _dataset_or_404(conn, data.original_dataset_id)
        relabeled = _dataset_or_404(conn, data.relabeled_dataset_id)
        run = runs.retrieve(conn, data.original_run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        if run["dataset_id"] != data.original_dataset_id:
            raise Problem(409, "run_dataset_mismatch", "The run does not belong to the original batch.")
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "Carryover requires a successful original run.")
        review = reviews.retrieve(conn, data.original_run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "original_run_not_approved", "Carryover requires an approved original run.")
        original_ids = {row["id"] for row in original["rows"]}
        relabeled_ids = {row["id"] for row in relabeled["rows"]}
        unknown_old = sorted({entry["old_id"] for entry in entries} - original_ids)
        if unknown_old:
            raise Problem(422, "unknown_old_id", f"Original batch has no such ids: {unknown_old[:3]}.")
        unknown_new = sorted({entry["new_id"] for entry in entries} - relabeled_ids)
        if unknown_new:
            raise Problem(422, "unknown_new_id", f"Relabeled batch has no such ids: {unknown_new[:3]}.")
        existing = maps.by_natural_key(
            conn, data.original_dataset_id, data.relabeled_dataset_id, data.original_run_id,
        )
        if existing is None:
            existing = maps.insert_map(
                conn, data.original_dataset_id, data.relabeled_dataset_id,
                data.original_run_id, digest, actor_id,
            )
            if existing is not None:
                maps.insert_entries(conn, existing["id"], entries)
                audit.record(conn, actor_id, "relabel.created", existing["id"], {
                    "original_dataset_id": str(data.original_dataset_id),
                    "relabeled_dataset_id": str(data.relabeled_dataset_id),
                    "original_run_id": str(data.original_run_id),
                    "entries": len(entries),
                })
                return {**existing, "created": True}
            # A concurrent request created the mapping first; fall through to the idempotent read.
            existing = maps.by_natural_key(
                conn, data.original_dataset_id, data.relabeled_dataset_id, data.original_run_id,
            )
            if existing is None:
                raise Problem(409, "relabel_map_conflict", "Concurrent mapping changed; retry the request.")
        if existing["entries_sha256"] != digest:
            raise Problem(409, "relabel_map_conflict", "A different mapping already binds these batches and run.")
        return {**existing, "created": False}


def _readback(conn, mapping):
    original = _dataset_or_404(conn, mapping["original_dataset_id"])
    relabeled = _dataset_or_404(conn, mapping["relabeled_dataset_id"])
    run = runs.retrieve(conn, mapping["original_run_id"])
    entries = maps.entries(conn, mapping["id"])
    relabeled_run = runs.latest_succeeded_for_dataset(conn, mapping["relabeled_dataset_id"])
    old_records = {row["id"]: row for row in run["report"]["artifact"]["records"]}
    new_records = {}
    if relabeled_run is not None:
        new_records = {row["id"]: row for row in relabeled_run["report"]["artifact"]["records"]}
    items, summary = domain.classify(
        relabeled["rows"], entries,
        {row["id"]: row for row in original["rows"]}, old_records, new_records,
    )
    return {
        **{key: mapping[key] for key in ("id", "original_dataset_id", "relabeled_dataset_id", "original_run_id", "created_at")},
        "policy": domain.POLICY,
        "summary": summary,
        "relabeled_run_id": relabeled_run["id"] if relabeled_run else None,
        "_items": items,
    }


def detail(map_id):
    with pool.connection() as conn:
        mapping = maps.retrieve(conn, map_id)
        if mapping is None:
            raise Problem(404, "relabel_map_missing", "Relabel mapping was not found.")
        readback = _readback(conn, mapping)
    readback.pop("_items")
    return readback


def entries(map_id, status, limit, offset):
    with pool.connection() as conn:
        mapping = maps.retrieve(conn, map_id)
        if mapping is None:
            raise Problem(404, "relabel_map_missing", "Relabel mapping was not found.")
        items = _readback(conn, mapping)["_items"]
    if status is not None:
        items = [item for item in items if item["status"] == status.value]
    return {"items": items[offset:offset + limit], "total": len(items)}


def list_maps(dataset_id, limit, offset):
    with pool.connection() as conn:
        return maps.latest(conn, dataset_id, limit, offset)


def receipt(map_id, old_id):
    with pool.connection() as conn:
        mapping = maps.retrieve(conn, map_id)
        if mapping is None:
            raise Problem(404, "relabel_map_missing", "Relabel mapping was not found.")
        original = _dataset_or_404(conn, mapping["original_dataset_id"])
        old_rows = {row["id"]: row for row in original["rows"]}
        if old_id not in old_rows:
            raise Problem(404, "original_id_missing", "The original batch has no such id.")
        run = runs.retrieve(conn, mapping["original_run_id"])
        review = reviews.retrieve(conn, mapping["original_run_id"])
        record = next(
            (row for row in run["report"]["artifact"]["records"] if row["id"] == old_id), None,
        )
        binding = maps.entry_by_old(conn, map_id, old_id)
        if binding is not None:
            relabeled = _dataset_or_404(conn, mapping["relabeled_dataset_id"])
            new_row = next(row for row in relabeled["rows"] if row["id"] == binding["new_id"])
            relabeled_run = runs.latest_succeeded_for_dataset(conn, mapping["relabeled_dataset_id"])
            new_record = None
            if relabeled_run is not None:
                new_record = next(
                    (row for row in relabeled_run["report"]["artifact"]["records"] if row["id"] == binding["new_id"]),
                    None,
                )
            item = domain.classify_one(new_row, binding, old_rows[old_id], record, new_record)
            binding = {**binding, "status": item["status"], "release": item["release"]}
        return {
            "old_id": old_id,
            "original_dataset_id": mapping["original_dataset_id"],
            "original_run_id": mapping["original_run_id"],
            "record": record,
            "review": review,
            "binding": binding,
        }
