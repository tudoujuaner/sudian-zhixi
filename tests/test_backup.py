"""备份 / 校验 / 回滚测试（支撑第 12 章“备份位置与回滚方式”）。"""

from __future__ import annotations

import json
import unittest

from app import backup, config
from tests.base import ApiTest
from tests.factories import member_answers, public_answers


class BackupRestoreTest(ApiTest):
    def test_snapshot_verify_restore(self):
        single = self.create_single()
        self.data("POST", "/api/me/submit", {}, single["token"])
        before = self.data("GET", "/api/dorm/summary", None, single["token"])
        n_before = before["completion"]["n_members"]

        snap = backup.snapshot(config.DB_PATH, label="test")
        manifest = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["integrity_check"], "ok")
        self.assertIn("001", manifest["schema_versions"])
        self.assertGreater(manifest["row_counts"]["member_answer"], 0)

        check = backup.verify(snap)
        self.assertTrue(check["ok"])
        self.assertEqual(check["integrity_check"], "ok")

        # 破坏数据后恢复（回滚应在停服/关闭连接后进行）
        self.conn.execute("DELETE FROM member_answer")
        self.conn.execute("DELETE FROM member")
        self.conn.commit()
        self.assertEqual(self.db_rows("SELECT COUNT(*) AS n FROM member")[0]["n"], 0)
        self.conn.close()

        result = backup.restore(snap, force=True, db_path=config.DB_PATH)
        self.assertIsNotNone(result["safety_backup"])
        from app import db
        self.conn = db.connect(config.DB_PATH)
        rows = self.db_rows("SELECT COUNT(*) AS n FROM member")
        self.assertEqual(rows[0]["n"], 1)
        answers = self.db_rows("SELECT COUNT(*) AS n FROM member_answer")
        self.assertGreater(answers[0]["n"], 0)

    def test_tampered_backup_rejected(self):
        self.create_single()
        snap = backup.snapshot(config.DB_PATH, label="tamper")
        db_file = snap / "sudian.db"
        data = bytearray(db_file.read_bytes())
        data[-100] ^= 0xFF
        db_file.write_bytes(bytes(data))
        check = backup.verify(snap)
        self.assertFalse(check["ok"])
        with self.assertRaises(RuntimeError):
            backup.restore(snap, force=True, db_path=config.DB_PATH)


if __name__ == "__main__":
    unittest.main(verbosity=2)
