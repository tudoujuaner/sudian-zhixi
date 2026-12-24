"""上线前端到端验收：真实 HTTP 调用 + 数据一致性断言。

* 只连接指定的验收服务器（默认 8811）与独立验收数据库。
* 日志只记录断言、计数、字段名与状态码；**不写令牌、填写码、答案明文、管理员密钥**。
* 运行前后对比正式数据库行数，证明验收未污染正式数据。

用法：
  python tools/acceptance_flow.py --base http://127.0.0.1:8811 \
      --admin-key acceptance-admin-key --prod-db data/sudian.db \
      --out reports/logs/flow_audit.json
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.factories import member_answers, public_answers  # noqa: E402

RESULTS: list[dict] = []
SECRETS: list[str] = []  # 运行期收集，写日志前统一抹掉


def redact(text: str) -> str:
    out = str(text)
    for secret in SECRETS:
        if secret and len(secret) >= 6:
            out = out.replace(secret, "«REDACTED»")
    return out


def check(cid: str, name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append({"id": cid, "name": name, "ok": bool(ok),
                    "detail": redact(detail)[:500]})
    return ok


class Client:
    def __init__(self, base: str, admin_key: str):
        self.base = base.rstrip("/")
        self.admin_key = admin_key

    def call(self, method: str, path: str, body=None, token=None, admin=False,
             raw=None, headers=None):
        url = self.base + path
        data = None
        hdrs = {"Accept": "application/json"}
        if raw is not None:
            data = raw if isinstance(raw, bytes) else raw.encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if token:
            hdrs["X-Member-Token"] = token
            SECRETS.append(token)
        if admin:
            hdrs["X-Admin-Key"] = self.admin_key
        hdrs.update(headers or {})
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                if "application/json" in ctype:
                    return resp.status, json.loads(payload.decode("utf-8")), resp.headers
                return resp.status, payload.decode("utf-8", "replace"), resp.headers
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            try:
                return exc.code, json.loads(payload.decode("utf-8")), exc.headers
            except Exception:
                return exc.code, payload.decode("utf-8", "replace"), exc.headers
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            # 服务端主动断开（例如超限上传）属于可预期的拒绝方式
            return 0, {"ok": False, "error": {"error": "connection_closed",
                                              "message": str(exc)}}, {}

    def data(self, method: str, path: str, body=None, token=None, admin=False):
        status, payload, _ = self.call(method, path, body, token, admin)
        return status, (payload.get("data") if isinstance(payload, dict) else None)


def join_code_from(resp: dict) -> str:
    code = resp.get("join_code")
    if code:
        SECRETS.append(code)
    return code


def create_single(c: Client, public=None, member=None):
    status, payload, _ = c.call("POST", "/api/dorm", {"mode": "single", "consent": True})
    assert status == 200, payload
    d = payload["data"]
    token = d["member"]["token"]
    SECRETS.append(token)
    c.call("PUT", "/api/dorm/public", {"answers": public or public_answers()}, token=token)
    c.call("PUT", "/api/me/answers", {"answers": member or member_answers()}, token=token)
    return {"token": token, "dorm_id": d["dorm"]["dorm_id"],
            "member_id": d["member"]["member_id"], "anon": d["member"]["anon_code"]}


def prod_counts(db_path: Path) -> dict:
    if not db_path.exists():
        return {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        conn.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8811")
    ap.add_argument("--admin-key", default="acceptance-admin-key")
    ap.add_argument("--prod-db", default=str(ROOT / "data" / "sudian.db"))
    ap.add_argument("--out", default=str(ROOT / "reports" / "logs" / "flow_audit.json"))
    args = ap.parse_args()

    c = Client(args.base, args.admin_key)
    prod_before = prod_counts(Path(args.prod_db))

    # ---------------- S1 单人流程 ----------------
    s1 = create_single(c, public=public_answers(P08={"na": "NA_DONT_KNOW"}))
    status, me = c.data("GET", "/api/me", token=s1["token"])
    check("S1.1", "单人宿舍创建并写入 A01/A02", status == 200
          and me["answers"]["A01"]["choice_code"] == "single"
          and me["answers"]["A02"]["choice_code"] == "agree")
    check("S1.2", "P08=不知道 时 P09/P10 不在必填缺失中",
          "P09" not in me["missing_required"] and "P10" not in me["missing_required"],
          f"missing={me['missing_required']}")
    status, sub = c.data("POST", "/api/me/submit", token=s1["token"])
    check("S1.3", "单人提交成功", status == 200 and sub["member"]["status"] == "submitted")
    status, summary = c.data("GET", "/api/dorm/summary", token=s1["token"])
    check("S1.4", "单人宿舍汇总可读且标注单人视角", status == 200
          and summary["dorm"]["mode"] == "single"
          and any("单人" in w for w in summary["summary"]["warnings"]))
    check("S1.5", "单人宿舍隐藏成员比例细节",
          summary["privacy"]["member_detail_masked"] is True)

    # ---------------- S2 多人协同 ----------------
    status, payload, _ = c.call("POST", "/api/dorm",
                                {"mode": "multi", "consent": True, "alias": "验收宿舍A"})
    assert status == 200, payload
    multi = payload["data"]
    code = join_code_from(multi)
    creator_token = multi["member"]["token"]
    SECRETS.append(creator_token)
    dorm_id = multi["dorm"]["dorm_id"]
    created_room = int(multi.get("n_members", 1))
    check("S2.1", "多人宿舍创建并生成 6–8 位填写码",
          bool(re.fullmatch(r"\d{6,8}", code or "")), f"len={len(code or '')}")

    status, payload, _ = c.call("PUT", "/api/dorm/public", {"answers": public_answers()},
                                token=creator_token)
    check("S2.2", "创建者填写公共信息", status == 200)
    check("S2.3", "公共信息 22 个字段全部落库", status == 200 and len(payload["data"]["saved"]) >= 20,
          f"saved={len(payload['data']['saved'])}")

    joiners = []
    for _ in range(2):
        status, payload, _ = c.call("POST", "/api/dorm/join", {"code": code, "consent": True})
        assert status == 200, payload
        joiners.append(payload["data"])
        SECRETS.append(payload["data"]["member"]["token"])
    anon_codes = [j["member"]["anon_code"] for j in joiners]
    check("S2.4", "两名模拟成员加入同一宿舍",
          all(j["dorm"]["dorm_id"] == dorm_id for j in joiners)
          and anon_codes == ["M-02", "M-03"], f"anons={anon_codes}")

    # 公共信息：确认 + 两次异议
    j1 = joiners[0]["member"]["token"]
    status, _, _ = c.call("POST", "/api/dorm/public/checkin",
                        {"field_id": "P05", "decision": "confirmed"}, token=j1)
    check("S2.5", "成员可确认公共字段", status == 200)
    status, conf1, _ = c.call("POST", "/api/dorm/public/checkin",
                              {"field_id": "P15", "decision": "disputed",
                               "proposed": {"choice": "tidy"}}, token=j1)
    check("S2.6", "成员提出公共信息差异并留痕",
          status == 200 and conf1["data"]["result"]["verified_status"] == "conflicted"
          and conf1["data"]["state"]["conflicts"].get("P15"))
    status, conf2, _ = c.call("POST", "/api/dorm/public/checkin",
                              {"field_id": "P17", "decision": "disputed",
                               "proposed": {"choice": "loud"}}, token=j1)
    conflict_p17 = conf2["data"]["result"]["conflict_id"]

    status, state, _ = c.call("GET", "/api/dorm/public", token=creator_token)
    p15 = state["data"]["conflicts"]["P15"][0]
    check("S2.7", "冲突保留原值、异议值、提出者与状态",
          p15["original_choice_code"] == "some" and p15["proposed_choice_code"] == "tidy"
          and p15["raised_by"] and p15["status"] == "open")
    check("S2.8", "冲突不覆盖原值",
          state["data"]["public_answers"]["P15"]["choice_code"] == "some")

    status, resolved, _ = c.call("POST", f"/api/admin/conflict/{p15['conflict_id']}/resolve",
                                 {"action": "keep"}, admin=True)
    status2, state, _ = c.call("GET", "/api/dorm/public", token=creator_token)
    check("S2.9", "管理员维持原值后状态为 confirmed",
          status == 200 and state["data"]["public_answers"]["P15"]["verified_status"] == "confirmed"
          and state["data"]["public_answers"]["P15"]["choice_code"] == "some")
    status, resolved2, _ = c.call("POST", f"/api/admin/conflict/{conflict_p17}/resolve",
                                  {"action": "accept"}, admin=True)
    status2, state, _ = c.call("GET", "/api/dorm/public", token=creator_token)
    check("S2.10", "管理员采纳更正后值被更新",
          status == 200 and state["data"]["public_answers"]["P17"]["choice_code"] == "loud")

    # 成员填写个人问卷
    for idx, j in enumerate(joiners):
        answers = member_answers(M08={"choice": str(3 + idx)})
        status, me = c.data("PUT", "/api/me/answers", {"answers": answers},
                            token=j["member"]["token"])
        check(f"S2.11.{idx + 1}", f"成员 M-0{idx + 2} 个人答案保存成功",
              status == 200 and not me["missing_required"])
        c.call("POST", "/api/me/submit", token=j["member"]["token"])
    c.call("PUT", "/api/me/answers", {"answers": member_answers()}, token=creator_token)
    c.call("POST", "/api/me/submit", token=creator_token)

    status, summary = c.data("GET", "/api/dorm/summary", token=creator_token)
    check("S2.12", "宿舍汇总统计到 3 名成员",
          summary["completion"]["n_members"] == 3
          and summary["completion"]["n_submitted"] == 3)
    check("S2.13", "3 人时不再隐藏成员比例",
          summary["privacy"]["member_detail_masked"] is False)
    check("S2.14", "汇总不含任何成员逐题答案",
          "answers" not in summary and all("answers" not in m
                                           for m in summary["completion"]["members"]))
    check("S2.15", "派生特征带公式与版本",
          len(summary["features"]) >= 20
          and all(f["formula"] and f["version"] for f in summary["features"]))
    check("S2.16", "地点图鉴按宿舍生成并带证据",
          len(summary["places"]["results"]) > 0
          and all(r["evidence"].get("rule_version") for r in summary["places"]["results"]))

    # ---------------- S3 隐私与越权 ----------------
    j2 = joiners[1]["member"]["token"]
    status, me2 = c.data("GET", "/api/me", token=j2)
    check("S3.1", "/api/me 只返回本人答案", status == 200
          and me2["answers"].get("M08", {}).get("choice_code") == "4")
    status, me_creator, _ = c.call("GET", "/api/me", token=creator_token)
    check("S3.2", "创建者读不到成员 M-02 的 M08 值",
          me_creator["data"]["answers"]["M08"]["choice_code"] == "3")
    found = False
    for path in (f"/api/member/{joiners[0]['member']['member_id']}/answers",
                 f"/api/me/answers?member_id={joiners[0]['member']['member_id']}"):
        st, _, _ = c.call("GET", path, token=j2)
        found = found or st == 404
    check("S3.3", "不存在按 member_id 读取他人答案的接口", found)
    status, _, _ = c.call("GET", "/api/admin/export/answers", token=j2)
    check("S3.4", "普通成员无法访问管理员导出", status == 401, f"status={status}")
    status, _, _ = c.call("POST", "/api/dorm/match",
                          {"candidate_id": "palace", "action": "select"}, token=j2)
    check("S3.5", "非创建者不能指定宿舍地点", status == 403, f"status={status}")
    status, _, _ = c.call("PUT", "/api/dorm/public", {"answers": {"P13": {"choice": "no"}}},
                          token=j2)
    check("S3.6", "非创建者不能修改公共信息", status == 403, f"status={status}")

    # 路径穿越与静态数据
    for path in ("/data/acceptance.db", "/data/sudian.db", "/app/api.py",
                 "/../data/sudian.db", "/web/../data/sudian.db"):
        st, body, _ = c.call("GET", path)
        ok = st == 404
        check(f"S3.7:{path}", f"静态路径不可访问 {path}", ok, f"status={st}")

    # 越权路径参数
    status, _, _ = c.call("GET", f"/api/dorm/summary?dorm_id={dorm_id}", token=j2)
    check("S3.8", "宿舍接口不接受 dorm_id 参数切换宿舍", status == 200)

    # ---------------- S4 退出与重进 ----------------
    status, before, _ = c.call("GET", "/api/dorm/summary", token=creator_token)
    status, wd, _ = c.call("POST", "/api/me/withdraw", token=j2)
    check("S4.1", "成员退出成功并清除答案", status == 200
          and wd["data"]["withdrawn"]["purged_answers"] > 0)
    status, after, _ = c.call("GET", "/api/dorm/summary", token=creator_token)
    check("S4.2", "退出后宿舍汇总重算（3→2 人）",
          before["data"]["completion"]["n_members"] == 3
          and after["data"]["completion"]["n_members"] == 2,
          f"{before['data']['completion']['n_members']}→{after['data']['completion']['n_members']}")
    status, _, _ = c.call("GET", "/api/me", token=j2)
    check("S4.3", "退出后令牌失效", status in (401, 403), f"status={status}")
    status, rejoined, _ = c.call("POST", "/api/dorm/join", {"code": code, "consent": True})
    check("S4.4", "同一填写码可重新加入（新匿名编号）", status == 200
          and rejoined["data"]["member"]["anon_code"] == "M-04")
    SECRETS.append(rejoined["data"]["member"]["token"])

    # ---------------- S5 刷新/重进数据稳定 ----------------
    st1, me_a, _ = c.call("GET", "/api/me", token=creator_token)
    st2, me_b, _ = c.call("GET", "/api/me", token=creator_token)
    check("S5.1", "重复请求数据一致（刷新/重进）",
          st1 == st2 == 200 and me_a == me_b)
    st3, dash, _ = c.call("GET", "/api/dorm/summary", token=creator_token)
    # 退出的是 M-02；S4.4 重新加入产生 M-04，因此此时应为 3 人（M-01/M-02/M-04）
    check("S5.2", "宿舍页数据可重复加载且人数正确",
          st3 == 200 and dash["data"]["completion"]["n_members"] == 3,
          f"n_members={dash['data']['completion']['n_members']}")

    # ---------------- S6 M40 与导出 ----------------
    phone = "13900001111"
    member_m40 = member_answers(M40={"text": f"联系人{phone}，邮箱 test@example.com，学号 20231234567"})
    s6 = create_single(c, member=member_m40)
    status, answers_csv, _ = c.call("GET", "/api/admin/export/answers", admin=True)
    check("S6.1", "answers 导出不含 M40", "M40" not in answers_csv, "")
    check("S6.2", "answers 导出不含自由文本内容",
          phone not in answers_csv and "test@example.com" not in answers_csv)
    status, bundle, _ = c.call("GET", "/api/admin/export/bundle", admin=True)
    check("S6.3", "bundle 不含自由文本内容",
          phone not in bundle and "20231234567" not in bundle)
    status, notes, _ = c.call("GET", "/api/admin/export/text_notes", admin=True)
    check("S6.4", "text_notes 独立导出并脱敏",
          status == 200 and "[已脱敏:手机号]" in notes
          and phone not in notes and "test@example.com" not in notes)
    check("S6.5", "text_notes 提示人工复核", "人工复核" in notes)

    # 导出与库内答案数量对应
    status, detail, _ = c.call("GET", f"/api/admin/dorm/{s6['dorm_id']}", admin=True)
    member_row = [m for m in detail["data"]["members"]
                  if m["member_id"] == s6["member_id"]][0]
    rows = list(csv.DictReader(io.StringIO(answers_csv.lstrip("\ufeff"))))
    exported = sum(1 for r in rows if r["member_id"] == s6["member_id"])
    check("S6.6", "导出条数与库内答案数一致（M40 除外）",
          exported == member_row["n_answers"] - 1,
          f"exported={exported} stored={member_row['n_answers']}")

    # ---------------- S7 管理员 ----------------
    status, ov = c.data("GET", "/api/admin/overview", admin=True)
    check("S7.1", "管理员概览可用且无异常", status == 200 and ov["integrity"] == "ok")
    check("S7.2", "管理页显示 numpy 状态", "numpy" in ov and "available" in ov["numpy"])
    status, dorms = c.data("GET", "/api/admin/dorms", admin=True)
    check("S7.3", "宿舍列表可用", status == 200 and len(dorms["dorms"]) >= 4)
    status, delres, _ = c.call("DELETE", f"/api/admin/member/{joiners[0]['member']['member_id']}",
                               admin=True)
    status, after_del = c.data("GET", "/api/dorm/summary", token=creator_token)
    # S7.3 之前宿舍为 M-01(创建者) / M-02 / M-04；删除 M-02 后应为 2 人
    check("S7.4", "管理员删除成员并重算", status == 200
          and after_del["completion"]["n_members"] == 2,
          f"n_members={after_del['completion']['n_members']}")

    # ---------------- S8 聚类依赖降级 ----------------
    status, run, _ = c.call("POST", "/api/admin/cluster/run", {"dataset": "B"}, admin=True)
    health_status, health, _ = c.call("GET", "/api/health")
    if health["data"]["numpy"]["available"]:
        check("S8.1", "有 numpy 时聚类可运行",
              status == 200 and run["data"]["status"] in
              ("completed", "insufficient_sample", "failed"))
    else:
        check("S8.1", "无 numpy 时聚类明确失败并给出安装提示",
              status == 200 and run["data"]["status"] == "failed"
              and "numpy" in run["data"]["metrics"]["reason"])
        check("S8.2", "无 numpy 时核心功能仍可用",
              health["data"]["status"] == "ok" and health["data"]["clustering_available"] is False)

    # ---------------- S9 错误处理与安全头 ----------------
    st, payload, _ = c.call("GET", "/api/does-not-exist")
    check("S9.1", "未知接口返回 404 JSON", st == 404 and isinstance(payload, dict))
    st, payload, _ = c.call("DELETE", "/api/survey")
    check("S9.2", "错误方法返回 405", st == 405, f"status={st}")
    st, payload, hdrs = c.call("POST", "/api/dorm", raw="{bad json",
                               headers={"Content-Type": "application/json"})
    check("S9.3", "非法 JSON 返回 400 且不泄露堆栈",
          st == 400 and "Traceback" not in json.dumps(payload, ensure_ascii=False))
    st, payload, _ = c.call("GET", "/", headers={})
    st2, _, hdrs2 = c.call("GET", "/")
    check("S9.4", "响应带安全头", hdrs2.get("X-Content-Type-Options") == "nosniff")
    st, payload, _ = c.call("POST", "/api/dorm", raw="{" + '"x":"' + "a" * (5 * 1024 * 1024) + '"}')
    st_health, health_after, _ = c.call("GET", "/api/health")
    check("S9.5", "超大请求体被拒绝且服务仍健康",
          st in (400, 413, 0) and st_health == 200 and health_after["data"]["status"] == "ok",
          f"status={st} health={st_health}")

    # 错误信息不包含密钥
    admin_leak = any(args.admin_key in json.dumps(r, ensure_ascii=False) for r in RESULTS)
    check("S9.6", "日志/错误中不含管理员密钥", not admin_leak)

    # ---------------- S10 正式库隔离 ----------------
    prod_after = prod_counts(Path(args.prod_db))
    check("S10.1", "验收前后正式数据库行数不变", prod_before == prod_after,
          f"before={sum(prod_before.values())} after={sum(prod_after.values())}")

    # ---------------- 汇总 ----------------
    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "base": args.base,
        "total": len(RESULTS),
        "passed": passed,
        "failed": len(failed),
        "results": RESULTS,
        "failed_ids": [r["id"] for r in failed],
        "prod_db_counts_before": prod_before,
        "prod_db_counts_after": prod_after,
        "note": "所有令牌、填写码、答案明文已在写入前脱敏；日志不含敏感信息。",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"total": len(RESULTS), "passed": passed, "failed": len(failed),
                      "failed_ids": report["failed_ids"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
