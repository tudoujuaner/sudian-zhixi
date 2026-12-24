"""测试基类：每个用例独立临时数据库，直接走 API 分发层。"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import api, config, db  # noqa: E402
from tests.factories import member_answers, public_answers  # noqa: E402

ADMIN_KEY = "test-admin-key-123"


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["SUDIAN_ADMIN_KEY"] = ADMIN_KEY

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sz-test-"))
        config.DB_PATH = self.tmp / "test.db"
        config.DATA_DIR = self.tmp
        config.BACKUP_DIR = self.tmp / "backups"
        config.ADMIN_KEY_FILE = self.tmp / "admin.key"
        # 限流器是进程内状态，测试之间必须清零，避免相互影响
        api.JOIN_LIMITER.clear()
        api.ADMIN_LIMITER.clear()
        self.conn = db.connect(config.DB_PATH)
        db.apply_migrations(self.conn)

    def tearDown(self):
        try:
            self.conn.close()
        except Exception:
            pass
        # 每个用例都在临时目录建库；用完必须清理，否则长时间运行会把磁盘占满
        try:
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass

    # -------------------------------------------------------------- 调用工具
    def call(self, method: str, path: str, body: dict | None = None,
             token: str | None = None, admin: bool = False, query: dict | None = None,
             headers: dict | None = None):
        hdrs = {}
        if token:
            hdrs["X-Member-Token"] = token
        if admin:
            hdrs["X-Admin-Key"] = ADMIN_KEY
        hdrs.update(headers or {})
        status, payload = api.dispatch(self.conn, method, path, query or {},
                                       body or {}, hdrs)
        return status, payload

    def data(self, method: str, path: str, body: dict | None = None,
             token: str | None = None, admin: bool = False, query: dict | None = None):
        status, payload = self.call(method, path, body, token, admin, query)
        self.assertEqual(status, 200, f"{method} {path} 失败：{payload}")
        return payload["data"]

    # -------------------------------------------------------------- 场景工具
    def create_single(self, public=None, member=None):
        res = self.data("POST", "/api/dorm", {"mode": "single", "consent": True})
        token = res["member"]["token"]
        dorm_id = res["dorm"]["dorm_id"]
        self.data("PUT", "/api/dorm/public", {"answers": public or public_answers()}, token)
        self.data("PUT", "/api/me/answers", {"answers": member or member_answers()}, token)
        return {"token": token, "dorm_id": dorm_id,
                "member_id": res["member"]["member_id"],
                "anon": res["member"]["anon_code"]}

    def create_multi(self, n_members: int = 1, public=None):
        res = self.data("POST", "/api/dorm", {"mode": "multi", "consent": True,
                                             "alias": "测试宿舍"})
        code = res["join_code"]
        token = res["member"]["token"]
        dorm_id = res["dorm"]["dorm_id"]
        members = [{"token": token, "member_id": res["member"]["member_id"],
                    "anon": res["member"]["anon_code"]}]
        self.data("PUT", "/api/dorm/public", {"answers": public or public_answers()}, token)
        for _ in range(n_members - 1):
            joined = self.data("POST", "/api/dorm/join", {"code": code, "consent": True})
            members.append({"token": joined["member"]["token"],
                            "member_id": joined["member"]["member_id"],
                            "anon": joined["member"]["anon_code"]})
        return {"dorm_id": dorm_id, "code": code, "members": members,
                "creator": members[0]}

    def db_rows(self, sql: str, params: tuple = ()):
        return self.conn.execute(sql, params).fetchall()

    def assert_ok(self, payload):
        self.assertTrue(payload.get("ok"), payload)
