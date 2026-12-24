"""问卷 V2.0 与规则池的规格一致性测试（对应交付清单第 1 项）。"""

from __future__ import annotations

import unittest

from app.survey import SURVEY
from app.survey.v2 import M21_ROWS, M33_ROWS
from app.rules import (
    DELETED_IDENTITIES,
    EXCLUDED_PLACES,
    FORBIDDEN_SPECIES,
    IDENTITIES,
    MANUAL_IDENTITIES,
    PLACES,
    PERSON_RULES,
    PLACE_RULES,
    SPECIES,
    validate_catalog,
)
from tests.base import ApiTest


class SurveyDefinitionTest(ApiTest):
    def test_field_inventory(self):
        ids = [f.id for f in SURVEY.fields]
        self.assertEqual(len(ids), 68)
        self.assertEqual([f.id for f in SURVEY.fields_p],
                         [f"P{i:02d}" for i in range(1, 23)])
        self.assertEqual([f.id for f in SURVEY.fields_m],
                         [f"M{i:02d}" for i in range(1, 41)])
        self.assertEqual([f.id for f in SURVEY.fields_a],
                         ["A01", "A02", "A03", "A04", "A05", "A06"])
        self.assertEqual(len(set(ids)), len(ids), "字段编号不得重复")

    def test_exact_prompts(self):
        expected = {
            "A01": "你希望以哪种方式填写？",
            "A04": "请输入宿舍填写码（加入时显示）",
            "P01": "宿舍名义床位/人数是多少？",
            "P08": "最近一个完整统计周期，宿舍总用电量是多少？",
            "P11": "宿舍公共区域有哪些设备？",
            "P22": "最近30天宿舍缴费或充值电费多少次？",
            "M01": "最近30天，你实际在这间宿舍居住多少天？",
            "M21": "最近30天，你进行以下活动的频率？",
            "M33": "以下协作行为与你的实际情况符合程度如何？",
            "M39": "你通常几点入睡？",
            "M40": "你还有什么希望补充说明的情况？",
        }
        for fid, prompt in expected.items():
            self.assertEqual(SURVEY.field(fid).prompt, prompt, fid)

    def test_required_and_optional(self):
        optional = {f.id for f in SURVEY.fields if not f.required}
        self.assertEqual(optional, {"A06", "P04", "P08", "P22", "M40"},
                         "只有 P04/P08/P22/M40 与非输入的 A06 可以非必填")

    def test_conditional_logic(self):
        a4 = SURVEY.field("A04").conditions
        self.assertEqual(a4, {"field": "A03", "op": "eq", "value": "join"})
        a5 = SURVEY.field("A05").conditions
        self.assertEqual(a5, {"field": "A03", "op": "eq", "value": "create"})
        for fid in ("P09", "P10"):
            self.assertEqual(SURVEY.field(fid).conditions,
                             {"field": "P08", "op": "answered"})

    def test_matrix_definitions(self):
        m21 = SURVEY.field("M21")
        self.assertEqual([r.code for r in m21.rows], [r.code for r in M21_ROWS])
        self.assertEqual(len(m21.rows), 13)
        self.assertEqual([l.label for l in m21.levels],
                         ["每周0天", "每周1天", "每周2天", "每周3–4天",
                          "每周5–6天", "每天或几乎每天", "不适用"])
        m33 = SURVEY.field("M33")
        self.assertEqual(len(m33.rows), 6)
        self.assertEqual([r.label for r in m33.rows][0], "主动发起共同活动")
        for fid, src in (("P12", "P11"), ("P21", "P11"), ("M03", "M02"), ("M38", "M02")):
            self.assertEqual(SURVEY.field(fid).rows_from, src, fid)

    def test_missing_option_codes(self):
        self.assertEqual(SURVEY.field("P05").option("dk").na, "NA_DONT_KNOW")
        self.assertEqual(SURVEY.field("P22").option("decline").na, "NA_DECLINE")
        self.assertEqual(SURVEY.field("P09").option("na").na, "NA_NOT_APPLICABLE")
        self.assertEqual(SURVEY.field("P08").option("dk").na, "NA_DONT_KNOW")
        self.assertIsNone(SURVEY.field("P13").option("yes_enforced").na)

    def test_survey_json_for_ui(self):
        payload = self.data("GET", "/api/survey")
        self.assertEqual(payload["version"], "2.0")
        self.assertEqual(len(payload["fields"]), 68)
        ids = {f["id"] for f in payload["fields"]}
        self.assertIn("M21", ids)
        self.assertEqual(len(payload["sections"]), 3)

    def test_intro_disclosure(self):
        self.assertIn("不收集姓名、学号、手机号和具体门牌号", SURVEY.intro)
        self.assertIn("宿舍总电量自愿填写", SURVEY.intro)
        self.assertIn("个人答案不向室友逐条展示", SURVEY.intro)
        self.assertIn("最近30天", SURVEY.intro)


