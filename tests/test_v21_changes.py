"""V2.1 变更验证：牛马改名、必填一致性、地点恢复、规则区分、M40 脱敏、样本单位。"""

from __future__ import annotations

import json
import unittest

from app.privacy import redact_pii
from app.rules import (
    PERSON_RULES,
    PLACE_RULES,
    SPECIES,
    species_by_id,
)
from app.survey import SURVEY
from tests.base import ApiTest
from tests.factories import (
    M33_ROWS,
    member_answers,
    public_answers,
)


def coop(**values) -> dict:
    """构造 M33 协作矩阵答案，未指定的项默认 1（从不）。"""
    rows = {r: {"code": "1"} for r in M33_ROWS}
    for key, code in values.items():
        rows[key] = {"code": str(code)}
    return {"rows": rows}


class NiumaRenameTest(ApiTest):
    """牛 -> 牛马 的统一改名。"""

    def test_catalog_has_niuma_not_niu(self):
        names = {s.name for s in SPECIES}
        self.assertIn("牛马", names)
        self.assertNotIn("牛", names)
        self.assertEqual(len(SPECIES), 21)
        s = species_by_id("niuma")
        self.assertIsNotNone(s)
        self.assertEqual(s.name, "牛马")
        self.assertIsNone(species_by_id("ox"), "旧的 ox 候选不应再存在")

    def test_rule_renamed_and_features_kept(self):
        rule = next(r for r in PERSON_RULES if r.candidate_kind == "species"
                    and r.candidate_name == "牛马")
        self.assertEqual(rule.rule_id, "PS-NIUMA-01")
        self.assertEqual(rule.candidate_id, "niuma")
        dims = {g.dimension for g in rule.groups}
        self.assertEqual(dims, {"连续专注时长", "持续性活动频率", "稳定完成任务"})
        self.assertIn("持续投入", rule.explanation)
        self.assertIn("连续专注", rule.explanation)
        self.assertIn("稳定做完", rule.explanation)
        # 旧 rule_id 不得再出现在任何规则里
        self.assertNotIn("PS-OX-01", {r.rule_id for r in PERSON_RULES})

    def test_meta_endpoint_uses_niuma(self):
        meta = self.data("GET", "/api/meta")
        names = {s["name"] for s in meta["species"]}
        self.assertIn("牛马", names)
        self.assertNotIn("牛", names)
        ids = {s["id"] for s in meta["species"]}
        self.assertIn("niuma", ids)
        self.assertNotIn("ox", ids)

    def test_match_result_uses_niuma(self):
        single = self.create_single(member=member_answers(M32={"choice": "gt2h"}))
        atlas = self.data("GET", "/api/me/atlas", None, single["token"])
        niuma = [r for r in atlas["results"] if r["candidate_id"] == "niuma"]
        self.assertTrue(niuma, "连续专注 2 小时以上应触发牛马")
        self.assertEqual(niuma[0]["candidate_name"], "牛马")
        self.assertIn("PS-NIUMA-01", niuma[0]["rule_ids"])
        # 库内与接口都不得再出现旧名称
        rows = self.db_rows("SELECT candidate_id FROM match_result WHERE subject_id = ?",
                            (single["member_id"],))
        self.assertNotIn("ox", {r["candidate_id"] for r in rows})
        for r in atlas["results"]:
            self.assertNotEqual(r["candidate_name"], "牛")

    def test_migration_rewrites_legacy_rows(self):
        # 模拟旧版本留下的数据，再执行迁移 003 的等价 SQL
        self.conn.execute(
            "INSERT INTO match_result (match_id, subject_id, subject_type, candidate_id,"
            " candidate_kind, score, evidence_json, status, rule_ids_json, rule_version,"
            " source, selected, created_at, updated_at)"
            " VALUES ('MR-legacy', 'M-legacy', 'member', 'ox', 'species', 80,"
            " ?, 'matched', ?, '1.0.0', 'auto', 0, '2026-01-01T00:00:00+00:00',"
            " '2026-01-01T00:00:00+00:00')",
            (json.dumps({"rule_id": "PS-OX-01", "candidate_id": "ox",
                         "candidate_name": "牛"}, ensure_ascii=False),
             json.dumps(["PS-OX-01"])))
        sql = (__import__("pathlib").Path(__file__).resolve().parent.parent
               / "app" / "migrations" / "003_rename_niuma.sql").read_text(encoding="utf-8")
        self.conn.executescript(sql)
        row = self.db_rows("SELECT candidate_id, rule_ids_json, evidence_json"
                           " FROM match_result WHERE match_id = 'MR-legacy'")[0]
        self.assertEqual(row["candidate_id"], "niuma")
        self.assertIn("PS-NIUMA-01", row["rule_ids_json"])
        self.assertIn("牛马", row["evidence_json"])
        self.assertNotIn('"牛"', row["evidence_json"])


