"""换签对照：把换签批的每张纸样对照已批原批判定为沿用、改判或待核。

凭据证明同一纸样的方式：凭据是换签时打印在新标签上的唯一编码，服务侧再
比对新旧两行全部量测字段（指纹一致）来证实同一实物。凭据在对照内唯一，
两张同尺寸纸样也不得共用一个凭据；同一原号最多换出一个新号。
"""
import hashlib
import json


MEASURE_FIELDS = ("template_series", "span_mm", "collapsed_mm", "arc_after_open_mm", "edge_offset_mm")

CARRYOVER = "carryover"  # 沿用：凭据证实同一纸样，沿用旧家族判定与旧审批
REJUDGED = "rejudged"    # 改判：未绑定凭据，只能按换签批的新判定处理
PENDING = "pending"      # 待核：凭据缺失或无法证实同一纸样，需人工核对

RELEASED = "released_under_original_approval"
WITHHELD = "withheld"

# 待核时的放行权衡：仅暂扣对应纸样，其余先放行；下游可按 summary.pending 自行整批拦截。
POLICY = {
    "pending": "hold_pending_only",
    "carryover_requires": [
        "credential_bound",
        "credential_unique_per_map",
        "fingerprint_match",
        "original_run_approved",
    ],
    "unbound_release": "withheld",
}


def fingerprint(row):
    """纸样的实物身份：全部量测字段的规范哈希。两侧都来自已存批次，浮点表示一致。"""
    payload = {field: row[field] for field in MEASURE_FIELDS}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def entries_digest(entries):
    """对照条目的规范摘要，与顺序无关，用于同对照重跑的幂等判定。"""
    canonical = sorted((entry["new_id"], entry["old_id"], entry["credential"]) for entry in entries)
    return hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).hexdigest()


def classify_one(new_row, entry, old_row, old_record, new_record):
    """判定换签批中一张纸样的状态。entry 为 None 表示该新号未绑定凭据。"""
    item = {
        "new_id": new_row["id"], "old_id": None, "credential": None,
        "old_record": None, "new_record": new_record, "overridden": False,
    }
    if entry is None:
        # 未绑定新样不能借旧审批放行。
        if new_record is not None:
            status, reason = REJUDGED, "unbound_new_judgment"
        else:
            status, reason = PENDING, "unbound_no_credential"
    else:
        item.update(old_id=entry["old_id"], credential=entry["credential"])
        if old_row is None or fingerprint(old_row) != fingerprint(new_row):
            # 凭据无法证实同一纸样（量测指纹不一致），不得沿用旧家族。
            status, reason = PENDING, "fingerprint_mismatch"
        elif old_record is None:
            status, reason = PENDING, "original_record_missing"
        else:
            status, reason = CARRYOVER, "credential_verified"
            item["old_record"] = old_record
            item["overridden"] = bool(
                new_record is not None and new_record["fold_family"] != old_record["fold_family"]
            )
    item["status"] = status
    item["reason"] = reason
    item["release"] = RELEASED if status == CARRYOVER else WITHHELD
    return item


def classify(new_rows, entries, old_rows_by_id, old_records_by_id, new_records_by_id):
    """对换签批全部纸样给出回读，并汇总放行情况。"""
    by_new = {entry["new_id"]: entry for entry in entries}
    items = []
    counts = {CARRYOVER: 0, REJUDGED: 0, PENDING: 0}
    for new_row in new_rows:
        entry = by_new.get(new_row["id"])
        old_row = old_rows_by_id.get(entry["old_id"]) if entry else None
        old_record = old_records_by_id.get(entry["old_id"]) if entry else None
        item = classify_one(
            new_row, entry, old_row, old_record, new_records_by_id.get(new_row["id"]),
        )
        counts[item["status"]] += 1
        items.append(item)
    bound_old = {entry["old_id"] for entry in entries}
    summary = {
        "total": len(items),
        **counts,
        "released": counts[CARRYOVER],
        "withheld": counts[REJUDGED] + counts[PENDING],
        "originals_total": len(old_rows_by_id),
        "originals_unbound": sum(1 for old_id in old_rows_by_id if old_id not in bound_old),
    }
    return items, summary
