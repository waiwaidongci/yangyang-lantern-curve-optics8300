"""Pure-logic tests for the relabel classification (沿用/改判/待核)."""
import time

from src.domain import relabel


def row(pid, series="XY-1", span=210.0, collapsed=19.0, arc=240.0, offset=1.0):
    return {
        "id": pid, "template_series": series, "span_mm": span,
        "collapsed_mm": collapsed, "arc_after_open_mm": arc, "edge_offset_mm": offset,
    }


def record(pid, family="F1"):
    return {"id": pid, "fold_family": family, "review": False, "support_ratio": 0.4}


def test_fingerprint_ignores_id_and_key_order():
    first = row("old-1")
    second = dict(reversed(list(row("new-1").items())))
    assert relabel.fingerprint(first) == relabel.fingerprint(second)


def test_fingerprint_changes_with_any_measurement():
    base = row("a")
    for field in relabel.MEASURE_FIELDS:
        changed = dict(base)
        changed[field] = "XY-9" if field == "template_series" else base[field] + 0.5
        assert relabel.fingerprint(changed) != relabel.fingerprint(base)


def test_entries_digest_is_order_independent_and_sensitive():
    entries = [
        {"new_id": "n1", "old_id": "o1", "credential": "cred-0001"},
        {"new_id": "n2", "old_id": "o2", "credential": "cred-0002"},
    ]
    assert relabel.entries_digest(entries) == relabel.entries_digest(list(reversed(entries)))
    changed = [dict(entries[0], credential="cred-9999"), entries[1]]
    assert relabel.entries_digest(changed) != relabel.entries_digest(entries)


def test_carryover_when_credential_proves_same_pattern():
    old = row("old-1")
    new = row("new-1")
    items, summary = relabel.classify(
        [new], [{"new_id": "new-1", "old_id": "old-1", "credential": "cred-0001"}],
        {"old-1": old}, {"old-1": record("old-1", "F2")}, {},
    )
    assert items[0]["status"] == relabel.CARRYOVER
    assert items[0]["release"] == relabel.RELEASED
    assert items[0]["old_record"]["fold_family"] == "F2"
    assert summary["carryover"] == 1 and summary["released"] == 1


def test_carryover_overrides_scrambled_new_judgment():
    old = row("old-1")
    new = row("new-1")
    items, _ = relabel.classify(
        [new], [{"new_id": "new-1", "old_id": "old-1", "credential": "cred-0001"}],
        {"old-1": old}, {"old-1": record("old-1", "F2")}, {"new-1": record("new-1", "F9")},
    )
    assert items[0]["status"] == relabel.CARRYOVER
    assert items[0]["overridden"] is True
    assert items[0]["old_record"]["fold_family"] == "F2"


def test_fingerprint_mismatch_is_pending_not_carryover():
    old = row("old-1", span=333.0)
    new = row("new-1", span=210.0)
    items, summary = relabel.classify(
        [new], [{"new_id": "new-1", "old_id": "old-1", "credential": "cred-0001"}],
        {"old-1": old}, {"old-1": record("old-1")}, {},
    )
    assert items[0]["status"] == relabel.PENDING
    assert items[0]["reason"] == "fingerprint_mismatch"
    assert items[0]["release"] == relabel.WITHHELD
    assert items[0]["old_record"] is None
    assert summary["pending"] == 1 and summary["withheld"] == 1


def test_unbound_new_pattern_is_rejudged_or_pending_never_released():
    new = row("new-1")
    items, _ = relabel.classify([new], [], {"old-1": row("old-1")}, {}, {"new-1": record("new-1", "F3")})
    assert items[0]["status"] == relabel.REJUDGED
    assert items[0]["release"] == relabel.WITHHELD
    items, summary = relabel.classify([new], [], {"old-1": row("old-1")}, {}, {})
    assert items[0]["status"] == relabel.PENDING
    assert items[0]["reason"] == "unbound_no_credential"
    assert items[0]["release"] == relabel.WITHHELD
    assert summary["originals_unbound"] == 1


def test_same_size_twins_each_need_own_credential():
    twin_old_a, twin_old_b = row("old-1"), row("old-2")
    twin_new_a, twin_new_b = row("new-1"), row("new-2")
    entries = [
        {"new_id": "new-1", "old_id": "old-1", "credential": "cred-0001"},
        {"new_id": "new-2", "old_id": "old-2", "credential": "cred-0002"},
    ]
    items, summary = relabel.classify(
        [twin_new_a, twin_new_b], entries,
        {"old-1": twin_old_a, "old-2": twin_old_b},
        {"old-1": record("old-1", "F1"), "old-2": record("old-2", "F2")}, {},
    )
    assert [item["status"] for item in items] == [relabel.CARRYOVER, relabel.CARRYOVER]
    assert {item["old_record"]["fold_family"] for item in items} == {"F1", "F2"}
    assert summary["carryover"] == 2


def test_classify_180_patterns_is_deterministic_and_fast():
    old_rows = {f"old-{i:03d}": row(f"old-{i:03d}", span=100.0 + i) for i in range(180)}
    new_rows = [row(f"new-{i:03d}", span=100.0 + i) for i in range(180)]
    entries = [
        {"new_id": f"new-{i:03d}", "old_id": f"old-{i:03d}", "credential": "cred-%04d" % i}
        for i in range(180)
    ]
    old_records = {pid: record(pid, f"F{i % 3}") for i, pid in enumerate(old_rows)}
    new_records = {r["id"]: record(r["id"], "F9") for r in new_rows}
    started = time.monotonic()
    first = relabel.classify(new_rows, entries, old_rows, old_records, new_records)
    second = relabel.classify(new_rows, entries, old_rows, old_records, new_records)
    elapsed = time.monotonic() - started
    assert elapsed < 3.0
    assert first == second
    items, summary = first
    assert summary["total"] == 180 and summary["carryover"] == 180
    assert all(item["overridden"] for item in items)