class RequiredVisibilityTest(ApiTest):
    """必填状态必须跟随跳题路径，不能把不适用的字段算成缺失。"""

    def test_p09_p10_not_required_without_p08(self):
        res = self.data("POST", "/api/dorm", {"mode": "single", "consent": True})
        token = res["member"]["token"]
        self.data("PUT", "/api/dorm/public",
                  {"answers": {"P01": {"value": 4}, "P02": {"value": 4},
                               "P03": {"value": 30}, "P05": {"choice": "yes"}}}, token)
        summary = self.data("GET", "/api/dorm/summary", None, token)
        missing = summary["completion"]["public_missing_required"]
        self.assertNotIn("P09", missing)
        self.assertNotIn("P10", missing)
        # 真正缺的必填仍然要被列出
        self.assertIn("P06", missing)

    def test_p09_p10_required_once_p08_answered(self):
        res = self.data("POST", "/api/dorm", {"mode": "single", "consent": True})
        token = res["member"]["token"]
        self.data("PUT", "/api/dorm/public",
                  {"answers": {"P08": {"value": 120.0}}}, token)
        summary = self.data("GET", "/api/dorm/summary", None, token)
        missing = summary["completion"]["public_missing_required"]
        self.assertIn("P09", missing)
        self.assertIn("P10", missing)

    def test_p08_na_keeps_p09_p10_out_of_required(self):
        res = self.data("POST", "/api/dorm", {"mode": "single", "consent": True})
        token = res["member"]["token"]
        self.data("PUT", "/api/dorm/public",
                  {"answers": {"P08": {"na": "NA_DONT_KNOW"}}}, token)
        summary = self.data("GET", "/api/dorm/summary", None, token)
        self.assertNotIn("P09", summary["completion"]["public_missing_required"])
        self.assertNotIn("P10", summary["completion"]["public_missing_required"])

    def test_member_required_flags_match_spec(self):
        expected_optional = {"A06", "P04", "P08", "P22", "M40"}
        actual = {f.id for f in SURVEY.fields if not f.required}
        self.assertEqual(actual, expected_optional)


