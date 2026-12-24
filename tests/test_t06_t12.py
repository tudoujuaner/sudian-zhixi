"""T06–T12：缺失值、电量、样本单位、追溯、无证据、聚类、导出。"""

from __future__ import annotations

import json
import unittest

from app.clustering import NUMPY_AVAILABLE
from tests.base import ApiTest
from tests.factories import M21_ROWS, member_answers, public_answers


class T06MissingValues(ApiTest):
    """T06 缺失值：不知道 / 不愿回答 / 不适用 / 未填分别存储，不转成 0。"""

    def test_distinct_status_codes(self):
        res = self.data("POST", "/api/dorm", {"mode": "single", "consent": True})
        token = res["member"]["token"]
        self.data("PUT", "/api/dorm/public", {"answers": public_answers()}, token)

        answers = member_answers(
            M05={"na": "NA_NOT_APPLICABLE"},
            M18={"na": "NA_NOT_APPLICABLE"},
        )
        del answers["M39"]  # 未填写 -> NULL（不写记录）
        answers["M08"] = {"na": "NA_DONT_KNOW"}  # 该题无“不清楚”选项，应被拒绝
        status, payload = self.call("PUT", "/api/me/answers", {"answers": answers}, token)
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["error"], "validation_failed")
        bad = [f for f in payload["error"]["fields"] if f["field_id"] == "M08"]
        self.assertTrue(bad, payload)

        answers["M08"] = {"choice": "3"}
        self.data("PUT", "/api/me/answers", {"answers": answers}, token)

        # P08：不知道 vs 不愿回答 的区分
        self.data("PUT", "/api/dorm/public",
                  {"answers": {"P08": {"na": "NA_DONT_KNOW"}}}, token)
        rows = {r["field_id"]: r for r in self.db_rows(
            "SELECT field_id, answer_status, value_json, choice_code FROM member_answer"
            " WHERE member_id = ?", (res["member"]["member_id"],))}
        self.assertEqual(rows["M05"]["answer_status"], "NA_NOT_APPLICABLE")
        self.assertIsNone(rows["M05"]["value_json"], "不适用不得写入数值")
        self.assertNotIn("M39", rows, "未填写不产生记录（NULL 语义）")

        pub = {r["field_id"]: r for r in self.db_rows(
            "SELECT field_id, answer_status, choice_code FROM dorm_public_answer"
            " WHERE dorm_id = ?", (res["dorm"]["dorm_id"],))}
        self.assertEqual(pub["P08"]["answer_status"], "NA_DONT_KNOW")
        self.assertIsNone(pub["P08"]["choice_code"])

        self.data("PUT", "/api/dorm/public",
                  {"answers": {"P08": {"na": "NA_DECLINE"}}}, token)
        pub = {r["field_id"]: r for r in self.db_rows(
            "SELECT field_id, answer_status FROM dorm_public_answer WHERE dorm_id = ?",
            (res["dorm"]["dorm_id"],))}
        self.assertEqual(pub["P08"]["answer_status"], "NA_DECLINE")

        summary = self.data("GET", "/api/dorm/summary", None, token)
        miss = summary["summary"]["missing"]["M05"]
        self.assertEqual(miss["n_not_applicable"], 1)
        self.assertEqual(miss["n_valid"], 0)

    def test_never_coerced_to_zero(self):
        single = self.create_single(public=public_answers(P08={"na": "NA_DONT_KNOW"}))
        feats = {f["feature_id"]: f for f in
                 self.data("GET", "/api/dorm/summary", None, single["token"])["features"]}
        self.assertIsNone(feats["dorm.p08_kwh_raw"]["value"])
        self.assertIsNone(feats["dorm.elec_kwh_per_day"]["value"])
        self.assertEqual(feats["dorm.elec_verifiable"]["value"], 0.0)
        self.assertEqual(feats["dorm.p08_missing_code"]["extra"]["answer_status"],
                         "NA_DONT_KNOW")


