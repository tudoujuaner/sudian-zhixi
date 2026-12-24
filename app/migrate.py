"""数据库迁移 CLI。

用法：
  python -m app.migrate status        查看已应用版本与未应用迁移
  python -m app.migrate up            先自动备份，再应用未执行迁移
  python -m app.migrate up --no-backup
  python -m app.migrate backups       列出备份
  python -m app.migrate verify <dir>  校验某个备份
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import backup, config, db


def cmd_status() -> int:
    conn = db.connect()
    try:
        applied = db.applied_versions(conn)
        available = [p.name.split("_", 1)[0] for p in db.migration_files()]
        pending = [v for v in available if v not in applied]
        info = {
            "db_path": str(config.DB_PATH),
            "exists": config.DB_PATH.exists(),
            "applied": applied,
            "pending": pending,
            "tables": db.table_names(conn),
            "integrity_check": db.integrity_check(conn),
        }
    finally:
        conn.close()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_up(no_backup: bool) -> int:
    existed = config.DB_PATH.exists()
    if existed and not no_backup:
        d = backup.snapshot(label="pre-migrate")
        print(f"迁移前备份：{d}")
    conn = db.connect()
    try:
        newly = db.apply_migrations(conn)
        print(json.dumps({
            "db_path": str(config.DB_PATH),
            "newly_applied": newly,
            "applied": db.applied_versions(conn),
            "integrity_check": db.integrity_check(conn),
        }, ensure_ascii=False, indent=2))
    finally:
        conn.close()
    return 0


def cmd_verify(path: str) -> int:
    print(json.dumps(backup.verify(path), ensure_ascii=False, indent=2))
    return 0


def cmd_backups() -> int:
    print(json.dumps(backup.list_backups(), ensure_ascii=False, indent=2))
    return 0


def cmd_backup(label: str) -> int:
    try:
        d = backup.snapshot(label=label)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps({"backup_dir": str(d), **backup.verify(d)},
                     ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.migrate")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p_up = sub.add_parser("up")
    p_up.add_argument("--no-backup", action="store_true")
    sub.add_parser("backups")
    p_b = sub.add_parser("backup")
    p_b.add_argument("--label", default="manual")
    p_v = sub.add_parser("verify")
    p_v.add_argument("path")
    args = parser.parse_args(argv)

    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "up":
        return cmd_up(args.no_backup)
    if args.cmd == "backups":
        return cmd_backups()
    if args.cmd == "backup":
        return cmd_backup(args.label)
    if args.cmd == "verify":
        return cmd_verify(args.path)
    return 2


if __name__ == "__main__":
    sys.exit(main())
