"""Service-layer tests for the relabel mapping, using in-memory model fakes."""
import time
from uuid import uuid4

import pytest

from src.enums import RelabelStatus
from src.errors import Problem
from src.schemas.relabel import MapInput
from src.services import relabel
from tests.fakes import Store, install, make_report, make_rows


@pytest.fixture
def store(monkeypatch):
    return install(monkeypatch, Store())


def scenario(store, count=5, approved=True, run_state="succeeded", with_relabeled_run=False):
    original_rows = make_rows(count, "xy-fold")
    relabeled_rows = [dict(row, id=f"rl-{row['id']}") for row in original_rows]
    original = store.add_dataset("original.csv", original_rows)
    relabeled = store.add_dataset("relabeled.csv", relabeled_rows)
    run = store.add_run(original["id"], report=make_report(original_rows), state=run_state)
    if approved:
        store.add_review(run["id"])
    relabeled_run = None
    if with_relabeled_run:
        relabeled_run = store.add_run(
            relabeled["id"], report=make_report(relabeled_rows, family_of=lambda row: "F-scrambled"),
        )
    entries = [
        {"new_id": f"rl-{row['id']}", "old_id": row["id"], "credential": f"cred-{i:04d}"}
        for i, row in enumerate(original_rows)
    ]
    return original, relabeled, run, relabeled_run, entries


def payload(original, relabeled, run, entries):
    return MapInput(
        original_dataset_id=original["id"], relabeled_dataset_id=relabeled["id"],
        original_run_id=run["id"], entries=entries,
    )


def problem_codes(error):
    return error.value.status, error.value.code


def test_create_then_identical_resubmit_is_idempotent(store):
    original, relabeled, run, _, entries = scenario(store)
    actor = uuid4()
    first = relabel.create(payload(original, relabeled, run, entries), actor)
    assert first["created"] is True
    again = relabel.create(payload(original, relabeled, run, entries), actor)
    assert again["created"] is False
    assert again["id"] == first["id"]
    assert len(store.maps) == 1
    assert len(store.entries[first["id"]]) == len(entries)
    assert len(store.audit) == 1 and store.audit[0]["action"] == "relabel.created"


def test_same_natural_key_with_different_entries_conflicts(store):
    original, relabeled, run, _, entries = scenario(store)
    relabel.create(payload(original, relabeled, run, entries), uuid4())
    changed = [dict(entry, credential="cred-9999") if i == 0 else entry for i, entry in enumerate(entries)]
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, changed), uuid4())
    assert problem_codes(error) == (409, "relabel_map_conflict")


def test_same_size_twins_may_not_share_one_credential(store):
    original, relabeled, run, _, entries = scenario(store)
    # 两张同尺寸纸样：量测完全相同，仍不得共用一个凭据。
    relabeled_rows = store.datasets[relabeled["id"]]["rows"]
    relabeled_rows[1] = dict(relabeled_rows[0], id=relabeled_rows[1]["id"])
    entries[1] = dict(entries[1], credential=entries[0]["credential"])
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, entries), uuid4())
    assert problem_codes(error) == (422, "credential_shared")


def test_duplicate_old_or_new_ids_rejected(store):
    original, relabeled, run, _, entries = scenario(store)
    doubled_old = [dict(entry, old_id=entries[0]["old_id"]) if i == 1 else entry for i, entry in enumerate(entries)]
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, doubled_old), uuid4())
    assert problem_codes(error) == (422, "entries_duplicate_old_id")
    doubled_new = [dict(entry, new_id=entries[0]["new_id"]) if i == 1 else entry for i, entry in enumerate(entries)]
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, doubled_new), uuid4())
    assert problem_codes(error) == (422, "entries_duplicate_new_id")


