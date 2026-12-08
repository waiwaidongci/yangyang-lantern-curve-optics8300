"""HTTP tests for /api/relabel-maps, with the models layer faked in memory."""
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from src.app import app
from src.security import current_user
from tests.fakes import Store, install, make_report, make_rows


@pytest.fixture
def client(monkeypatch):
    store = install(monkeypatch, Store())
    monkeypatch.setattr("src.routes.relabel.write_allowed", lambda *args, **kwargs: True)
    yield TestClient(app), store
    app.dependency_overrides.clear()


def as_role(role):
    app.dependency_overrides[current_user] = (
        lambda: {"id": uuid4(), "username": role, "role": role}
    )


def seed(store, count=5):
    original_rows = make_rows(count, "xy-fold")
    relabeled_rows = [dict(row, id=f"rl-{row['id']}") for row in original_rows]
    original = store.add_dataset("original.csv", original_rows)
    relabeled = store.add_dataset("relabeled.csv", relabeled_rows)
    run = store.add_run(original["id"], report=make_report(original_rows))
    store.add_review(run["id"])
    entries = [
        {"new_id": f"rl-{row['id']}", "old_id": row["id"], "credential": f"cred-{i:04d}"}
        for i, row in enumerate(original_rows)
    ]
    body = {
        "original_dataset_id": str(original["id"]),
        "relabeled_dataset_id": str(relabeled["id"]),
        "original_run_id": str(run["id"]),
        "entries": entries,
    }
    return body


def test_unauthenticated_requests_rejected(client):
    http, _ = client
    assert http.get("/api/relabel-maps").status_code == 401
    assert http.post("/api/relabel-maps", json={}).status_code == 401


def test_create_requires_analyst_role(client):
    http, store = client
    body = seed(store)
    as_role("reader")
    assert http.post("/api/relabel-maps", json=body).status_code == 403
    as_role("reviewer")
    assert http.post("/api/relabel-maps", json=body).status_code == 403
    as_role("analyst")
    assert http.post("/api/relabel-maps", json=body).status_code == 201


def test_request_validation(client):
    http, store = client
    body = seed(store)
    as_role("analyst")
    bad_credential = dict(body, entries=[dict(body["entries"][0], credential="bad cred!"), *body["entries"][1:]])
    assert http.post("/api/relabel-maps", json=bad_credential).status_code == 422
    extra = dict(body, unexpected=True)
    assert http.post("/api/relabel-maps", json=extra).status_code == 422
    empty = dict(body, entries=[])
    assert http.post("/api/relabel-maps", json=empty).status_code == 422


def test_full_relabel_flow_over_http(client):
    http, store = client
    body = seed(store)
    as_role("analyst")
    created = http.post("/api/relabel-maps", json=body)
    assert created.status_code == 201
    first = created.json()
    assert first["created"] is True

    # 同对照重跑：不重复、快速返回同一对照。
    again = http.post("/api/relabel-maps", json=body).json()
    assert again["created"] is False and again["id"] == first["id"]

    # 换签批的新 run 把家族判定打乱（改判来源）。
    relabeled_id = UUID(body["relabeled_dataset_id"])
    store.add_run(relabeled_id, report=make_report(
        store.datasets[relabeled_id]["rows"], family_of=lambda row: "F-scrambled",
    ))

    as_role("reader")
    detail = http.get(f"/api/relabel-maps/{first['id']}")
    assert detail.status_code == 200
    summary = detail.json()["summary"]
    assert summary["total"] == 5 and summary["carryover"] == 5 and summary["released"] == 5
    assert detail.json()["policy"]["pending"] == "hold_pending_only"

    page = http.get(f"/api/relabel-maps/{first['id']}/entries", params={"status": "carryover"})
    assert page.status_code == 200 and page.json()["total"] == 5
    item = page.json()["items"][0]
    assert item["release"] == "released_under_original_approval"
    assert item["overridden"] is True

    listed = http.get("/api/relabel-maps", params={"dataset_id": body["original_dataset_id"]})
    assert listed.status_code == 200 and len(listed.json()) == 1

    # 旧回执按原号可查。
    receipt = http.get(f"/api/relabel-maps/{first['id']}/receipts/xy-fold-003")
    assert receipt.status_code == 200
    data = receipt.json()
    assert data["record"]["fold_family"] == "F-XY-3"
    assert data["review"]["verdict"] == "approve"
    assert data["binding"]["new_id"] == "rl-xy-fold-003"
    assert http.get(f"/api/relabel-maps/{first['id']}/receipts/xy-fold-999").status_code == 404
    assert http.get(f"/api/relabel-maps/{uuid4()}").status_code == 404


def test_unbound_new_pattern_cannot_release_under_old_approval(client):
    http, store = client
    body = seed(store)
    body["entries"] = body["entries"][:4]  # 第 5 张新样无凭据
    as_role("analyst")
    mapping = http.post("/api/relabel-maps", json=body).json()
    page = http.get(f"/api/relabel-maps/{mapping['id']}/entries", params={"status": "pending"})
    assert page.json()["total"] == 1
    item = page.json()["items"][0]
    assert item["release"] == "withheld"
    assert item["old_id"] is None
