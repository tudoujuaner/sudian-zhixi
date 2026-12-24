"""宿电智析 V2.1 启动入口。

用法：
  python run.py                     # 127.0.0.1:8765
  python run.py --port 9000 --host 0.0.0.0
  python run.py --check             # 只做启动自检（迁移、规则池、问卷定义）
"""

from __future__ import annotations

import argparse
import json
import sys

from app import auth, config, db, pipeline
from app.clustering import numpy_status
from app.rules import validate_catalog
from app.survey import SURVEY


def self_check() -> int:
    conn = db.connect()
    try:
        applied = db.apply_migrations(conn)
        problems = validate_catalog()
        numpy = numpy_status()
        report = {
            "db_path": str(config.DB_PATH),
            "applied_migrations": applied,
            "integrity": db.integrity_check(conn),
            "survey_version": SURVEY.version,
            "n_fields": len(SURVEY.fields),
            "n_public_fields": len(SURVEY.fields_p),
            "n_member_fields": len(SURVEY.fields_m),
            "catalog_problems": problems,
            "numpy": numpy,
            "admin_key_file": str(config.ADMIN_KEY_FILE),
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if problems else 0
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="宿电智析 V2.1")
    parser.add_argument("--host", default=config.HOST)
    parser.add_argument("--port", type=int, default=config.PORT)
    parser.add_argument("--check", action="store_true", help="只做启动自检")
    args = parser.parse_args(argv)

    if args.check:
        return self_check()

    from app import server
    server.serve(args.host, args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
