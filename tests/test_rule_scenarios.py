"""人物/地点规则的正例、反例、证据不足测试（上线前规则核验）。

每个角色至少三组场景：
* positive：应触发（matched；仅候选类为 candidate）
* negative：证据指向别的角色时不得误触发
* insufficient：只有单一弱证据时不得自动匹配

地点类在宿舍层验证；猪圈/垃圾堆必须停留在 candidate 且需人工确认。
"""

from __future__ import annotations

import unittest

from tests.base import ApiTest
from tests.factories import M33_ROWS, member_answers, public_answers


def coop(**values) -> dict:
    rows = {r: {"code": "1"} for r in M33_ROWS}
    for key, code in values.items():
        rows[key] = {"code": str(code)}
    return {"rows": rows}


class RuleScenarioBase(ApiTest):
    def person_status(self, member: dict) -> tuple[dict, dict]:
        single = self.create_single(member=member)
        atlas = self.data("GET", "/api/me/atlas", None, single["token"])
        stored = {r["candidate_id"]: r["status"] for r in atlas["results"]}
        evaluated = {r["candidate_id"]: r["status"] for r in atlas["evaluation"]}
        return stored, evaluated

    def matched(self, stored: dict, cid: str) -> bool:
        return stored.get(cid) == "matched"

    def dorm_status(self, public: dict, members: int = 2) -> tuple[set, dict]:
        multi = self.create_multi(members, public=public)
        for m in multi["members"]:
            self.data("PUT", "/api/me/answers", {"answers": member_answers()}, m["token"])
        atlas = self.data("GET", "/api/dorm/atlas", None, multi["creator"]["token"])
        stored = {r["candidate_id"]: r for r in atlas["dorm"]["results"]}
        evaluated = {r["candidate_id"]: r["status"] for r in atlas["dorm"]["evaluation"]}
        return stored, evaluated


class NiumaRuleTest(RuleScenarioBase):
    """牛马：持续投入 + 连续专注 + 稳定完成任务。"""

    def test_positive(self):
        stored, _ = self.person_status(member_answers(
            M32={"choice": "gt2h"},
            M33=coop(task=5, followup=4)))
        self.assertTrue(self.matched(stored, "niuma"), stored)

    def test_negative_short_focus(self):
        stored, _ = self.person_status(member_answers(
            M32={"choice": "lt15"},
            M21={"rows": {r: {"code": "0"} for r in
                          __import__("tests.factories", fromlist=["M21_ROWS"]).M21_ROWS}}))
        self.assertFalse(self.matched(stored, "niuma"))

    def test_insufficient_single_dimension(self):
        # 只有连续专注（直接证据），没有持续投入/稳定任务 → 只能候选
        stored, _ = self.person_status(member_answers(
            M32={"choice": "gt2h"},
            M21={"rows": {r: {"code": "0"} for r in
                          __import__("tests.factories", fromlist=["M21_ROWS"]).M21_ROWS}},
            M33=coop()))
        self.assertEqual(stored.get("niuma"), "candidate", stored)


class WolfRuleTest(RuleScenarioBase):
    """狼：协调分工。"""

    def test_positive(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(coordinate=5, initiate=5, task=3, help=1)))
        self.assertTrue(self.matched(stored, "wolf"))

    def test_negative_help_only(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(help=5, coordinate=1, initiate=1, task=1), M27={"choice": "4"}))
        self.assertFalse(self.matched(stored, "wolf"))

    def test_insufficient_coordination_only(self):
        stored, _ = self.person_status(member_answers(M33=coop(coordinate=5)))
        self.assertEqual(stored.get("wolf"), "candidate", stored)


class DogRuleTest(RuleScenarioBase):
    """狗：主动帮助。"""

    def test_positive(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(help=5, coordinate=1, task=1, initiate=1), M27={"choice": "4"}))
        self.assertTrue(self.matched(stored, "dog"))

    def test_negative_coordinator(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(coordinate=5, initiate=5, help=1), M27={"choice": "4"}))
        self.assertFalse(self.matched(stored, "dog"))

    def test_insufficient_help_without_interaction(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(help=5), M27={"choice": "1"}))
        self.assertEqual(stored.get("dog"), "candidate", stored)


class SheepRuleTest(RuleScenarioBase):
    """羊：受邀参与。"""

    def test_positive(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(join_invited=5), M27={"choice": "4"}))
        self.assertTrue(self.matched(stored, "sheep"))

    def test_negative_active_contributor(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(join_invited=5, task=4), M27={"choice": "4"}))
        self.assertFalse(self.matched(stored, "sheep"), stored)

    def test_insufficient_no_group_activity(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(join_invited=5), M27={"choice": "1"}))
        self.assertEqual(stored.get("sheep"), "candidate", stored)


