"""端到端冒烟：用临时数据库跑通主要流程。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

tmpdir = Path(tempfile.mkdtemp(prefix="sudian-smoke-"))
os.environ["SUDIAN_DB"] = str(tmpdir / "smoke.db")
os.environ["SUDIAN_DATA_DIR"] = str(tmpdir)
os.environ["SUDIAN_BACKUP_DIR"] = str(tmpdir / "backups")
os.environ["SUDIAN_ADMIN_KEY"] = "smoke-admin-key"

from app import api, config, db, store  # noqa: E402
from tests.factories import member_answers, public_answers  # noqa: E402

config.DB_PATH = Path(os.environ["SUDIAN_DB"])
config.DATA_DIR = tmpdir
config.BACKUP_DIR = tmpdir / "backups"
config.ADMIN_KEY_FILE = tmpdir / "admin.key"

conn = db.connect()
db.apply_migrations(conn)


def call(method, path, body=None, token=None, admin=False):
    headers = {}
    if token:
        headers["X-Member-Token"] = token
    if admin:
        headers["X-Admin-Key"] = "smoke-admin-key"
    status, payload = api.dispatch(conn, method, path, {}, body or {}, headers)
    return status, payload


def show(label, status, payload, keys=("ok", "error")):
    print(f"--- {label}: {status}")
    if status != 200:
        print(json.dumps(payload, ensure_ascii=False)[:1200])
    return payload


# 1. 创建单人宿舍
s, p = call("POST", "/api/dorm", {"mode": "single", "consent": True})
show("create single", s, p)
assert s == 200, p
token = p["data"]["member"]["token"]
dorm_id = p["data"]["dorm"]["dorm_id"]

# 2. 公共信息
s, p = call("PUT", "/api/dorm/public", {"answers": public_answers()}, token)
show("public answers", s, p)
assert s == 200, p

# 3. 个人答案
s, p = call("PUT", "/api/me/answers", {"answers": member_answers()}, token)
show("member answers", s, p)
assert s == 200, p
print("missing:", p["data"]["missing_required"])

# 4. 提交
s, p = call("POST", "/api/me/submit", {}, token)
show("submit", s, p)
assert s == 200, p

# 5. 汇总
s, p = call("GET", "/api/dorm/summary", None, token)
show("summary", s, p)
print("features:", len(p["data"]["features"]))
print("places matched:", [r["candidate_name"] for r in p["data"]["places"]["results"]
                          if r["status"] == "matched"])

# 6. 图鉴
s, p = call("GET", "/api/me/atlas", None, token)
show("my atlas", s, p)
matched = [r["candidate_name"] for r in p["data"]["results"] if r["status"] == "matched"]
print("person matched:", matched)

# 7. 多人
s, p = call("POST", "/api/dorm", {"mode": "multi", "consent": True, "alias": "测试宿舍A"})
show("create multi", s, p)
assert s == 200
code = p["data"]["join_code"]
creator_token = p["data"]["member"]["token"]
dorm2 = p["data"]["dorm"]["dorm_id"]

s, p = call("POST", "/api/dorm/join", {"code": code, "consent": True})
show("join", s, p)
assert s == 200, p
joiner_token = p["data"]["member"]["token"]

s, p = call("PUT", "/api/dorm/public", {"answers": public_answers()}, creator_token)
assert s == 200, p
s, p = call("POST", "/api/dorm/public/checkin",
            {"field_id": "P15", "decision": "disputed",
             "proposed": {"choice": "tidy"}}, joiner_token)
show("dispute", s, p)
assert s == 200, p

s, p = call("GET", "/api/dorm/public", None, joiner_token)
print("conflicts:", list(p["data"]["conflicts"].keys()))

# 8. 隐私：joiner 不能看 creator 答案（无接口）
s, p = call("GET", f"/api/admin/dorm/{dorm2}", None, admin=True)
show("admin dorm", s, p)

# 9. 聚类
s, p = call("POST", "/api/admin/cluster/run", {"dataset": "B"}, admin=True)
show("cluster B", s, p)
print("cluster status:", p["data"]["status"])
print("reason:", p["data"]["metrics"].get("reason", "")[:200])

# 10. 导出
s, p = call("GET", "/api/admin/export/answers", None, admin=True)
print("export answers status:", s, "ken", len(p.get("__raw__", "")))

# 清理临时库，避免反复运行残留
conn.close()
import shutil
shutil.rmtree(tmpdir, ignore_errors=True)
print("\nSMOKE OK")