class RestoredPlacesTest(ApiTest):
    """恢复的地点：冷宫（可自动匹配）+ 地下王国（仅手动）。"""

    def test_pool_contains_both(self):
        meta = self.data("GET", "/api/meta")
        names = {p["name"] for p in meta["places"]}
        self.assertIn("冷宫", names)
        self.assertIn("地下王国", names)
        self.assertEqual(len(meta["places"]), 24)
        rule_ids = {r.rule_id for r in PLACE_RULES}
        self.assertIn("PL-LENGGONG-01", rule_ids)
        self.assertIn("PL-DIXIAWANG-01", rule_ids)
        underground = next(r for r in PLACE_RULES
                           if r.candidate_id == "underground_kingdom")
        self.assertEqual(underground.mode, "manual_only")
        self.assertEqual(underground.groups, ())

    def test_cold_palace_matches_quiet_detached_dorm(self):
        multi = self.create_multi(2, public=public_answers(
            P17={"choice": "quiet"}, P18={"choice": "single_use"}))
        for m in multi["members"]:
            self.data("PUT", "/api/me/answers", {"answers": member_answers(
                M27={"choice": "1"}, M28={"choice": "5"})}, m["token"])
        atlas = self.data("GET", "/api/dorm/atlas", None, multi["creator"]["token"])
        cold = [r for r in atlas["dorm"]["results"] if r["candidate_id"] == "cold_palace"]
        self.assertTrue(cold, "安静且共同活动极少的宿舍应产生冷宫")
        self.assertIn(cold[0]["status"], ("matched", "candidate"))
        self.assertEqual(cold[0]["evidence"]["rule_id"], "PL-LENGGONG-01")

    def test_cold_palace_needs_two_members(self):
        single = self.create_single(public=public_answers(P17={"choice": "quiet"}),
                                    member=member_answers(M27={"choice": "1"}))
        atlas = self.data("GET", "/api/dorm/atlas", None, single["token"])
        ids = {r["candidate_id"] for r in atlas["dorm"]["results"]}
        self.assertNotIn("cold_palace", ids, "单人宿舍不能被判定为冷宫")

    def test_underground_kingdom_manual_only(self):
        single = self.create_single()
        atlas = self.data("GET", "/api/dorm/atlas", None, single["token"])
        self.assertNotIn("underground_kingdom",
                         {r["candidate_id"] for r in atlas["dorm"]["results"]})
        opt = [p for p in atlas["dorm"]["manual_options"]
               if p["candidate_id"] == "underground_kingdom"][0]
        self.assertTrue(opt["manual_only"])
        selected = self.data("POST", "/api/dorm/match",
                             {"candidate_id": "underground_kingdom", "action": "select"},
                             single["token"])
        picked = [r for r in selected["atlas"]["results"] if r["selected"]]
        self.assertEqual(len(picked), 1)
        self.assertEqual(picked[0]["candidate_id"], "underground_kingdom")
        self.assertEqual(picked[0]["source"], "manual")


class RoleDistinctionTest(ApiTest):
    """狼 / 狗 / 羊 / 企鹅 的证据必须互不混同。"""

    def _species(self, member, public=None):
        single = self.create_single(public=public or public_answers(), member=member)
        atlas = self.data("GET", "/api/me/atlas", None, single["token"])
        return {r["candidate_id"]: r["status"] for r in atlas["results"]}

    def test_wolf_needs_coordination(self):
        status = self._species(member_answers(
            M33=coop(coordinate=5, initiate=5, task=4, help=1, join_invited=1),
            M27={"choice": "2"}))
        self.assertEqual(status.get("wolf"), "matched")
        for other in ("dog", "sheep", "penguin"):
            self.assertNotEqual(status.get(other), "matched", other)

    def test_dog_needs_help_not_coordination(self):
        status = self._species(member_answers(
            M33=coop(help=5, coordinate=1, initiate=1, task=1, join_invited=1),
            M27={"choice": "4"}))
        self.assertEqual(status.get("dog"), "matched")
        self.assertNotEqual(status.get("wolf"), "matched")
        self.assertNotEqual(status.get("penguin"), "matched",
                            "只有帮助、没有接活/发起，不应算企鹅")

    def test_sheep_is_passive_participation(self):
        status = self._species(member_answers(
            M33=coop(join_invited=5, task=1, help=1, coordinate=1, initiate=1),
            M27={"choice": "4"}))
        self.assertEqual(status.get("sheep"), "matched")
        self.assertNotEqual(status.get("penguin"), "matched",
                            "纯被动受邀应归羊，不归企鹅")
        self.assertNotEqual(status.get("wolf"), "matched")
        self.assertNotEqual(status.get("dog"), "matched")

    def test_penguin_needs_active_contribution(self):
        status = self._species(member_answers(
            M33=coop(task=5, join_invited=1, help=1, coordinate=1, initiate=3),
            M27={"choice": "5"}))
        self.assertEqual(status.get("penguin"), "matched")
        self.assertNotEqual(status.get("sheep"), "matched")
        self.assertNotEqual(status.get("dog"), "matched")
        self.assertNotEqual(status.get("wolf"), "matched")

    def test_rule_definitions_are_distinct(self):
        by_id = {r.candidate_id: r for r in PERSON_RULES}
        wolf = {g.name for g in by_id["wolf"].groups}
        dog = {g.name for g in by_id["dog"].groups}
        sheep = {g.name for g in by_id["sheep"].groups}
        penguin = {g.name for g in by_id["penguin"].groups}
        self.assertIn("coordinate", wolf)
        self.assertIn("help", dog)
        self.assertIn("invited", sheep)
        self.assertIn("coop_sync", penguin)
        self.assertNotIn("help", wolf)
        self.assertNotIn("coordinate", dog)
        self.assertTrue({r.candidate_id: r for r in PERSON_RULES}["penguin"].exclusions)