def test_unknown_ids_rejected(store):
    original, relabeled, run, _, entries = scenario(store)
    bad_old = [dict(entries[0], old_id="xy-fold-999"), *entries[1:]]
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, bad_old), uuid4())
    assert problem_codes(error) == (422, "unknown_old_id")
    bad_new = [dict(entries[0], new_id="rl-xy-fold-999"), *entries[1:]]
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, bad_new), uuid4())
    assert problem_codes(error) == (422, "unknown_new_id")


def test_carryover_requires_approved_succeeded_run_of_original_batch(store):
    original, relabeled, run, _, entries = scenario(store, approved=False)
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, entries), uuid4())
    assert problem_codes(error) == (409, "original_run_not_approved")

    store.add_review(run["id"], verdict="reject")
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, run, entries), uuid4())
    assert problem_codes(error) == (409, "original_run_not_approved")

    original2, relabeled2, run2, _, entries2 = scenario(store, run_state="queued")
    with pytest.raises(Problem) as error:
        relabel.create(payload(original2, relabeled2, run2, entries2), uuid4())
    assert problem_codes(error) == (409, "run_not_complete")

    other_run = store.add_run(relabeled["id"], report=make_report(make_rows(5, "xy-fold")))
    store.add_review(other_run["id"])
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, relabeled, other_run, entries), uuid4())
    assert problem_codes(error) == (409, "run_dataset_mismatch")


def test_same_dataset_and_missing_records_rejected(store):
    original, relabeled, run, _, entries = scenario(store)
    with pytest.raises(Problem) as error:
        relabel.create(payload(original, original, run, entries), uuid4())
    assert problem_codes(error) == (422, "relabel_same_dataset")
    with pytest.raises(Problem) as error:
        missing_run = MapInput(
            original_dataset_id=original["id"], relabeled_dataset_id=relabeled["id"],
            original_run_id=uuid4(), entries=entries,
        )
        relabel.create(missing_run, uuid4())
    assert problem_codes(error) == (404, "run_missing")
    data = payload(original, relabeled, run, entries)
    data = MapInput(
        original_dataset_id=uuid4(), relabeled_dataset_id=data.relabeled_dataset_id,
        original_run_id=data.original_run_id, entries=data.entries,
    )
    with pytest.raises(Problem) as error:
        relabel.create(data, uuid4())
    assert problem_codes(error) == (404, "dataset_missing")


def mixed_map(store):
    """5 张：3 沿用、1 指纹不符待核、1 未绑定改判。"""
    original, relabeled, run, relabeled_run, entries = scenario(store, with_relabeled_run=True)
    relabeled_rows = store.datasets[relabeled["id"]]["rows"]
    relabeled_rows[3] = dict(relabeled_rows[3], span_mm=relabeled_rows[3]["span_mm"] + 5.0)
    entries = entries[:4]  # 第 5 张新样不绑定凭据
    mapping = relabel.create(payload(original, relabeled, run, entries), uuid4())
    return mapping, run, relabeled_run


def test_detail_readback_summary_and_policy(store):
    mapping, run, relabeled_run = mixed_map(store)
    detail = relabel.detail(mapping["id"])
    assert detail["summary"] == {
        "total": 5, "carryover": 3, "rejudged": 1, "pending": 1,
        "released": 3, "withheld": 2, "originals_total": 5, "originals_unbound": 1,
    }
    assert detail["policy"]["pending"] == "hold_pending_only"
    assert detail["relabeled_run_id"] == relabeled_run["id"]
    with pytest.raises(Problem) as error:
        relabel.detail(uuid4())
    assert problem_codes(error) == (404, "relabel_map_missing")