class CatalogTest(ApiTest):
    def test_catalog_is_clean(self):
        self.assertEqual(validate_catalog(), [])

    def test_species_pool_exact(self):
        names = {s.name for s in SPECIES}
        self.assertEqual(len(SPECIES), 21)
        for bad in FORBIDDEN_SPECIES:
            self.assertNotIn(bad, names)
        self.assertIn("奶龙", names)
        self.assertIn("奶蛙", names)
        # 2026-12 改名：牛 -> 牛马
        self.assertIn("牛马", names)
        self.assertNotIn("牛", names)

    def test_identity_pool(self):
        names = {s.name for s in (*IDENTITIES, *MANUAL_IDENTITIES)}
        self.assertEqual(len(IDENTITIES), 16)
        self.assertIn("戏园名角", names)
        for bad in DELETED_IDENTITIES:
            self.assertNotIn(bad, names)
        self.assertNotIn("掌门弟子", names)
        self.assertNotIn("科研修士", names)

    def test_place_pool(self):
        names = {p.name for p in PLACES}
        self.assertEqual(len(PLACES), 24)
        for bad in EXCLUDED_PLACES:
            self.assertNotIn(bad, names)
        self.assertIn("赛博回收站", names)
        self.assertNotIn("赛博废品回收站", names)
        self.assertIn("盘丝洞", names)
        self.assertNotIn("充电线盘丝洞", names)
        # 2026-12 恢复的两个地点
        self.assertIn("冷宫", names)
        self.assertIn("地下王国", names)
        optional = {p.name for p in PLACES if p.optional}
        self.assertEqual(optional, {"狗熊岭", "青青草原", "地下王国"})

    def test_rule_structure(self):
        for rule in PERSON_RULES:
            self.assertTrue(rule.rule_id)
            self.assertTrue(rule.rule_version)
            if rule.mode == "manual_only":
                continue
            self.assertTrue(rule.required_groups, rule.rule_id)
            direct = [g for g in rule.groups if g.direct]
            self.assertTrue(direct, f"{rule.rule_id} 缺少直接证据组")
            if rule.mode == "auto":
                # 自动匹配必须至少两个独立证据维度
                self.assertGreaterEqual(len({g.dimension for g in rule.groups}), 2,
                                        f"{rule.rule_id} 证据维度不足")
        for rule in PLACE_RULES:
            if rule.mode == "manual_only":
                continue
            self.assertTrue(rule.required_groups, rule.rule_id)
            self.assertTrue(any(g.direct for g in rule.groups), rule.rule_id)

    def test_no_duplicate_rule_ids(self):
        ids = [r.rule_id for r in (*PERSON_RULES, *PLACE_RULES)]
        self.assertEqual(len(ids), len(set(ids)))

    def test_manual_only_identities(self):
        manual = {r.candidate_id for r in PERSON_RULES if r.mode == "manual_only"}
        for cid in ("empty_nester", "left_behind_child", "tribulation_fail",
                    "slacker_immortal", "early_retiree", "cold_palace_consort",
                    "royal_relative", "mage_apprentice", "cultivator", "opera_star"):
            self.assertIn(cid, manual, cid)

    def test_meta_endpoint(self):
        meta = self.data("GET", "/api/meta")
        self.assertEqual(meta["survey_version"], "2.0")
        self.assertEqual(len(meta["species"]), 21)
        self.assertEqual(len(meta["places"]), 24)
        self.assertTrue(any("不是科学人格" in n for n in meta["notices"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