class DirtyPlaceConfirmTest(ApiTest):
    """猪圈 / 垃圾堆必须人工确认，不得自动定性。"""

    def test_strong_evidence_still_candidate(self):
        single = self.create_single(public=public_answers(
            P15={"choice": "messy"}, P16={"choice": "pile"}))
        atlas = self.data("GET", "/api/dorm/atlas", None, single["token"])
        by_id = {r["candidate_id"]: r for r in atlas["dorm"]["results"]}
        for cid in ("pigsty", "garbage_pile"):
            self.assertIn(cid, by_id, "强证据应产生候选")
            self.assertEqual(by_id[cid]["status"], "candidate", cid)
            self.assertTrue(by_id[cid]["requires_human_confirm"], cid)
        # 引擎评估里也不允许出现 matched
        evaluation = {r["candidate_id"]: r["status"] for r in atlas["dorm"]["evaluation"]}
        self.assertNotEqual(evaluation.get("pigsty"), "matched")
        self.assertNotEqual(evaluation.get("garbage_pile"), "matched")

    def test_manual_confirmation_marks_manual(self):
        single = self.create_single(public=public_answers(
            P15={"choice": "messy"}, P16={"choice": "pile"}))
        res = self.data("POST", "/api/dorm/match",
                        {"candidate_id": "pigsty", "action": "select"}, single["token"])
        picked = [r for r in res["atlas"]["results"] if r["selected"]]
        self.assertEqual(picked[0]["candidate_id"], "pigsty")
        self.assertEqual(picked[0]["source"], "manual")
        self.assertTrue(picked[0]["evidence"]["manually_selected"])

    def test_without_evidence_no_dirty_place(self):
        single = self.create_single(public=public_answers(
            P15={"choice": "tidy"}, P16={"choice": "daily"}))
        atlas = self.data("GET", "/api/dorm/atlas", None, single["token"])
        ids = {r["candidate_id"] for r in atlas["dorm"]["results"]}
        self.assertNotIn("pigsty", ids)
        self.assertNotIn("garbage_pile", ids)