def test_entries_readback_filter_and_release_states(store):
    mapping, _, _ = mixed_map(store)
    page = relabel.entries(mapping["id"], None, 200, 0)
    assert page["total"] == 5
    by_status = {}
    for item in page["items"]:
        by_status.setdefault(item["status"], []).append(item)
    assert len(by_status["carryover"]) == 3
    carry = by_status["carryover"][0]
    assert carry["release"] == "released_under_original_approval"
    assert carry["overridden"] is True  # 换签批的新判定被旧家族覆盖
    assert carry["old_record"]["fold_family"].startswith("F-XY")
    rejudged = by_status["rejudged"][0]
    assert rejudged["reason"] == "unbound_new_judgment"
    assert rejudged["release"] == "withheld"  # 未绑定新样不能借旧审批放行
    pending = by_status["pending"][0]
    assert pending["reason"] == "fingerprint_mismatch"
    assert pending["release"] == "withheld"
    only_pending = relabel.entries(mapping["id"], RelabelStatus.PENDING, 200, 0)
    assert only_pending["total"] == 1 and only_pending["items"][0]["status"] == "pending"
    sliced = relabel.entries(mapping["id"], None, 2, 4)
    assert sliced["total"] == 5 and len(sliced["items"]) == 1


def test_unbound_without_relabeled_run_is_pending_and_withheld(store):
    original, relabeled, run, _, entries = scenario(store)  # 换签批没有新 run
    mapping = relabel.create(payload(original, relabeled, run, entries[:4]), uuid4())
    page = relabel.entries(mapping["id"], RelabelStatus.PENDING, 200, 0)
    assert page["total"] == 1
    item = page["items"][0]
    assert item["reason"] == "unbound_no_credential"
    assert item["release"] == "withheld"
    assert item["old_id"] is None


def test_receipt_lookup_by_original_number(store):
    mapping, run, _ = mixed_map(store)
    receipt = relabel.receipt(mapping["id"], "xy-fold-001")
    assert receipt["original_run_id"] == run["id"]
    assert receipt["record"]["id"] == "xy-fold-001"
    assert receipt["record"]["fold_family"] == "F-XY-1"
    assert receipt["review"]["verdict"] == "approve"
    assert receipt["binding"]["new_id"] == "rl-xy-fold-001"
    assert receipt["binding"]["status"] == "carryover"
    assert receipt["binding"]["release"] == "released_under_original_approval"
    unbound = relabel.receipt(mapping["id"], "xy-fold-005")
    assert unbound["binding"] is None  # 原号未换出，回执仍可按原号查
    with pytest.raises(Problem) as error:
        relabel.receipt(mapping["id"], "xy-fold-999")
    assert problem_codes(error) == (404, "original_id_missing")
    with pytest.raises(Problem) as error:
        relabel.receipt(uuid4(), "xy-fold-001")
    assert problem_codes(error) == (404, "relabel_map_missing")


def test_list_maps_with_dataset_filter(store):
    original, relabeled, run, _, entries = scenario(store)
    first = relabel.create(payload(original, relabeled, run, entries), uuid4())
    second_run = store.add_run(original["id"], report=make_report(store.datasets[original["id"]]["rows"]))
    store.add_review(second_run["id"])
    relabel.create(payload(original, relabeled, second_run, entries), uuid4())
    assert len(relabel.list_maps(None, 30, 0)) == 2
    assert len(relabel.list_maps(original["id"], 30, 0)) == 2
    assert len(relabel.list_maps(relabeled["id"], 30, 0)) == 2
    assert relabel.list_maps(uuid4(), 30, 0) == []
    assert len(relabel.list_maps(None, 1, 1)) == 1


def test_create_resubmit_and_readback_180_patterns_under_3_seconds(store):
    original, relabeled, run, relabeled_run, entries = scenario(store, count=180, with_relabeled_run=True)
    started = time.monotonic()
    mapping = relabel.create(payload(original, relabeled, run, entries), uuid4())
    again = relabel.create(payload(original, relabeled, run, entries), uuid4())
    detail = relabel.detail(mapping["id"])
    page = relabel.entries(mapping["id"], None, 500, 0)
    elapsed = time.monotonic() - started
    assert again["created"] is False and again["id"] == mapping["id"]
    assert len(store.entries[mapping["id"]]) == 180  # 同对照重跑不重复
    assert detail["summary"]["carryover"] == 180
    assert page["total"] == 180
    assert elapsed < 3.0
