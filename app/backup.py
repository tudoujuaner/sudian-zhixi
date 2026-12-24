"""可恢复备份与回滚。

备份内容：
  backups/<timestamp>/sudian.db        数据库一致性快照（sqlite3 backup API）
  backups/<timestamp>/manifest.json    校验和、schema 版本、行数、恢复说明
  backups/<timestamp>/schema.sql       当前库的完整结构导出

回滚：用 restore.py 将快照覆盖回原库（覆盖前自动再备份一次当前库）。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import config, db


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(db_path: Path | None = None, label: str = "manual") -> Path:
    """创建一致性快照并校验；返回备份目录。"""
    src_path = Path(db_path or config.DB_PATH)
    if not src_path.exists():
        raise FileNotFoundError(f"数据库不存在：{src_path}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest_dir = config.BACKUP_DIR / f"{stamp}_{label}"
    # 同一秒内连续备份（例如同时备份正式库与演示库）不能互相覆盖
    suffix = 1
    while dest_dir.exists():
        suffix += 1
        dest_dir = config.BACKUP_DIR / f"{stamp}_{label}_{suffix}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_db = dest_dir / "sudian.db"

    src = sqlite3.connect(str(src_path))
    try:
        dst = sqlite3.connect(str(dest_db))
        try:
            src.backup(dst)
        finally:
            dst.close()
        integrity = src.execute("PRAGMA integrity_check").fetchone()[0]
        versions = [r[0] for r in src.execute(
            "SELECT version FROM schema_migration ORDER BY version").fetchall()]
        counts = {}
        for (name,) in src.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            counts[name] = src.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        schema = "\n".join(
            r[0] + ";" for r in src.execute(
                "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name").fetchall())
    finally:
        src.close()

    (dest_dir / "schema.sql").write_text(schema, encoding="utf-8")
    manifest = {
        "created_at": db.utcnow(),
        "label": label,
        "source": str(src_path),
        "backup_db": str(dest_db),
        "sha256": _sha256(dest_db),
        "integrity_check": integrity,
        "schema_versions": versions,
        "row_counts": counts,
        "restore_hint": "python -m app.restore <backup_dir> --force",
    }
    (dest_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest_dir


def verify(backup_dir: Path | str) -> dict:
    """校验备份完整性（哈希 + PRAGMA integrity_check）。

    只信任“传入目录里的 sudian.db”，不信任 manifest 里的绝对路径：
    否则备份被复制、移动或篡改后，校验会指向原来的文件而失效。
    """
    backup_dir = Path(backup_dir)
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"不是有效的备份目录（缺少 manifest.json）：{backup_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    db_file = backup_dir / "sudian.db"
    if not db_file.exists():
        raise FileNotFoundError(f"备份目录缺少 sudian.db：{backup_dir}")
    actual = _sha256(db_file)
    conn = sqlite3.connect(str(db_file))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        versions = [r[0] for r in conn.execute(
            "SELECT version FROM schema_migration ORDER BY version").fetchall()]
    finally:
        conn.close()
    ok = actual == manifest["sha256"] and integrity == "ok"
    return {
        "ok": ok,
        "sha256_match": actual == manifest["sha256"],
        "integrity_check": integrity,
        "schema_versions": versions,
        "expected_versions": manifest["schema_versions"],
        "backup_dir": str(backup_dir),
    }


def restore(backup_dir: Path | str, force: bool = False, db_path: Path | None = None) -> dict:
    """把备份覆盖回目标库；覆盖前先对现有库做一次 pre-restore 备份。"""
    backup_dir = Path(backup_dir)
    check = verify(backup_dir)
    if not check["ok"]:
        raise RuntimeError(f"备份校验失败，拒绝恢复：{check}")

    target = Path(db_path or config.DB_PATH)
    safety = None
    if target.exists():
        if not force:
            raise RuntimeError("目标库已存在；使用 --force 覆盖（会先自动备份当前库）")
        safety = snapshot(target, label="pre-restore")

    target.parent.mkdir(parents=True, exist_ok=True)
    skipped: list[str] = []
    for suffix in ("-wal", "-shm"):
        side = Path(str(target) + suffix)
        if side.exists():
            try:
                side.unlink()
            except OSError:
                # 有活动连接时无法删除；回滚应在停服后进行
                skipped.append(str(side))
    shutil.copy2(Path(check["backup_dir"]) / "sudian.db", target)
    return {"restored": str(target), "from": check["backup_dir"],
            "safety_backup": str(safety) if safety else None,
            "skipped_side_files": skipped}


def list_backups() -> list[dict]:
    out = []
    if not config.BACKUP_DIR.exists():
        return out
    for d in sorted(config.BACKUP_DIR.iterdir(), reverse=True):
        mf = d / "manifest.json"
        if d.is_dir() and mf.exists():
            data = json.loads(mf.read_text(encoding="utf-8"))
            out.append({"dir": str(d), "created_at": data.get("created_at"),
                        "label": data.get("label"), "row_counts": data.get("row_counts")})
    return out