class FreeTextPrivacyTest(ApiTest):
    """M40 自由文本不得以原文进入匿名导出。"""

    PHONE = "13812345678"
    STUDENT_NO = "20231234567"

    def _dorm_with_text(self):
        member = member_answers(M40={"text": f"我是张三，电话{self.PHONE}，学号{self.STUDENT_NO}"})
        return self.create_single(member=member)

    def test_standard_exports_exclude_free_text(self):
        single = self._dorm_with_text()
        for kind in ("answers", "bundle"):
            status, payload = self.call("GET", f"/api/admin/export/{kind}", None, admin=True)
            self.assertEqual(status, 200)
            raw = payload["__raw__"]
            self.assertNotIn(self.PHONE, raw, kind)
            self.assertNotIn(self.STUDENT_NO, raw, kind)
            self.assertNotIn("张三", raw, kind)
        status, payload = self.call("GET", "/api/admin/export/answers", None, admin=True)
        self.assertNotIn("M40", payload["__raw__"])

    def test_bundle_notes_mention_free_text(self):
        self._dorm_with_text()
        status, payload = self.call("GET", "/api/admin/export/bundle", None, admin=True)
        bundle = json.loads(payload["__raw__"])
        self.assertTrue(any("M40" in n for n in bundle["notes"]))
        self.assertFalse([a for a in bundle["member_answers"] if a["field_id"] == "M40"])

    def test_text_notes_export_is_redacted(self):
        single = self._dorm_with_text()
        status, payload = self.call("GET", "/api/admin/export/text_notes", None, admin=True)
        raw = payload["__raw__"]
        self.assertEqual(status, 200)
        self.assertIn("[已脱敏:手机号]", raw)
        self.assertNotIn(self.PHONE, raw)
        self.assertNotIn(self.STUDENT_NO, raw)
        self.assertIn("人工复核", raw)
        self.assertIn(single["anon"], raw)

    def test_redact_helper_patterns(self):
        text = "电话 13900001111，邮箱 a.b@example.com，身份证 110101199001011234，QQ：123456789"
        out, counts = redact_pii(text)
        self.assertNotIn("13900001111", out)
        self.assertNotIn("a.b@example.com", out)
        self.assertNotIn("110101199001011234", out)
        self.assertNotIn("123456789", out)
        self.assertEqual(counts.get("手机号"), 1)
        self.assertEqual(counts.get("邮箱"), 1)

    def test_member_can_still_read_own_text(self):
        single = self._dorm_with_text()
        me = self.data("GET", "/api/me", None, single["token"])
        self.assertIn(self.PHONE, json.dumps(me["answers"]["M40"], ensure_ascii=False))


class DatasetUnitTest(ApiTest):
    """Dataset A/B：多人填写仍只算一间宿舍，A 只收可核实电量。"""

    def test_multi_member_dorm_one_row_in_both_datasets(self):
        multi = self.create_multi(4, public=public_answers(
            P08={"value": 200.0}, P09={"choice": "meter"}, P10={"value": 30},
            P02={"value": 4}))
        for m in multi["members"]:
            self.data("PUT", "/api/me/answers", {"answers": member_answers()}, m["token"])
        preview = self.data("GET", "/api/admin/cluster/preview", None, admin=True)
        for name in ("A", "B"):
            rows = preview["previews"][name]["rows"]
            self.assertEqual(len(rows), 1, f"Dataset {name} 应只有 1 行")
            self.assertEqual(rows[0]["dorm_id"], multi["dorm_id"])
            self.assertEqual(rows[0]["n_members"], 4)

    def test_dataset_a_excludes_missing_electricity_and_b_keeps(self):
        ok = self.create_single(public=public_answers())
        missing = self.create_single(public=public_answers(P08={"na": "NA_DONT_KNOW"}))
        preview = self.data("GET", "/api/admin/cluster/preview", None, admin=True)
        a_rows = {r["dorm_id"] for r in preview["previews"]["A"]["rows"]}
        b_rows = {r["dorm_id"] for r in preview["previews"]["B"]["rows"]}
        self.assertIn(ok["dorm_id"], a_rows)
        self.assertNotIn(missing["dorm_id"], a_rows)
        self.assertIn(missing["dorm_id"], b_rows)

    def test_feature_sets_differ_only_by_electricity(self):
        from app import features
        a = {s.feature_id for s in features.DATASETS["A"]}
        b = {s.feature_id for s in features.DATASETS["B"]}
        self.assertEqual(a - b, {"dorm.elec_kwh_per_person_day"})
        self.assertEqual(b - a, set())
        for fid in a | b:
            self.assertFalse(fid.startswith(("match.", "role.", "place.")),
                             "趣味字段不得进入聚类矩阵")


if __name__ == "__main__":
    unittest.main(verbosity=2)