class T07Electricity(ApiTest):
    """T07 电量：不填 P08 不插补；P22 不参与电量计算。"""

    def test_no_imputation_and_p22_not_used(self):
        # 不填电量，但缴费次数很高：不得据此推算任何电量
        single = self.create_single(public=public_answers(
            P08={"na": "NA_DONT_KNOW"}, P22={"choice": "4plus"}))
        feats = {f["feature_id"]: f for f in
                 self.data("GET", "/api/dorm/summary", None, single["token"])["features"]}
        self.assertIsNone(feats["dorm.p08_kwh_raw"]["value"])
        self.assertIsNone(feats["dorm.elec_kwh_per_day"]["value"])
        self.assertIsNone(feats["dorm.elec_kwh_per_person_day"]["value"])
        self.assertEqual(feats["dorm.elec_verifiable"]["value"], 0.0)
        # 缴费次数只作描述，不进电量子样本
        self.assertEqual(feats["dorm.p22_payment_count_ordinal"]["value"], 4.0)
        preview = self.data("GET", "/api/admin/cluster/preview", None, admin=True)
        self.assertEqual(preview["previews"]["A"]["n_samples"], 0,
                         "没有 P08 时 Dataset A 必须为空，不得插补")

    def test_per_capita_calculation(self):
        pub = public_answers(P08={"value": 150}, P10={"value": 30}, P02={"value": 4},
                             P09={"choice": "meter"})
        single = self.create_single(public=pub)
        feats = {f["feature_id"]: f for f in
                 self.data("GET", "/api/dorm/summary", None, single["token"])["features"]}
        self.assertAlmostEqual(feats["dorm.elec_kwh_per_day"]["value"], 5.0)
        self.assertAlmostEqual(feats["dorm.elec_kwh_per_person_day"]["value"], 1.25)
        self.assertEqual(feats["dorm.elec_verifiable"]["value"], 1.0)

    def test_estimate_source_not_verifiable(self):
        pub = public_answers(P08={"value": 120}, P10={"value": 30}, P09={"choice": "estimate"})
        single = self.create_single(public=pub)
        feats = {f["feature_id"]: f for f in
                 self.data("GET", "/api/dorm/summary", None, single["token"])["features"]}
        self.assertEqual(feats["dorm.elec_verifiable"]["value"], 0.0)
        preview = self.data("GET", "/api/admin/cluster/preview", None, admin=True)
        self.assertEqual(preview["previews"]["A"]["n_samples"], 0)


class T08SampleUnit(ApiTest):
    """T08 样本单位：同一宿舍多人填写在聚类表中仍只有一行。"""

    def test_multi_members_one_row(self):
        multi = self.create_multi(4)
        for m in multi["members"]:
            self.data("PUT", "/api/me/answers", {"answers": member_answers()}, m["token"])
        preview = self.data("GET", "/api/admin/cluster/preview", None, admin=True)
        rows = preview["previews"]["B"]["rows"]
        self.assertEqual(len(rows), 1, "4 名成员只应产生 1 个宿舍样本")
        self.assertEqual(rows[0]["dorm_id"], multi["dorm_id"])
        self.assertEqual(rows[0]["n_members"], 4)
        self.assertEqual(preview["previews"]["B"]["n_samples"], 1)

    def test_members_do_not_inflate(self):
        for _ in range(3):
            self.create_single()
        preview = self.data("GET", "/api/admin/cluster/preview", None, admin=True)
        self.assertEqual(preview["previews"]["B"]["n_samples"], 3)


class T09MatchTraceability(ApiTest):
    """T09 匹配追溯：每个结果可查看触发字段、证据组、规则版本。"""

    def test_person_evidence_traceable(self):
        single = self.create_single(member=member_answers(
            M08={"choice": "5"}, M09={"choice": "5"}, M11={"choice": "4"},
            M39={"choice": "after01"}))
        atlas = self.data("GET", "/api/me/atlas", None, single["token"])
        stored = atlas["results"]
        self.assertTrue(stored)
        bat = [r for r in stored if r["candidate_id"] == "bat"]
        self.assertTrue(bat, "夜间证据应触发蝙蝠")
        ev = bat[0]["evidence"]
        self.assertEqual(ev["rule_id"], "PS-BAT-01")
        self.assertEqual(ev["rule_version"], "1.0.0")
        self.assertTrue(ev["groups"])
        names = {g["group"] for g in ev["groups"]}
        self.assertEqual(names, {"night", "sleep_late"})
        night = [g for g in ev["groups"] if g["group"] == "night"][0]
        self.assertTrue(night["direct"])
        self.assertIn("M08", night["fields"])
        self.assertIn("value", night["observed"])
        # 夜间证据组只计一次
        self.assertEqual(len([g for g in ev["groups"] if g["group"] == "night"]), 1)

        rows = self.db_rows("SELECT evidence_json, rule_version FROM match_result"
                            " WHERE subject_id = ? AND subject_type = 'member'",
                            (single["member_id"],))
        self.assertTrue(rows)
        blob = json.dumps([json.loads(r["evidence_json"]) for r in rows], ensure_ascii=False)
        self.assertIn("rule_id", blob)
        self.assertIn("groups", blob)

    def test_place_evidence_traceable(self):
        single = self.create_single(public=public_answers(
            P13={"choice": "yes_enforced"},
            P14={"choices": ["rest", "study", "fun"]}))
        dorm = self.data("GET", "/api/dorm/atlas", None, single["token"])
        results = dorm["dorm"]["results"]
        palace = [r for r in results if r["candidate_id"] == "palace"]
        self.assertTrue(palace)
        ev = palace[0]["evidence"]
        self.assertTrue(ev["rule_id"].startswith("PL-"))
        self.assertGreaterEqual(len(ev["groups"]), 2)
        self.assertTrue(any(g["direct"] for g in ev["groups"]))

    def test_manual_selection_marked(self):
        single = self.create_single()
        res = self.data("POST", "/api/me/match",
                        {"kind": "species", "candidate_id": "nailong", "action": "select"},
                        single["token"])
        picked = [r for r in res["atlas"]["results"] if r["selected"]]
        self.assertEqual(len(picked), 1)
        self.assertEqual(picked[0]["source"], "manual")
        self.assertEqual(picked[0]["status"], "manual_only")
        self.assertEqual(picked[0]["evidence"]["score"], 0)


