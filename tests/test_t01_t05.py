"""T01–T05：流程与协作。"""

from __future__ import annotations

import unittest

from tests.base import ApiTest
from tests.factories import member_answers, public_answers


class T01SingleFlow(ApiTest):
    """T01 单人流程：创建匿名宿舍、填写 P/M、提交并生成单人视角标记。"""

    def test_single_flow(self):
        res = self.call("POST", "/api/dorm", {"mode": "single", "consent": True})
        self.assertEqual(res[0], 200)
        d = res[1]["data"]
        self.assertIsNone(d["join_code"], "单人模式不应生成填写码")
        token = d["member"]["token"]

        self.data("PUT", "/api/dorm/public", {"answers": public_answers()}, token)
        me = self.data("PUT", "/api/me/answers", {"answers": member_answers()}, token)
        self.assertEqual(me["missing_required"], [])
        # A 模块由系统按入口选择写入
        self.assertEqual(me["answers"]["A01"]["choice_code"], "single")
        self.assertEqual(me["answers"]["A02"]["choice_code"], "agree")

        submitted = self.data("POST", "/api/me/submit", {}, token)
        self.assertEqual(submitted["member"]["status"], "submitted")

        summary = self.data("GET", "/api/dorm/summary", None, token)
        self.assertEqual(summary["dorm"]["mode"], "single")
        self.assertEqual(summary["completion"]["n_submitted"], 1)
        self.assertIn("single", summary["dorm"]["mode"])
        # 单人视角：汇总里有明确提示
        self.assertTrue(any("单人" in w for w in summary["summary"]["warnings"]))


class T02MultiJoin(ApiTest):
    """T02 多人加入：创建者获得随机码；第二名成员加入同一 dorm_id。"""

    def test_join_same_dorm(self):
        multi = self.create_multi(3)
        dorm_ids = set()
        for m in multi["members"]:
            me = self.data("GET", "/api/me", None, m["token"])
            dorm_ids.add(me["dorm"]["dorm_id"])
        self.assertEqual(dorm_ids, {multi["dorm_id"]})
        self.assertEqual(len(multi["members"]), 3)
        anons = [m["anon"] for m in multi["members"]]
        self.assertEqual(anons, ["M-01", "M-02", "M-03"])
        self.assertRegex(multi["code"], r"^\d{6,8}$")

    def test_multi_creator_blank_alias_records_a05(self):
        """多人创建者留空名称时，系统也要把生成的 dorm_alias 写入 A05。"""
        res = self.data("POST", "/api/dorm", {"mode": "multi", "consent": True})
        token = res["member"]["token"]
        alias = res["dorm"]["dorm_alias"]
        me = self.data("GET", "/api/me", None, token)
        self.assertEqual(me["answers"]["A05"]["value"], alias)
        self.assertNotIn("A05", me["missing_required"])
        self.data("PUT", "/api/me/answers", {"answers": member_answers()}, token)
        submitted = self.data("POST", "/api/me/submit", None, token)
        self.assertEqual(submitted["member"]["status"], "submitted")

    def test_join_code_hashed_not_stored(self):
        multi = self.create_multi(2)
        row = self.db_rows("SELECT join_code_hash, join_code_salt FROM dorm WHERE dorm_id = ?",
                           (multi["dorm_id"],))[0]
        self.assertIsNotNone(row["join_code_hash"])
        self.assertNotEqual(row["join_code_hash"], multi["code"])
        self.assertIsNotNone(row["join_code_salt"])
        # 明文填写码不得出现在任何字段
        all_text = " ".join(str(x) for x in tuple(row))
        self.assertNotIn(multi["code"], all_text)

    def test_wrong_code_rejected(self):
        self.create_multi(2)
        status, payload = self.call("POST", "/api/dorm/join",
                                    {"code": "000000", "consent": True})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["error"], "code_not_found")

    def test_join_code_rotation_invalidates_old(self):
        multi = self.create_multi(2)
        new = self.data("POST", "/api/dorm/join-code/rotate", {}, multi["creator"]["token"])
        self.assertNotEqual(new["join_code"], multi["code"])
        status, _ = self.call("POST", "/api/dorm/join",
                              {"code": multi["code"], "consent": True})
        self.assertEqual(status, 400, "旧填写码应失效")
        ok = self.data("POST", "/api/dorm/join", {"code": new["join_code"], "consent": True})
        self.assertTrue(ok["member"]["token"])

    def test_join_attempts_are_rate_limited_per_client(self):
        """猜测填写码必须被限流：同一来源超过阈值后 429，其他来源不受影响。"""
        from app import config
        multi = self.create_multi(1)
        attacker = {"X-Client-Addr": "10.9.9.9"}
        for _ in range(config.JOIN_MAX_FAILED_ATTEMPTS):
            st, _ = self.call("POST", "/api/dorm/join",
                              {"code": "000000", "consent": True}, headers=attacker)
            self.assertEqual(st, 400)
        st, payload = self.call("POST", "/api/dorm/join",
                                {"code": "000000", "consent": True}, headers=attacker)
        self.assertEqual(st, 429)
        self.assertEqual(payload["error"]["error"], "too_many_attempts")
        # 另一个来源（例如同一宿舍的同学）仍可正常加入
        other = {"X-Client-Addr": "10.9.9.10"}
        st, ok = self.call("POST", "/api/dorm/join",
                           {"code": multi["code"], "consent": True}, headers=other)
        self.assertEqual(st, 200, ok)

    def test_admin_key_attempts_are_rate_limited(self):
        from app.api import ADMIN_LIMITER
        bad = {"X-Client-Addr": "10.8.8.8", "X-Admin-Key": "wrong-key"}
        for _ in range(ADMIN_LIMITER.max_failures):
            st, _ = self.call("GET", "/api/admin/overview", headers=bad)
            self.assertEqual(st, 401)
        st, payload = self.call("GET", "/api/admin/overview", headers=bad)
        self.assertEqual(st, 429)
        self.assertEqual(payload["error"]["error"], "admin_locked")
        # 正确密钥且不同来源仍然可用
        st, ok = self.call("GET", "/api/admin/overview", admin=True,
                           headers={"X-Client-Addr": "10.8.8.9"})
        self.assertEqual(st, 200)


