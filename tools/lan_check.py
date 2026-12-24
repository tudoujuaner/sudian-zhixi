"""今晚局域网部署的补充验收：多成员、IP 隔离、限流误伤、演示库与正式库分离。

只读取正式库哈希，不写入正式库。
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.factories import member_answers, public_answers  # noqa: E402

LOCAL = "http://127.0.0.1:8800"
LAN = "http://172.20.10.2:8800"
ADMIN_KEY = "demo-admin-key"
RESULTS: list[dict] = []


def check(cid: str, name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:200]})


def call(base: str, method: str, path: str, body=None, token=None, admin=False):
    hdrs = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if token:
        hdrs["X-Member-Token"] = token
    if admin:
        hdrs["X-Admin-Key"] = ADMIN_KEY
    req = urllib.request.Request(base + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw.decode("utf-8"))
        except Exception:
            return exc.code, {"raw": raw.decode("utf-8", "replace")}


def main() -> int:
    import sqlite3

    prod = ROOT / "data" / "sudian.db"
    demo = ROOT / "data" / "demo.db"
    prod_before = hashlib.sha256(prod.read_bytes()).hexdigest()
    demo_hash_before = hashlib.sha256(demo.read_bytes()).hexdigest()

    def dorm_count(path: Path) -> int:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return conn.execute("SELECT COUNT(*) FROM dorm").fetchone()[0]
        finally:
            conn.close()

    demo_dorms_before = dorm_count(demo)

    s, h = call(LOCAL, "GET", "/api/health")
    check("L1", "本机回环可访问", s == 200 and h["data"]["status"] == "ok")
    s, h = call(LAN, "GET", "/api/health")
    check("L2", "局域网地址可访问（0.0.0.0 监听）", s == 200 and h["data"]["status"] == "ok",
          "本机通过局域网 IP 访问")
    s, meta = call(LAN, "GET", "/api/meta")
    check("L3", "通过局域网地址可读取元数据", s == 200 and len(meta["data"]["places"]) == 24)

    # 两个成员通过局域网地址走完整流程
    s, created = call(LAN, "POST", "/api/dorm",
                      {"mode": "multi", "consent": True, "alias": "今晚体验测试"})
    check("L4", "通过局域网地址创建多人宿舍", s == 200, f"status={s}")
    dorm = created["data"]["dorm"]["dorm_id"]
    code = created["data"]["join_code"]
    t1 = created["data"]["member"]["token"]

    s, joined = call(LAN, "POST", "/api/dorm/join", {"code": code, "consent": True})
    check("L5", "第二个成员用填写码加入同一宿舍", s == 200
          and joined["data"]["dorm"]["dorm_id"] == dorm, f"status={s}")
    t2 = joined["data"]["member"]["token"]

    s, _ = call(LAN, "PUT", "/api/dorm/public", {"answers": public_answers()}, token=t1)
    check("L6", "创建者填写宿舍公共信息", s == 200, f"status={s}")
    s, _ = call(LAN, "PUT", "/api/me/answers",
                {"answers": member_answers(M08={"choice": "2"})}, token=t1)
    s2, _ = call(LAN, "PUT", "/api/me/answers",
                 {"answers": member_answers(M08={"choice": "5"})}, token=t2)
    check("L7", "两名成员分别保存个人答案", s == 200 and s2 == 200, f"{s}/{s2}")
    s1, me1 = call(LAN, "GET", "/api/me", token=t1)
    s2, me2 = call(LAN, "GET", "/api/me", token=t2)
    check("L8", "个人答案相互隔离",
          me1["data"]["answers"]["M08"]["choice_code"] == "2"
          and me2["data"]["answers"]["M08"]["choice_code"] == "5"
          and me1["data"]["member"]["member_id"] != me2["data"]["member"]["member_id"])

    s, c1 = call(LAN, "POST", "/api/dorm/public/checkin",
                 {"field_id": "P15", "decision": "confirmed"}, token=t2)
    check("L9", "公共信息确认流程",
          s == 200 and c1["data"]["result"]["decision"] == "confirmed",
          f"status={s}")

    s1, _ = call(LAN, "POST", "/api/me/submit", token=t1)
    s2, _ = call(LAN, "POST", "/api/me/submit", token=t2)
    check("L10", "两名成员分别提交", s1 == 200 and s2 == 200, f"{s1}/{s2}")
    s, dash = call(LAN, "GET", "/api/dorm/summary", token=t1)
    check("L11", "提交后宿舍汇总显示 2 人", s == 200 and dash["data"]["completion"]["n_members"] == 2,
          f"n_members={dash['data']['completion']['n_members']}")

    # 反向：成员 1 不能读取成员 2 的答案（成员 2 的 member_id）
    s, other = call(LAN, "GET",
                    f"/api/member/{me2['data']['member']['member_id']}/answers", token=t1)
    check("L12", "成员不能读取他人的逐题答案（404）", s == 404, f"status={s}")

    # 限流是否误伤：同一台机器用两个不同来源地址
    s, created2 = call(LOCAL, "POST", "/api/dorm",
                       {"mode": "multi", "consent": True, "alias": "今晚限流测试"})
    code2 = created2["data"]["join_code"]
    locked_at = None
    for i in range(25):
        st, resp = call(LAN, "POST", "/api/dorm/join",
                        {"code": "000000", "consent": True})
        if st == 429:
            locked_at = i + 1
            break
    check("L13", "同一来源连续猜错触发限流", locked_at is not None, f"第 {locked_at} 次后 429")
    # 从另一个来源（127.0.0.1）用正确填写码仍可加入
    s, ok_join = call(LOCAL, "POST", "/api/dorm/join", {"code": code2, "consent": True})
    check("L14", "限流只影响触发来源，不影响其他成员",
          s == 200 and ok_join["data"]["member"]["token"], f"status={s}")

    prod_after = hashlib.sha256(prod.read_bytes()).hexdigest()
    demo_hash_after = hashlib.sha256(demo.read_bytes()).hexdigest()
    demo_dorms_after = dorm_count(demo)
    check("L15", "正式库未被本次测试修改", prod_before == prod_after)
    check("L16", "测试写入的是演示库",
          demo_dorms_after > demo_dorms_before,
          f"demo宿舍 {demo_dorms_before}→{demo_dorms_after}；"
          f"main文件变化={demo_hash_before != demo_hash_after}（WAL 模式可能只写 -wal）")

    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "lan_base": LAN, "local_base": LOCAL, "db": "data/demo.db",
        "total": len(RESULTS), "passed": passed, "failed": len(failed),
        "failed_ids": [r["id"] for r in failed],
        "prod_sha256_before": prod_before, "prod_sha256_after": prod_after,
        "results": RESULTS,
    }
    out = ROOT / "reports" / "logs" / "lan_audit.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"total": len(RESULTS), "passed": passed, "failed": len(failed),
                      "failed_ids": report["failed_ids"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
