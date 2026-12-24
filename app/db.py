"""SQLite 连接、迁移与事务工具。"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config

_local = threading.local()
_migrate_lock = threading.Lock()
_migrated = set()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def get_conn() -> sqlite3.Connection:
    """每线程一个连接；迁移只执行一次。"""
    key = str(config.DB_PATH)
    conn = getattr(_local, "conn", None)
    if conn is None or getattr(_local, "key", None) != key:
        conn = connect()
        _local.conn = conn
        _local.key = key
    ensure_migrated(conn)
    return conn


def close_thread_conn() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None
        _local.key = None


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def applied_versions(conn: sqlite3.Connection) -> list[str]:
    try:
        rows = conn.execute("SELECT version FROM schema_migration ORDER BY version").fetchall()
    except sqlite3.OperationalError:
        return []
    return [r["version"] for r in rows]


def ensure_migrated(conn: sqlite3.Connection) -> None:
    key = str(config.DB_PATH)
    if key in _migrated:
        return
    with _migrate_lock:
        if key in _migrated:
            return
        apply_migrations(conn)
        _migrated.add(key)


def migration_files() -> list[Path]:
    return sorted(config.MIGRATIONS_DIR.glob("*.sql"))


def apply_migrations(conn: sqlite3.Connection, db_path: Path | None = None) -> list[str]:
    """按文件名顺序应用未执行的迁移，返回本次新增版本。"""
    done = set(applied_versions(conn))
    newly = []
    for path in migration_files():
        version = path.name.split("_", 1)[0]
        if version in done:
            continue
        sql = path.read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.execute(
            "INSERT OR REPLACE INTO schema_migration (version, description, applied_at)"
            " VALUES (?, ?, ?)",
            (version, path.stem, utcnow()),
        )
        newly.append(version)
    return newly


def table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    return [r["name"] for r in rows]


def integrity_check(conn: sqlite3.Connection) -> str:
    return conn.execute("PRAGMA integrity_check").fetchone()[0]
