"""导入旧问卷原始数据（只存原文，不做任何改写或自动映射）。

用法：
  python tools/legacy_import.py --csv old_responses.csv --version 1.x \
      --source "2025春季问卷导出" --note "旧版39份有效样本的原始导出"

要求 CSV 第一行为原字段名（例如 Q1、A3 或旧题干编号），逐行逐字段写入
legacy_import / legacy_answer。不会写入 member_answer，也不会覆盖任何 V2.0 数据。

字段到 V2.0 的映射必须人工核对原题后写入 legacy_field_map：
  python tools/legacy_import.py --map P08 --legacy Q12 --status direct --note "原题为宿舍总电量"
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def import_csv(db_path: Path, csv_path: Path, version: str, source: str,
               note: str | None, dry_run: bool) -> dict:
    import os
    os.environ["SUDIAN_DB"] = str(db_path)
    from app import auth, config, db

    config.DB_PATH = db_path
    raw = csv_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        raise SystemExit("CSV 没有数据行")
    fields = [f for f in rows[0].keys() if f is not None]

    if dry_run:
        return {"dry_run": True, "rows": len(rows), "fields": fields, "sha256": sha}

    conn = db.connect(db_path)
    db.apply_migrations(conn)
    import_id = auth.new_id("LI")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "INSERT INTO legacy_import (import_id, source_file, survey_version, file_sha256,"
        " n_rows, n_fields, imported_at, imported_by, notes)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (import_id, str(csv_path), version, sha, len(rows), len(fields), now,
         source, note))
    for i, row in enumerate(rows):
        row_ref = f"row-{i + 1:04d}"
        for fid in fields:
            conn.execute(
                "INSERT INTO legacy_answer (import_id, row_ref, field_id, raw_value)"
                " VALUES (?, ?, ?, ?)",
                (import_id, row_ref, fid, row.get(fid)))
    conn.execute("COMMIT")
    conn.close()
    return {"import_id": import_id, "rows": len(rows), "fields": fields,
            "sha256": sha, "survey_version": version}


def record_mapping(db_path: Path, legacy: str, prompt: str, source: str,
                   v2: str | None, status: str, note: str | None) -> dict:
    import os
    os.environ["SUDIAN_DB"] = str(db_path)
    from app import config, db

    config.DB_PATH = db_path
    conn = db.connect(db_path)
    db.apply_migrations(conn)
    conn.execute(
        "INSERT OR REPLACE INTO legacy_field_map (legacy_field_id, legacy_prompt,"
        " legacy_source, v2_field_id, mapping_status, note, version, recorded_at)"
        " VALUES (?, ?, ?, ?, ?, ?, '1.0', ?)",
        (legacy, prompt, source, v2, status, note, db.utcnow()))
    conn.close()
    return {"legacy_field": legacy, "v2_field": v2, "status": status}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "sudian.db"))
    ap.add_argument("--csv")
    ap.add_argument("--version", default="1.x")
    ap.add_argument("--source", default="legacy")
    ap.add_argument("--note")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--map", dest="v2_field")
    ap.add_argument("--legacy")
    ap.add_argument("--prompt", default="")
    ap.add_argument("--status", default="not_mappable",
                    choices=["direct", "partial", "not_mappable"])
    args = ap.parse_args()

    db_path = Path(args.db)
    if args.map:
        if not args.legacy:
            raise SystemExit("--map 需要同时给出 --legacy 旧字段名")
        print(json.dumps(record_mapping(db_path, args.legacy, args.prompt, args.source,
                                        args.v2_field, args.status, args.note),
                         ensure_ascii=False, indent=2))
        return 0
    if not args.csv:
        raise SystemExit("请给出 --csv 或 --map")
    info = import_csv(db_path, Path(args.csv), args.version, args.source,
                      args.note, args.dry_run)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