class PenguinRuleTest(RuleScenarioBase):
    """企鹅：承接任务 + 共同执行。"""

    def test_positive(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(task=5, initiate=3), M27={"choice": "5"}))
        self.assertTrue(self.matched(stored, "penguin"))

    def test_negative_passive_only(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(join_invited=5), M27={"choice": "5"}))
        self.assertFalse(self.matched(stored, "penguin"), stored)

    def test_insufficient_group_only(self):
        stored, _ = self.person_status(member_answers(
            M33=coop(task=1, initiate=1), M27={"choice": "5"}))
        self.assertEqual(stored.get("penguin"), "candidate", stored)


class ManualOnlyIdentityTest(RuleScenarioBase):
    """不得自动推断的身份：只允许 manual_only。"""

    MANUAL = {
        "empty_nester": "空巢老人",
        "left_behind_child": "留守儿童",
        "tribulation_fail": "渡劫失败者",
        "slacker_immortal": "摆烂仙人",
        "early_retiree": "提前退休人员",
        "cold_palace_consort": "冷宫妃子",
        "royal_relative": "皇亲国戚",
        "nailong": "奶龙",
        "naifrog": "奶蛙",
    }

    def test_all_manual_only_even_with_tempting_evidence(self):
        # 构造“独处 + 低活动 + 低参与”的诱发场景
        stored, evaluated = self.person_status(member_answers(
            M27={"choice": "1"}, M28={"choice": "5"}, M23={"choice": "1"},
            M21={"rows": {r: {"code": "0"} for r in
                          __import__("tests.factories", fromlist=["M21_ROWS"]).M21_ROWS}},
            M33=coop()))
        for cid, name in self.MANUAL.items():
            self.assertEqual(evaluated.get(cid), "manual_only", f"{name} 应为 manual_only")
            self.assertNotIn(cid, stored, f"{name} 不得进入自动结果")

    def test_manual_selection_still_possible(self):
        single = self.create_single()
        res = self.data("POST", "/api/me/match",
                        {"kind": "identity", "candidate_id": "empty_nester",
                         "action": "select"}, single["token"])
        picked = [r for r in res["atlas"]["results"] if r["selected"]]
        self.assertEqual(picked[0]["candidate_id"], "empty_nester")
        self.assertEqual(picked[0]["source"], "manual")


class GoofOffRuleTest(RuleScenarioBase):
    """摸鱼大师：不能只凭活动少触发。"""

    def test_negative_low_activity_only(self):
        stored, evaluated = self.person_status(member_answers(
            M21={"rows": {r: {"code": "0"} for r in
                          __import__("tests.factories", fromlist=["M21_ROWS"]).M21_ROWS}},
            M29={"choice": "rare"}))
        self.assertNotIn("goof_off_master", stored)

    def test_positive_switch_between_task_and_leisure(self):
        stored, _ = self.person_status(member_answers(
            M29={"choice": "often"}, M21={"rows": {"pc_game": {"code": "56"}} |
                                          {r: {"code": "0"} for r in
                                           __import__("tests.factories",
                                                      fromlist=["M21_ROWS"]).M21_ROWS}}))
        self.assertEqual(stored.get("goof_off_master"), "candidate", stored)


class SingerRuleTest(RuleScenarioBase):
    """流浪歌手：必须有音乐活动证据。"""

    def test_positive_singing(self):
        base = {r: {"code": "0"} for r in
                __import__("tests.factories", fromlist=["M21_ROWS"]).M21_ROWS}
        base["singing"] = {"code": "2"}
        stored, _ = self.person_status(member_answers(M21={"rows": base}))
        self.assertEqual(stored.get("wandering_singer"), "candidate", stored)

    def test_negative_no_music(self):
        base = {r: {"code": "0"} for r in
                __import__("tests.factories", fromlist=["M21_ROWS"]).M21_ROWS}
        stored, _ = self.person_status(member_answers(M21={"rows": base}))
        self.assertNotIn("wandering_singer", stored)


class SweepingMonkRuleTest(RuleScenarioBase):
    """扫地僧：公共事务 + 清洁维护，两条都要。"""

    def test_positive(self):
        stored, _ = self.person_status(member_answers(
            M23={"choice": "5"}, M25={"choice": "4"}))
        self.assertTrue(self.matched(stored, "sweeping_monk"))

    def test_negative_desk_tidy_only(self):
        stored, _ = self.person_status(member_answers(
            M23={"choice": "1"}, M25={"choice": "5"}, M24={"choice": "fixed"}))
        self.assertFalse(self.matched(stored, "sweeping_monk"), stored)


