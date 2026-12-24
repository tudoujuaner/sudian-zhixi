"""备份、恢复与迁移一致性验收（只在副本上做破坏性测试）。

正式库只读：记录前后 sha256，证明未被修改。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def row_counts(db: Path) -> dict:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        conn.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prod-db", default=str(ROOT / "data" / "sudian.db"))
    ap.add_argument("--out", default=str(ROOT / "reports" / "logs" / "backup_audit.json"))
    args = ap.parse_args()

    from app import backup, config, db

    prod = Path(args.prod_db)
    results: list[dict] = []

    def check(cid: str, name: str, ok: bool, detail: str = "") -> None:
        results.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:400]})

    prod_hash_before = sha256(prod)
    tmp = Path(tempfile.mkdtemp(prefix="sudian-backup-audit-"))
    copy_db = tmp / "copy.db"
    shutil.copy2(prod, copy_db)
    # 正式库可能为空：在副本里写入合成行，才能验证“备份—破坏—恢复”确实恢复数据
    seed = sqlite3.connect(str(copy_db))
    seed.executemany(
        "INSERT INTO audit_log (at, actor_kind, actor_id, action, subject, detail_json)"
        " VALUES ('2026-01-01T00:00:00+00:00','system','seed','audit.seed',?, '{}')",
        [(f"probe-{i}",) for i in range(3)])
    seed.commit()
    seed.close()
    check("B1", "正式库可复制为独立测试副本", copy_db.exists())

    # 让备份写入临时目录，避免污染正式备份目录
    config.BACKUP_DIR = tmp / "backups"
    config.DB_PATH = copy_db

    counts_copy = row_counts(copy_db)
    snap = backup.snapshot(copy_db, label="audit")
    manifest = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
    check("B2", "备份目录结构与 manifest 完整",
          (snap / "sudian.db").exists() and (snap / "schema.sql").exists()
          and manifest.get("integrity_check") == "ok")
    check("B3", "备份记录逐表行数且与源库一致",
          manifest.get("row_counts") == counts_copy,
          f"tables={len(counts_copy)}")

    conn = sqlite3.connect(str(snap / "sudian.db"))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        versions = [r[0] for r in conn.execute(
            "SELECT version FROM schema_migration ORDER BY version")]
    finally:
        conn.close()
    check("B4", "备份文件可正常打开且完整性通过",
          integrity == "ok" and versions == ["001", "002", "003"], f"{versions}")

    verified = backup.verify(snap)
    check("B5", "备份 sha256 校验通过", verified["ok"] is True)

    # 破坏副本后恢复
    conn = sqlite3.connect(str(copy_db))
    conn.execute("DELETE FROM audit_log")
    conn.commit()
    conn.close()
    broken = row_counts(copy_db)
    check("B6", "副本已被破坏（用于验证恢复）",
          broken.get("audit_log", 0) == 0 and counts_copy.get("audit_log", 0) == 3,
          f"before={counts_copy.get('audit_log')} after={broken.get('audit_log')}")

    restored = backup.restore(snap, force=True, db_path=copy_db)
    restored_counts = row_counts(copy_db)
    check("B7", "恢复后行数与备份一致",
          restored_counts == counts_copy
          and restored.get("safety_backup") is not None,
          f"restored={restored_counts.get('audit_log')} expected={counts_copy.get('audit_log')}")

    # 篡改备份必须被拒绝
    tampered_dir = tmp / "backups" / "tampered"
    shutil.copytree(snap, tampered_dir)
    data = bytearray((tampered_dir / "sudian.db").read_bytes())
    data[-100] ^= 0xFF
    (tampered_dir / "sudian.db").write_bytes(bytes(data))
    bad = backup.verify(tampered_dir)
    rejected = False
    try:
        backup.restore(tampered_dir, force=True, db_path=copy_db)
    except RuntimeError:
        rejected = True
    check("B8", "被篡改的备份校验失败且拒绝恢复",
          bad["ok"] is False and rejected)

    # 迁移幂等性
    conn = db.connect(copy_db)
    try:
        applied = db.apply_migrations(conn)
        integrity = db.integrity_check(conn)
    finally:
        conn.close()
    check("B9", "重复执行迁移无新增且完整性正常",
          applied == [] and integrity == "ok", f"newly={applied}")

    # 备份目录与数据目录分离
    check("B10", "备份目录与数据目录分离",
          str(config.BACKUP_DIR).startswith(str(tmp)) and
          Path(config.BACKUP_DIR) != Path(copy_db).parent)

    prod_hash_after = sha256(prod)
    check("B11", "正式库未被本次验收修改", prod_hash_before == prod_hash_after)

    passed = sum(1 for r in results if r["ok"])
    failed = [r for r in results if not r["ok"]]
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "prod_db": str(prod),
        "prod_sha256_before": prod_hash_before,
        "prod_sha256_after": prod_hash_after,
        "temp_root": str(tmp),
        "total": len(results),
        "passed": passed,
        "failed": len(failed),
        "failed_ids": [r["id"] for r in failed],
        "results": results,
        "note": "所有删除/恢复/篡改测试只在临时副本上进行。",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)  # 清理临时副本，避免长期运行占满磁盘
    print(json.dumps({"total": len(results), "passed": passed, "failed": len(failed),
                      "failed_ids": report["failed_ids"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
