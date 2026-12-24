"""回滚 CLI：从备份恢复数据库。

用法：
  python -m app.restore <backup_dir> --force
  python -m app.restore --latest --force
"""

from __future__ import annotations

import argparse
import json
import sys

from . import backup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.restore")
    parser.add_argument("backup_dir", nargs="?")
    parser.add_argument("--latest", action="store_true", help="使用最新备份")
    parser.add_argument("--force", action="store_true", help="覆盖现有数据库（会先自动备份）")
    args = parser.parse_args(argv)

    target = args.backup_dir
    if args.latest or not target:
        items = backup.list_backups()
        if not items:
            print("没有可用备份", file=sys.stderr)
            return 1
        target = items[0]["dir"]
    result = backup.restore(target, force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