class T10NoEvidence(ApiTest):
    """T10 无证据处理：不满足门槛时输出候选/手动/不匹配，不强行分配。"""

    def test_empty_answers_no_forced_match(self):
        res = self.data("POST", "/api/dorm", {"mode": "single", "consent": True})
        token = res["member"]["token"]
        atlas = self.data("GET", "/api/me/atlas", None, token)
        self.assertEqual(atlas["results"], [], "没有任何答案时不得产生匹配结果")
        self.assertEqual(atlas["status_counts"]["matched"], 0)
        dorm_atlas = self.data("GET", "/api/dorm/atlas", None, token)
        self.assertEqual(dorm_atlas["dorm"]["results"], [])
        self.assertEqual(dorm_atlas["dorm"]["status_counts"]["matched"], 0)

    def test_low_evidence_is_candidate_not_matched(self):
        # 只有一条弱证据：受邀参与，但没有共同活动
        member = member_answers(M27={"choice": "1"},
                                M33={"rows": {r: {"code": "1"} for r in
                                              ["initiate", "coordinate", "task", "help",
                                               "followup", "join_invited"]}})
        member["M33"]["rows"]["join_invited"] = {"code": "4"}
        single = self.create_single(member=member)
        atlas = self.data("GET", "/api/me/atlas", None, single["token"])
        sheep = [r for r in atlas["results"] if r["candidate_id"] == "sheep"]
        self.assertTrue(sheep)
        self.assertEqual(sheep[0]["status"], "candidate",
                         "只有受邀参与、缺少共同活动证据时只能是候选")

    def test_manual_only_never_matched(self):
        single = self.create_single(member=member_answers(
            M08={"choice": "5"}, M09={"choice": "5"}, M11={"choice": "5"},
            M39={"choice": "after01"}))
        atlas = self.data("GET", "/api/me/atlas", None, single["token"])
        manual_ids = {"empty_nester", "left_behind_child", "slacker_immortal",
                      "tribulation_fail", "early_retiree", "nailong", "naifrog"}
        evaluated = {r["candidate_id"]: r["status"] for r in atlas["evaluation"]
                     if r["candidate_kind"] in ("species", "identity")}
        for cid in manual_ids:
            self.assertEqual(evaluated.get(cid), "manual_only", cid)
        for r in atlas["results"]:
            if r["candidate_id"] in manual_ids:
                self.fail(f"{r['candidate_id']} 不应进入自动结果")


@unittest.skipUnless(NUMPY_AVAILABLE,
                     "未安装 numpy：聚类用例跳过（安装 requirements.txt 后完整运行）")
