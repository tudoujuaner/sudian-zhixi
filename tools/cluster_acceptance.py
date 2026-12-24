"""聚类链路验收（需要 numpy）。

全部使用**合成测试数据**，通过真实 HTTP 接口写入独立数据库，
验证：样本单位=宿舍、A/B 分离、缺失整行剔除、指标与稳定性记录、重复运行复用。

运行前请用带 numpy 的解释器启动验收服务器：
  $env:SUDIAN_DB="data/cluster_acceptance.db"; python run.py --port 8812
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.factories import M21_ROWS, member_answers, public_answers  # noqa: E402


class Client:
    def __init__(self, base: str, admin_key: str):
        self.base = base.rstrip("/")
        self.admin_key = admin_key

    def call(self, method: str, path: str, body=None, token=None, admin=False):
        hdrs = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if token:
            hdrs["X-Member-Token"] = token
        if admin:
            hdrs["X-Admin-Key"] = self.admin_key
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8812")
    ap.add_argument("--admin-key", default="cluster-admin-key")
    ap.add_argument("--out", default=str(ROOT / "reports" / "logs" / "cluster_audit.json"))
    args = ap.parse_args()
    c = Client(args.base, args.admin_key)
    results: list[dict] = []

    def check(cid: str, name: str, ok: bool, detail: str = "") -> None:
        results.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:400]})

    status, health = c.call("GET", "/api/health")
    numpy_ok = bool(health.get("data", {}).get("numpy", {}).get("available"))
    check("C0", "验收服务器已安装 numpy", numpy_ok,
          health.get("data", {}).get("numpy", {}).get("version"))
    if not numpy_ok:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"synthetic": True, "total": 1, "passed": 0,
                                   "failed": 1, "results": results}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        print("numpy 不可用，终止聚类验收")
        return 1

    bands = ["lt2", "2to4", "4to6", "6to8", "gt8"]
    dorm_ids = []
    multi_dorm = None
    # 9 间单人 + 1 间 3 人（合成）
    for i in range(10):
        mode = "multi" if i == 9 else "single"
        status, resp = c.call("POST", "/api/dorm",
                              {"mode": mode, "consent": True, "alias": f"合成-聚类验收-{i + 1:02d}"})
        assert status == 200, resp
        d = resp["data"]
        token = d["member"]["token"]
        pub = public_answers(
            P19={"choice": bands[i % len(bands)]},
            P02={"value": 2 + (i % 4)},
            P08={"value": 60 + i * 12.5}, P10={"value": 30}, P09={"choice": "meter"},
        )
        c.call("PUT", "/api/dorm/public", {"answers": pub}, token=token)
        m = member_answers(
            M08={"choice": str(1 + i % 5)},
            M12={"choice": str(1 + (i * 2) % 5)},
            M13={"choice": str(1 + i % 5)},
            M17={"choice": str(1 + (i * 3) % 5)},
            M06={"choice": str(1 + i % 5)},
            M21={"rows": {r: {"code": ["0", "1", "2", "34", "56", "7"][(i + j) % 6]}
                          for j, r in enumerate(M21_ROWS)}},
        )
        c.call("PUT", "/api/me/answers", {"answers": m}, token=token)
        c.call("POST", "/api/me/submit", token=token)
        dorm_ids.append(d["dorm"]["dorm_id"])
        if mode == "multi":
            multi_dorm = d["dorm"]["dorm_id"]
            code = d["join_code"]
            for _ in range(2):
                st, joined = c.call("POST", "/api/dorm/join",
                                    {"code": code, "consent": True})
                assert st == 200, joined
                jt = joined["data"]["member"]["token"]
                c.call("PUT", "/api/me/answers", {"answers": member_answers()}, token=jt)
                c.call("POST", "/api/me/submit", token=jt)

    status, preview = c.call("GET", "/api/admin/cluster/preview", admin=True)
    pv = preview["data"]["previews"]
    check("C1", "Dataset B 样本数 = 宿舍数（10），不是成员数",
          pv["B"]["n_samples"] == 10, f"n={pv['B']['n_samples']}")
    check("C2", "A/B 特征集只差电量特征",
          {f["feature_id"] for f in pv["A"]["features"]}
          - {f["feature_id"] for f in pv["B"]["features"]}
          == {"dorm.elec_kwh_per_person_day"})
    check("C3", "P22 缴费次数不在聚类特征中",
          all("p22" not in f["feature_id"] for f in pv["A"]["features"] + pv["B"]["features"]))
    multi_row = [r for r in pv["B"]["rows"] if r["dorm_id"] == multi_dorm]
    check("C4", "3 人宿舍在矩阵中仍是一行且记录人数",
          len(multi_row) == 1 and multi_row[0]["n_members"] == 3,
          f"rows={len(multi_row)} n_members={multi_row[0]['n_members'] if multi_row else None}")

    status, run_b = c.call("POST", "/api/admin/cluster/run", {"dataset": "B"}, admin=True)
    rb = run_b["data"]
    metrics = rb.get("metrics", {})
    check("C5", "Dataset B 运行完成", rb.get("status") == "completed",
          rb.get("status"))
    check("C6", "记录 K 值与选择依据",
          isinstance(metrics.get("selected_k"), int) and len(metrics.get("sweep", [])) >= 2,
          f"k={metrics.get('selected_k')} sweep={len(metrics.get('sweep', []))}")
    check("C7", "记录随机种子与重复运行",
          len(metrics.get("seeds", [])) >= 5 and len(metrics.get("seed_sensitivity", [])) >= 5)
    check("C8", "记录轮廓系数", metrics.get("silhouette") is not None)
    check("C9", "记录 Bootstrap ARI 与簇规模",
          metrics.get("bootstrap_ari_mean") is not None
          and bool(metrics.get("cluster_sizes")))
    check("C10", "记录特征敏感性与稳定性结论",
          len(metrics.get("feature_sensitivity", [])) >= 2 and "stable" in metrics)
    check("C11", "scaler 记录为 zscore", metrics.get("scaler") == "zscore")
    rows_assign = [a for a in [metrics.get("cluster_sizes")] if a]
    check("C12", "簇分配覆盖全部 10 间宿舍",
          sum((metrics.get("cluster_sizes") or {}).values()) == 10,
          metrics.get("cluster_sizes"))

    status, again = c.call("POST", "/api/admin/cluster/run", {"dataset": "B"}, admin=True)
    check("C13", "同数据集重复运行复用已有记录",
          again["data"]["run_id"] == rb["run_id"])

    status, run_a = c.call("POST", "/api/admin/cluster/run", {"dataset": "A"}, admin=True)
    check("C14", "Dataset A 只纳入可核实电量样本",
          run_a["data"]["status"] == "completed"
          and run_a["data"]["metrics"]["n_dorms"] == 10,
          f"n={run_a['data']['metrics'].get('n_dorms')}")

    # 缺电量的宿舍必须被 A 排除且不进插补
    st, resp = c.call("POST", "/api/dorm", {"mode": "single", "consent": True,
                                            "alias": "合成-无电量-01"})
    token = resp["data"]["member"]["token"]
    c.call("PUT", "/api/dorm/public", {"answers": public_answers(P08={"na": "NA_DONT_KNOW"})},
           token=token)
    c.call("PUT", "/api/me/answers", {"answers": member_answers()}, token=token)
    c.call("POST", "/api/me/submit", token=token)
    status, preview2 = c.call("GET", "/api/admin/cluster/preview", admin=True)
    pv2 = preview2["data"]["previews"]
    missing_dorm = resp["data"]["dorm"]["dorm_id"]
    a_ids = {r["dorm_id"] for r in pv2["A"]["rows"]}
    b_ids = {r["dorm_id"] for r in pv2["B"]["rows"]}
    check("C15", "无 P08 的宿舍被 A 排除、保留在 B",
          missing_dorm not in a_ids and missing_dorm in b_ids)
    excl = [e for e in pv2["A"]["exclusions"] if e["dorm_id"] == missing_dorm]
    check("C16", "剔除原因明确为电量缺失，未插补",
          bool(excl) and "电量" in excl[0]["reason"], excl[0]["reason"] if excl else "")

    passed = sum(1 for r in results if r["ok"])
    failed = [r for r in results if not r["ok"]]
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "base": args.base,
        "synthetic": True,
        "warning": "本文件全部基于合成测试数据，只用于验证程序行为，不得作为研究结论引用。",
        "n_dorms_created": len(dorm_ids) + 1,
        "total": len(results),
        "passed": passed,
        "failed": len(failed),
        "failed_ids": [r["id"] for r in failed],
        "metrics_summary": {
            "B": {k: metrics.get(k) for k in
                  ("n_dorms", "selected_k", "silhouette", "seed_ari_mean",
                   "bootstrap_ari_mean", "stable", "cluster_sizes")},
            "A": {k: run_a["data"]["metrics"].get(k) for k in
                  ("n_dorms", "selected_k", "silhouette", "stable")},
        },
        "results": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"total": len(results), "passed": passed, "failed": len(failed),
                      "failed_ids": report["failed_ids"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
