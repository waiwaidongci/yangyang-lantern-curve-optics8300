"""180 张纸样换签乱序的实景演练：真实算法跑两批，对照回读把改判纠正回旧家族。"""
import random
import time

from src.domain import algorithm, fixture, relabel
from src.domain.contract import Parameters


def test_scrambled_relabel_scenario_with_real_algorithm():
    rows = fixture.sample_rows()
    assert len(rows) == 180
    original_report = algorithm.evaluate(rows, Parameters())

    # 换签重导：同一批纸样，新编号乱序分配。
    new_ids = [f"rl-{i:03d}" for i in range(len(rows))]
    random.Random(11).shuffle(new_ids)
    relabeled_rows = [dict(row, id=new_ids[i]) for i, row in enumerate(rows)]
    random.Random(3).shuffle(relabeled_rows)
    relabeled_report = algorithm.evaluate(relabeled_rows, Parameters())

    old_records = {record["id"]: record for record in original_report["records"]}
    new_records = {record["id"]: record for record in relabeled_report["records"]}
    rejudged_by_scramble = [
        i for i, row in enumerate(rows)
        if old_records[row["id"]]["fold_family"] != new_records[new_ids[i]]["fold_family"]
    ]
    assert rejudged_by_scramble, "scrambled ids should re-judge some patterns"

    entries = [
        {"new_id": new_ids[i], "old_id": row["id"], "credential": f"tag-{i:04d}-xyr"}
        for i, row in enumerate(rows)
    ]
    started = time.monotonic()
    items, summary = relabel.classify(
        relabeled_rows, entries,
        {row["id"]: row for row in rows}, old_records, new_records,
    )
    elapsed = time.monotonic() - started

    # 全部沿用旧家族，乱序造成的改判被凭据纠正，且都按旧审批放行。
    assert elapsed < 3.0
    assert summary == {
        "total": 180, "carryover": 180, "rejudged": 0, "pending": 0,
        "released": 180, "withheld": 0, "originals_total": 180, "originals_unbound": 0,
    }
    by_new = {item["new_id"]: item for item in items}
    for i, row in enumerate(rows):
        item = by_new[new_ids[i]]
        assert item["status"] == relabel.CARRYOVER
        assert item["release"] == relabel.RELEASED
        assert item["old_record"]["fold_family"] == old_records[row["id"]]["fold_family"]
        assert item["overridden"] == (i in rejudged_by_scramble)

    # 抽掉一张的凭据：该张只能按新判定改判且暂扣，不得借旧审批放行。
    entries_minus_one = [entry for entry in entries if entry["old_id"] != rows[0]["id"]]
    items, summary = relabel.classify(
        relabeled_rows, entries_minus_one,
        {row["id"]: row for row in rows}, old_records, new_records,
    )
    dropped = {item["new_id"]: item for item in items}[new_ids[0]]
    assert dropped["status"] == relabel.REJUDGED
    assert dropped["release"] == relabel.WITHHELD
    assert summary["carryover"] == 179 and summary["rejudged"] == 1
    assert summary["released"] == 179 and summary["withheld"] == 1
    assert summary["originals_unbound"] == 1