class T11ClusterStability(ApiTest):
    """T11 聚类稳定性：记录随机种子、特征集、K、指标和重复实验结果。"""

    def _make_dorms(self, n: int = 10):
        bands = ["lt2", "2to4", "4to6", "6to8", "gt8"]
        for i in range(n):
            devices = ["ac", "router", "computer", "fridge"] if i % 2 else ["ac", "router"]
            pub = public_answers(
                P19={"choice": bands[i % len(bands)]},
                P02={"value": 2 + (i % 4)},
                P11={"choices": devices,
                     "quantities": {"ac": 1, "router": 1}},
                P12={"rows": {d: {"code": "in_use" if d != "fridge" else "standby"}
                              for d in devices}},
                P21={"rows": {d: {"code": "daily"} for d in devices}},
                P08={"value": 60 + i * 12.5}, P10={"value": 30},
                P09={"choice": "meter"},
            )
            m = member_answers(
                M08={"choice": str(1 + i % 5)},
                M11={"choice": str(1 + (i * 2) % 5)},
                M12={"choice": str(1 + i % 5)},
                M13={"choice": str(1 + (i * 3) % 5)},
                M17={"choice": str(1 + (i * 2) % 5)},
                M06={"choice": str(1 + i % 5)},
                M21={"rows": {r: {"code": ["0", "1", "2", "34", "56", "7"][(i + j) % 6]}
                              for j, r in enumerate(M21_ROWS)}},
            )
            self.create_single(public=pub, member=m)

    def test_insufficient_sample_is_recorded(self):
        self.create_single()
        res = self.data("POST", "/api/admin/cluster/run", {"dataset": "B"}, admin=True)
        self.assertEqual(res["status"], "insufficient_sample")
        self.assertIn("少于", res["metrics"]["reason"])
        runs = self.data("GET", "/api/admin/cluster/runs", None, admin=True)
        self.assertTrue(runs["runs"])
        self.assertEqual(runs["runs"][0]["status"], "insufficient_sample")
        rows = self.db_rows("SELECT COUNT(*) AS n FROM cluster_assignment WHERE run_id = ?",
                            (res["run_id"],))
        self.assertEqual(rows[0]["n"], 0, "样本不足时不得产出簇标签")

    def test_full_run_records_metrics(self):
        self._make_dorms(10)
        res = self.data("POST", "/api/admin/cluster/run", {"dataset": "B"}, admin=True)
        self.assertEqual(res["status"], "completed", res)
        m = res["metrics"]
        self.assertEqual(m["n_dorms"], 10)
        self.assertGreaterEqual(m["selected_k"], 2)
        self.assertEqual(len(m["seeds"]), 10)
        self.assertEqual(len(m["sweep"]), 5)  # k=2..6
        self.assertTrue(all("silhouette_mean" in s for s in m["sweep"]))
        self.assertEqual(len(m["seed_sensitivity"]), 10)
        self.assertGreaterEqual(len(m["bootstrap"]), 20)
        self.assertIn("stable", m)
        self.assertIsInstance(m["stable"], bool)
        self.assertEqual(m["scaler"], "zscore")
        self.assertTrue(m["feature_ids"])
        self.assertIn("conclusion", m)
        # 分配结果与样本数一致
        rows = self.db_rows("SELECT COUNT(*) AS n FROM cluster_assignment WHERE run_id = ?",
                            (res["run_id"],))
        self.assertEqual(rows[0]["n"], 10)
        # 同样的数据版本直接复用，不重复产生实验记录
        again = self.data("POST", "/api/admin/cluster/run", {"dataset": "B"}, admin=True)
        self.assertEqual(again["run_id"], res["run_id"])

    def test_dataset_a_requires_verifiable_electricity(self):
        self._make_dorms(10)
        # 其中 4 间没有可信电量
        for i in range(4):
            self.create_single(public=public_answers(P08={"na": "NA_DONT_KNOW"}))
        self.data("POST", "/api/admin/cluster/run", {"dataset": "A"}, admin=True)
        preview = self.data("GET", "/api/admin/cluster/preview", None, admin=True)
        a = preview["previews"]["A"]
        b = preview["previews"]["B"]
        self.assertEqual(b["n_samples"], 14, "行为数据集包含全部 14 间宿舍")
        self.assertEqual(a["n_samples"], 10, "电量子样本只保留可核实的 10 间")
        self.assertGreaterEqual(len(a["exclusions"]), 4)
        self.assertTrue(all("电量" in e["reason"] for e in a["exclusions"]))


class T12Export(ApiTest):
    """T12 数据导出：匿名原始答案、派生特征、匹配结果和实验日志。"""

    def test_all_exports(self):
        single = self.create_single()
        self.data("POST", "/api/me/submit", {}, single["token"])
        for kind in ("answers", "public_answers", "derived", "matches", "clusters", "bundle"):
            status, payload = self.call("GET", f"/api/admin/export/{kind}", None, admin=True)
            self.assertEqual(status, 200, kind)
            self.assertIn("__raw__", payload, kind)
            self.assertGreater(len(payload["__raw__"]), 10, kind)

        status, payload = self.call("GET", "/api/admin/export/answers", None, admin=True)
        header = payload["__raw__"].splitlines()[0]
        self.assertIn("dorm_id", header)
        self.assertIn("anon_code", header)
        self.assertIn("answer_status", header)
        self.assertNotIn("token", header)

        status, payload = self.call("GET", "/api/admin/export/bundle", None, admin=True)
        bundle = json.loads(payload["__raw__"])
        for key in ("dorms", "members", "member_answers", "public_answers",
                    "derived_features", "matches", "cluster_runs"):
            self.assertIn(key, bundle)
        blob = json.dumps(bundle, ensure_ascii=False)
        self.assertNotIn(single["token"], blob, "导出不得包含成员令牌")
        self.assertNotIn("join_code", blob)

    def test_export_requires_admin(self):
        status, _ = self.call("GET", "/api/admin/export/answers")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