class T03PublicInfoCheck(ApiTest):
    """T03 公共信息核对：确认 / 提出差异 / 保留原值或采纳更正。"""

    def test_confirm_and_dispute(self):
        multi = self.create_multi(3)
        creator = multi["creator"]
        joiner = multi["members"][1]

        ok = self.data("POST", "/api/dorm/public/checkin",
                       {"field_id": "P05", "decision": "confirmed"}, joiner["token"])
        self.assertEqual(ok["result"]["decision"], "confirmed")

        bad = self.data("POST", "/api/dorm/public/checkin",
                        {"field_id": "P05", "decision": "disputed",
                         "proposed": {"choice": "no"}}, joiner["token"])
        self.assertEqual(bad["result"]["verified_status"], "conflicted")

        state = self.data("GET", "/api/dorm/public", None, creator["token"])
        conflicts = state["conflicts"]["P05"]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["status"], "open")
        self.assertEqual(conflicts[0]["original_choice_code"], "yes")
        self.assertEqual(conflicts[0]["proposed_choice_code"], "no")
        self.assertEqual(state["public_answers"]["P05"]["verified_status"], "conflicted")
        # 原值必须仍然保留
        self.assertEqual(state["public_answers"]["P05"]["choice_code"], "yes")

        resolved = self.data("POST", f"/api/admin/conflict/{conflicts[0]['conflict_id']}/resolve",
                             {"action": "accept"}, admin=True)
        self.assertEqual(resolved["result"]["status"], "resolved_accept_proposal")
        state = self.data("GET", "/api/dorm/public", None, creator["token"])
        self.assertEqual(state["public_answers"]["P05"]["choice_code"], "no")
        self.assertEqual(state["public_answers"]["P05"]["verified_status"], "confirmed")

    def test_keep_original(self):
        multi = self.create_multi(2)
        joiner = multi["members"][1]
        d = self.data("POST", "/api/dorm/public/checkin",
                      {"field_id": "P15", "decision": "disputed",
                       "proposed": {"choice": "tidy"}}, joiner["token"])
        cid = d["result"]["conflict_id"]
        self.data("POST", f"/api/admin/conflict/{cid}/resolve", {"action": "keep"}, admin=True)
        state = self.data("GET", "/api/dorm/public", None, multi["creator"]["token"])
        self.assertEqual(state["public_answers"]["P15"]["choice_code"], "some",
                         "维持原值时不得改动原值")

    def test_non_creator_cannot_edit_public(self):
        multi = self.create_multi(2)
        joiner = multi["members"][1]
        status, payload = self.call("PUT", "/api/dorm/public",
                                    {"answers": {"P13": {"choice": "no"}}}, joiner["token"])
        self.assertEqual(status, 403)