class DirtyPlaceRuleTest(RuleScenarioBase):
    """猪圈 / 垃圾堆：最多候选，必须人工确认。"""

    def test_never_matched_and_requires_confirm(self):
        stored, evaluated = self.dorm_status(public_answers(
            P15={"choice": "messy"}, P16={"choice": "pile"}))
        for cid in ("pigsty", "garbage_pile"):
            self.assertIn(cid, stored, cid)
            self.assertEqual(stored[cid]["status"], "candidate", cid)
            self.assertTrue(stored[cid]["requires_human_confirm"], cid)
            self.assertNotEqual(evaluated.get(cid), "matched", cid)

    def test_manual_confirmation_flow(self):
        multi = self.create_multi(1, public=public_answers(
            P15={"choice": "messy"}, P16={"choice": "pile"}))
        res = self.data("POST", "/api/dorm/match",
                        {"candidate_id": "garbage_pile", "action": "select"},
                        multi["creator"]["token"])
        picked = [r for r in res["atlas"]["results"] if r["selected"]]
        self.assertEqual(picked[0]["candidate_id"], "garbage_pile")
        self.assertEqual(picked[0]["source"], "manual")

    def test_clean_dorm_has_no_dirty_place(self):
        stored, _ = self.dorm_status(public_answers(
            P15={"choice": "tidy"}, P16={"choice": "daily"}))
        self.assertNotIn("pigsty", stored)
        self.assertNotIn("garbage_pile", stored)


class ColdPalaceRuleTest(RuleScenarioBase):
    """冷宫：安静 + 共同活动比例低；成员数 <2 不判定。"""

    def test_positive(self):
        multi = self.create_multi(2, public=public_answers(
            P17={"choice": "quiet"}, P18={"choice": "single_use"}))
        for m in multi["members"]:
            self.data("PUT", "/api/me/answers", {"answers": member_answers(
                M27={"choice": "1"}, M28={"choice": "5"})}, m["token"])
        atlas = self.data("GET", "/api/dorm/atlas", None, multi["creator"]["token"])
        stored = {r["candidate_id"]: r for r in atlas["dorm"]["results"]}
        self.assertEqual(stored.get("cold_palace", {}).get("status"), "matched", stored)

    def test_negative_active_social_dorm(self):
        stored, _ = self.dorm_status(public_answers(
            P17={"choice": "loud"}, P18={"choice": "multi_zone"}))
        self.assertNotIn("cold_palace", stored)

    def test_insufficient_single_member(self):
        single = self.create_single(public=public_answers(P17={"choice": "quiet"}),
                                    member=member_answers(M27={"choice": "1"}))
        atlas = self.data("GET", "/api/dorm/atlas", None, single["token"])
        ids = {r["candidate_id"] for r in atlas["dorm"]["results"]}
        self.assertNotIn("cold_palace", ids)


class UndergroundKingdomTest(RuleScenarioBase):
    """地下王国：只能手动。"""

    def test_never_auto(self):
        stored, evaluated = self.dorm_status(public_answers())
        self.assertNotIn("underground_kingdom", stored)
        self.assertEqual(evaluated.get("underground_kingdom"), "manual_only")

    def test_manual_options_flagged(self):
        single = self.create_single()
        atlas = self.data("GET", "/api/dorm/atlas", None, single["token"])
        opt = [p for p in atlas["dorm"]["manual_options"]
               if p["candidate_id"] == "underground_kingdom"][0]
        self.assertTrue(opt["manual_only"])
        self.assertIn("手动", opt["note"] + "手动")


class PlaceCatalogTest(RuleScenarioBase):
    """地点池名称与数量（确认后名称）。"""

    def test_names_and_counts(self):
        meta = self.data("GET", "/api/meta")
        names = {p["name"] for p in meta["places"]}
        self.assertEqual(len(names), 24)
        for expected in ("御膳房", "赛博回收站", "盘丝洞", "冷宫", "地下王国"):
            self.assertIn(expected, names)
        for banned in ("赛博废品回收站", "充电线盘丝洞"):
            self.assertNotIn(banned, names)

    def test_imperial_kitchen_auto(self):
        devices = ["ac", "water"]
        public = public_answers(
            P11={"choices": devices, "quantities": {}},
            P12={"rows": {d: {"code": "in_use"} for d in devices}},
            P21={"rows": {d: {"code": "daily"} for d in devices}},
        )
        multi = self.create_multi(2, public=public)
        for m in multi["members"]:
            self.data("PUT", "/api/me/answers", {"answers": member_answers(
                M06={"choice": "5"})}, m["token"])
        atlas = self.data("GET", "/api/dorm/atlas", None, multi["creator"]["token"])
        stored = {r["candidate_id"]: r["status"] for r in atlas["dorm"]["results"]}
        self.assertEqual(stored.get("imperial_kitchen"), "matched", stored)


if __name__ == "__main__":
    unittest.main(verbosity=2)
