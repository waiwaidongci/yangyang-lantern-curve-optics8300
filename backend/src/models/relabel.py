from uuid import uuid4


SUMMARY = "id, original_dataset_id, relabeled_dataset_id, original_run_id, entries_sha256, created_by, created_at"


def insert_map(conn, original_dataset_id, relabeled_dataset_id, original_run_id, digest, actor_id):
    return conn.execute(
        f"""INSERT INTO relabel_maps(id,original_dataset_id,relabeled_dataset_id,original_run_id,entries_sha256,created_by)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT(original_dataset_id,relabeled_dataset_id,original_run_id) DO NOTHING
        RETURNING {SUMMARY}""",
        (uuid4(), original_dataset_id, relabeled_dataset_id, original_run_id, digest, actor_id),
    ).fetchone()


def by_natural_key(conn, original_dataset_id, relabeled_dataset_id, original_run_id):
    return conn.execute(
        f"""SELECT {SUMMARY} FROM relabel_maps
        WHERE original_dataset_id=%s AND relabeled_dataset_id=%s AND original_run_id=%s""",
        (original_dataset_id, relabeled_dataset_id, original_run_id),
    ).fetchone()


def retrieve(conn, map_id):
    return conn.execute(f"SELECT {SUMMARY} FROM relabel_maps WHERE id=%s", (map_id,)).fetchone()


def latest(conn, dataset_id, limit, offset):
    if dataset_id is None:
        return conn.execute(
            f"SELECT {SUMMARY} FROM relabel_maps ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
            (limit, offset),
        ).fetchall()
    return conn.execute(
        f"""SELECT {SUMMARY} FROM relabel_maps
        WHERE original_dataset_id=%s OR relabeled_dataset_id=%s
        ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
        (dataset_id, dataset_id, limit, offset),
    ).fetchall()


def insert_entries(conn, map_id, entries):
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO relabel_entries(map_id,new_id,old_id,credential) VALUES (%s,%s,%s,%s)",
            [(map_id, entry["new_id"], entry["old_id"], entry["credential"]) for entry in entries],
        )


def entries(conn, map_id):
    return conn.execute(
        "SELECT new_id, old_id, credential FROM relabel_entries WHERE map_id=%s ORDER BY new_id",
        (map_id,),
    ).fetchall()


def entry_by_old(conn, map_id, old_id):
    return conn.execute(
        "SELECT new_id, old_id, credential FROM relabel_entries WHERE map_id=%s AND old_id=%s",
        (map_id, old_id),
    ).fetchone()
