"""项目现状盘点：输出 reports/logs/inventory.json（只读）。"""

from __future__ import annotations

import ast
import hashlib
import json
import platform
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def module_imports(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return set()
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.add(node.module.split(".")[0])
    return out


def main() -> int:
    from app import config
    from app.rules import IDENTITIES, MANUAL_IDENTITIES, PLACES, SPECIES
    from app.survey import SURVEY

    stdlib = set(getattr(sys, "stdlib_module_names", set()))
    local = {"app", "tests", "tools", "run"}
    third_party: dict[str, list[str]] = {}
    py_files = sorted(ROOT.rglob("*.py"))
    for f in py_files:
        if "backups" in f.parts or "__pycache__" in f.parts:
            continue
        for name in module_imports(f):
            if name in stdlib or name in local:
                continue
            third_party.setdefault(name, []).append(str(f.relative_to(ROOT)))

    extensions = {}
    loc = {}
    for f in ROOT.rglob("*"):
        if not f.is_file() or "backups" in f.parts or "__pycache__" in f.parts:
            continue
        if ".dsh-office" in str(f):
            continue
        suffix = f.suffix.lower() or "(none)"
        extensions[suffix] = extensions.get(suffix, 0) + 1
        if suffix in (".py", ".js", ".mjs", ".css", ".html", ".sql"):
            try:
                loc[suffix] = loc.get(suffix, 0) + len(f.read_text(encoding="utf-8").splitlines())
            except UnicodeDecodeError:
                pass

    hashes: dict[str, list[str]] = {}
    for f in ROOT.rglob("*"):
        if not f.is_file() or "backups" in f.parts or "__pycache__" in f.parts:
            continue
        if f.suffix.lower() in (".pyc", ".db", ".db-wal", ".db-shm", ".key", ".docx", ".png"):
            continue
        digest = hashlib.sha256(f.read_bytes()).hexdigest()
        hashes.setdefault(digest, []).append(str(f.relative_to(ROOT)))
    duplicates = [v for v in hashes.values() if len(v) > 1]

    databases = {}
    for db_path in sorted((ROOT / "data").glob("*.db")):
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
            versions = [r[0] for r in conn.execute(
                "SELECT version FROM schema_migration ORDER BY version")]
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            conn.close()
            databases[db_path.name] = {"size_kb": round(db_path.stat().st_size / 1024, 1),
                                       "schema_versions": versions, "integrity": integrity,
                                       "dorms": counts.get("dorm", 0),
                                       "members": counts.get("member", 0),
                                       "answers": counts.get("member_answer", 0),
                                       "matches": counts.get("match_result", 0)}
        except Exception as exc:  # 损坏的库也要如实记录
            databases[db_path.name] = {"error": str(exc)}

    git = None
    if shutil.which("git"):
        try:
            git = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"],
                                 capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception as exc:
            git = f"error: {exc}"

    from app import api
    info = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "project_path": str(ROOT),
        "product_version": "2.1",
        "survey_version": config.SURVEY_VERSION,
        "rule_version": config.RULE_VERSION,
        "feature_version": config.FEATURE_VERSION,
        "cluster_version": config.CLUSTER_VERSION,
        "python": {"version": sys.version.split()[0], "executable": sys.executable,
                   "platform": platform.platform()},
        "numpy": __import__("app.clustering", fromlist=["numpy_status"]).numpy_status(),
        "git": git if git is not None else "未安装 git（无版本库）",
        "third_party_imports": third_party,
        "counts": {
            "fields": len(SURVEY.fields),
            "public_fields": len(SURVEY.fields_p),
            "member_fields": len(SURVEY.fields_m),
            "species": len(SPECIES),
            "identities": len(IDENTITIES) + len(MANUAL_IDENTITIES),
            "places": len(PLACES),
            "routes": len(api.ROUTES),
        },
        "files": {"total": sum(extensions.values()), "by_extension": dict(sorted(extensions.items())),
                  "loc": loc},
        "duplicate_files": duplicates,
        "databases": databases,
        "backups": [d.name for d in sorted((ROOT / "backups").glob("*"), reverse=True)],
        "data_dir": str(config.DATA_DIR),
        "db_path": str(config.DB_PATH),
    }
    out = ROOT / "reports" / "logs" / "inventory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"python": info["python"]["version"],
                      "numpy": info["numpy"],
                      "third_party": third_party,
                      "counts": info["counts"],
                      "duplicates": duplicates,
                      "databases": {k: (v.get("dorms"), v.get("members"), v.get("schema_versions"))
                                    for k, v in databases.items()}},
                     ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