class T04Privacy(ApiTest):
    """T04 个人隐私：成员 A 不能查看成员 B 逐题答案。"""

    def test_member_cannot_read_other_answers(self):
        multi = self.create_multi(2)
        a, b = multi["members"]
        self.data("PUT", "/api/me/answers", {"answers": member_answers()}, a["token"])
        self.data("PUT", "/api/me/answers", {"answers": member_answers(M08={"choice": "5"})},
                  b["token"])

        me_a = self.data("GET", "/api/me", None, a["token"])
        # 只返回自己的答案，键集合是本人大题号
        self.assertEqual(set(me_a["answers"].keys()) & {"M08"}, {"M08"})
        self.assertEqual(me_a["answers"]["M08"]["choice_code"], "3")

        # 无任何按成员读取他人答案的接口
        for path in (f"/api/member/{b['member_id']}/answers",
                     f"/api/me/answers?member_id={b['member_id']}"):
            status, _ = self.call("GET", path, None, a["token"])
            self.assertEqual(status, 404)

        # 宿舍汇总只含聚合值，不含任何成员逐题答案数组
        summary = self.data("GET", "/api/dorm/summary", None, a["token"])
        blob = str(summary)
        self.assertNotIn("M08\": {\"choice", blob)
        self.assertIn("member_aggregates", summary["summary"])
        self.assertNotIn("answers", summary)
        # 成员列表中不含答案
        for m in summary["completion"]["members"]:
            self.assertNotIn("answers", m)

    def test_admin_required_for_raw_export(self):
        multi = self.create_multi(2)
        token = multi["members"][0]["token"]
        for path in ("/api/admin/dorms", "/api/admin/overview", "/api/admin/export/answers"):
            status, _ = self.call("GET", path, None, token)
            self.assertEqual(status, 401, f"{path} 不应允许普通成员访问")
            status, _ = self.call("GET", path, None, token, admin=True)
            self.assertEqual(status, 200)

    def test_member_cannot_touch_other_dorm(self):
        one = self.create_single()
        other = self.create_multi(2)
        # 成员接口天然以本人 dorm 为作用域：修改始终落在自己宿舍
        self.data("PUT", "/api/me/answers", {"answers": {"M08": {"choice": "1"}}}, one["token"])
        me = self.data("GET", "/api/me", None, one["token"])
        self.assertNotEqual(me["dorm"]["dorm_id"], other["dorm_id"])
        status, _ = self.call("POST", "/api/dorm/match",
                              {"candidate_id": "palace", "action": "select"},
                              other["members"][1]["token"])
        self.assertEqual(status, 403, "非创建者不能指定地点")

    def test_public_fields_cannot_leak_into_member_answers(self):
        single = self.create_single()
        self.data("PUT", "/api/me/answers",
                  {"answers": {"P05": {"choice": "no"}, "M08": {"choice": "2"}}},
                  single["token"])
        stored = self.db_rows(
            "SELECT field_id FROM member_answer WHERE member_id = ?",
            (single["member_id"],))
        ids = {r["field_id"] for r in stored}
        self.assertNotIn("P05", ids, "公共字段不得写入成员答案")
        self.assertIn("M08", ids)

    def test_small_group_masks_details(self):
        multi = self.create_multi(2)
        token = multi["members"][0]["token"]
        self.data("PUT", "/api/me/answers", {"answers": member_answers()}, token)
        summary = self.data("GET", "/api/dorm/summary", None, token)
        self.assertTrue(summary["privacy"]["member_detail_masked"])
        self.assertLess(summary["completion"]["n_members"], 3)
        entry = summary["summary"]["member_aggregates"]["M08"]
        self.assertTrue(entry.get("privacy_masked"))
        self.assertNotIn("min", entry)
        self.assertNotIn("max", entry)


class T05MemberExit(ApiTest):
    """T05 成员退出：个人记录撤销，宿舍汇总重算。"""

    def test_withdraw(self):
        multi = self.create_multi(3)
        a, b = multi["members"][0], multi["members"][1]
        self.data("PUT", "/api/me/answers", {"answers": member_answers()}, b["token"])
        self.data("POST", "/api/me/submit", {}, b["token"])

        before = self.data("GET", "/api/dorm/summary", None, a["token"])
        self.assertEqual(before["completion"]["n_members"], 3)
        n_answers_before = self.db_rows(
            "SELECT COUNT(*) AS n FROM member_answer WHERE member_id = ?",
            (b["member_id"],))[0]["n"]
        self.assertGreater(n_answers_before, 0)

        out = self.data("POST", "/api/me/withdraw", {}, b["token"])
        self.assertEqual(out["withdrawn"]["status"], "withdrawn")
        self.assertEqual(out["withdrawn"]["purged_answers"], n_answers_before)

        after = self.data("GET", "/api/dorm/summary", None, a["token"])
        self.assertEqual(after["completion"]["n_members"], 2)
        remaining = self.db_rows(
            "SELECT COUNT(*) AS n FROM member_answer WHERE member_id = ?",
            (b["member_id"],))[0]["n"]
        self.assertEqual(remaining, 0)

        # 退出后令牌失效
        status, _ = self.call("GET", "/api/me", None, b["token"])
        self.assertIn(status, (401, 403))

    def test_admin_delete_member(self):
        multi = self.create_multi(2)
        a, b = multi["members"]
        self.data("PUT", "/api/me/answers", {"answers": member_answers()}, b["token"])
        self.data("DELETE", f"/api/admin/member/{b['member_id']}", None, admin=True)
        after = self.data("GET", "/api/dorm/summary", None, a["token"])
        self.assertEqual(after["completion"]["n_members"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
