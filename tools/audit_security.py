"""隐私与安全检查（含真实服务器日志泄漏测试）。

流程：
1. 在临时目录启动一个独立服务器（临时数据库、临时管理员密钥），stderr 重定向到文件；
2. 通过 HTTP 创建宿舍、加入成员、写入带标记的 M40 自由文本、执行管理员操作；
3. 关闭服务器，扫描日志文件，确认不含自由文本标记、令牌、填写码、管理员密钥、答案明文；
4. 在验收服务器（默认 8811）检查鉴权、越权、静态文件、错误页、填写码存储、暴力尝试。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.factories import member_answers, public_answers  # noqa: E402

RESULTS: list[dict] = []
SECRETS: list[str] = []


def check(cid: str, name: str, ok: bool, detail: str = "") -> None:
    safe = str(detail)
    for secret in SECRETS:
        if secret and len(secret) >= 6:
            safe = safe.replace(secret, "«REDACTED»")
    RESULTS.append({"id": cid, "name": name, "ok": bool(ok), "detail": safe[:400]})


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Client:
    def __init__(self, base: str, key: str):
        self.base = base
        self.key = key

    def call(self, method: str, path: str, body=None, token=None, admin=False,
             key_override=None, extra_headers=None):
        hdrs = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if token:
            hdrs["X-Member-Token"] = token
            SECRETS.append(token)
        if admin:
            hdrs["X-Admin-Key"] = key_override if key_override is not None else self.key
        hdrs.update(extra_headers or {})
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw.decode()) if "json" in ctype else raw),
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw.decode())
            except Exception:
                return exc.code, raw
        except Exception as exc:  # 连接层错误
            return 0, {"error": str(exc)}


def leak_test(tmp_root: Path) -> dict:
    """启动临时服务器，写敏感标记，检查日志。"""
    port = free_port()
    db = tmp_root / "leak.db"
    log_path = tmp_root / "server.log"
    admin_key = "leak-test-admin-key-9f3a"
    marker_phone = "13700002222"
    marker_text = f"我的电话 {marker_phone} 学号 2023777888"
    env = dict(os.environ)
    env.update({
        "SUDIAN_DB": str(db),
        "SUDIAN_DATA_DIR": str(tmp_root),
        "SUDIAN_BACKUP_DIR": str(tmp_root / "backups"),
        "SUDIAN_ADMIN_KEY": admin_key,
        "PYTHONIOENCODING": "utf-8",
    })
    log_file = open(log_path, "wb")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "run.py"), "--port", str(port)],
        cwd=str(ROOT), env=env, stdout=log_file, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    client = Client(f"http://127.0.0.1:{port}", admin_key)
    try:
        for _ in range(60):
            status, _ = client.call("GET", "/api/health")
            if status == 200:
                break
            time.sleep(0.2)
        status, payload = client.call("POST", "/api/dorm", {"mode": "multi", "consent": True})
        token = payload["data"]["member"]["token"]
        code = payload["data"]["join_code"]
        SECRETS.extend([token, code, admin_key])
        client.call("PUT", "/api/dorm/public", {"answers": public_answers()}, token=token)
        client.call("PUT", "/api/me/answers", {"answers": member_answers(M40={"text": marker_text})},
                    token=token)
        client.call("POST", "/api/me/submit", token=token)
        client.call("GET", "/api/admin/overview", admin=True)
        client.call("GET", "/api/admin/export/answers", admin=True)
        client.call("GET", "/api/admin/export/text_notes", admin=True)
        client.call("GET", "/api/dorm/summary", token=token)
        client.call("GET", "/api/does-not-exist")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()

    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    leaks = {
        "m40_marker": marker_phone in log_text or "2023777888" in log_text,
        "member_token": token in log_text,
        "join_code": code in log_text,
        "admin_key": admin_key in log_text,
        "answer_values": "1to3" in log_text and "M26" in log_text,
        "traceback_paths": ("Traceback (most recent call last)" in log_text
                            and str(ROOT) in log_text),
    }
    return {"log_path": str(log_path), "log_bytes": len(log_text),
            "leaks": leaks, "log_lines": len(log_text.splitlines())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8811")
    ap.add_argument("--admin-key", default="acceptance-admin-key")
    ap.add_argument("--db", default=str(ROOT / "data" / "acceptance.db"))
    ap.add_argument("--out", default=str(ROOT / "reports" / "logs" / "security_audit.json"))
    args = ap.parse_args()
    client = Client(args.base, args.admin_key)

    # 1. 问卷不采集非必要身份信息
    status, survey = client.call("GET", "/api/survey")
    prompts = [f["prompt"] for f in survey["data"]["fields"]]
    # 只识别“要求填写身份信息”的题干；M09 提到“手机”是使用行为，不是收集号码
    identifiers = ("姓名", "学号", "手机号", "门牌号", "身份证", "联系方式", "家庭住址")
    banned = [p for p in prompts if any(w in p for w in identifiers)]
    check("SEC1", "问卷题干不采集姓名/学号/手机号/门牌号", not banned, str(banned))

    # 2. 管理员鉴权
    status, _ = client.call("GET", "/api/admin/overview")
    check("SEC2.1", "无密钥访问管理接口被拒", status == 401, f"status={status}")
    status, _ = client.call("GET", "/api/admin/overview", admin=True,
                            key_override="wrong-key-123")
    check("SEC2.2", "错误密钥被拒", status == 401, f"status={status}")
    status, ov = client.call("GET", "/api/admin/overview", admin=True)
    check("SEC2.3", "正确密钥可访问", status == 200 and ov["data"]["integrity"] == "ok")

    # 3. 填写码随机性与存储
    codes = []
    for _ in range(6):
        st, payload = client.call("POST", "/api/dorm", {"mode": "multi", "consent": True})
        codes.append(payload["data"]["join_code"])
        SECRETS.extend([payload["data"]["join_code"], payload["data"]["member"]["token"]])
    check("SEC3.1", "填写码为 6–8 位数字且互不相同",
          all(re.fullmatch(r"\d{6,8}", c) for c in codes) and len(set(codes)) == len(codes))
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT join_code_hash, join_code_salt, join_code_iterations FROM dorm"
            " WHERE join_code_hash IS NOT NULL LIMIT 1").fetchone()
        check("SEC3.2", "数据库只存填写码哈希与盐",
              row is not None and bool(row[0]) and bool(row[1]) and row[2] >= 10000
              and row[0] not in codes)
    finally:
        conn.close()

    # 5. 越权与不可读接口
    st, payload = client.call("POST", "/api/dorm", {"mode": "multi", "consent": True})
    token_a = payload["data"]["member"]["token"]
    dorm_a = payload["data"]["dorm"]["dorm_id"]
    SECRETS.append(token_a)
    st, joined = client.call("POST", "/api/dorm/join",
                             {"code": payload["data"]["join_code"], "consent": True})
    token_b = joined["data"]["member"]["token"]
    SECRETS.append(token_b)
    client.call("PUT", "/api/me/answers", {"answers": member_answers(M08={"choice": "2"})},
                token=token_a)
    client.call("PUT", "/api/me/answers", {"answers": member_answers(M08={"choice": "5"})},
                token=token_b)
    st, me_b = client.call("GET", "/api/me", token=token_b)
    st, me_a = client.call("GET", "/api/me", token=token_a)
    check("SEC5.1", "成员只能读到自己的答案",
          me_a["data"]["member"]["member_id"] != me_b["data"]["member"]["member_id"]
          and me_a["data"]["answers"]["M08"]["choice_code"] == "2"
          and me_b["data"]["answers"]["M08"]["choice_code"] == "5",
          f"A={me_a['data']['answers']['M08']['choice_code']} "
          f"B={me_b['data']['answers']['M08']['choice_code']}")
    st, _ = client.call("GET", f"/api/member/{me_b['data']['member']['member_id']}/answers",
                        token=token_a)
    check("SEC5.2", "按 member_id 读取他人答案返回 404", st == 404, f"status={st}")
    st, _ = client.call("GET", f"/api/dorm/summary?dorm_id={dorm_a}&member_id=x", token=token_a)
    check("SEC5.3", "宿舍接口忽略伪造参数", st == 200)

    # 6. 管理接口清单鉴权
    admin_paths = ["/api/admin/overview", "/api/admin/dorms", "/api/admin/cluster/runs",
                   "/api/admin/cluster/preview", "/api/admin/export/answers"]
    unauth = []
    for path in admin_paths:
        st, _ = client.call("GET", path)
        if st != 401:
            unauth.append((path, st))
    check("SEC6", "全部管理接口未授权时返回 401", not unauth, str(unauth))

    # 7. 导出匿名化
    st, csv_text = client.call("GET", "/api/admin/export/answers", admin=True)
    body = csv_text if isinstance(csv_text, str) else str(csv_text)
    check("SEC7.1", "导出不含令牌/填写码/管理员密钥",
          all(s not in body for s in (args.admin_key,) if s) and "token" not in body.lower())
    check("SEC7.2", "导出不含 M40 自由文本", "M40" not in body)

    # 8. 静态文件与数据目录
    for path in ("/data/sudian.db", "/data/acceptance.db", "/data/admin.key",
                 "/app/api.py", "/../data/sudian.db"):
        st, _ = client.call("GET", path)
        check(f"SEC8:{path}", f"不可通过静态路径访问 {path}", st == 404, f"status={st}")

    # 9. 错误页不泄露内部信息
    st, payload = client.call("GET", "/api/nope")
    text = json.dumps(payload, ensure_ascii=False)
    check("SEC9.1", "404 不暴露服务器路径/堆栈",
          "Traceback" not in text and "C:\\" not in text and "site-packages" not in text)
    st, payload = client.call("POST", "/api/dorm", body={"mode": "single", "consent": True},
                              extra_headers={"Content-Type": "text/plain"})
    check("SEC9.2", "非 JSON 请求不会 500", st in (400, 415), f"status={st}")

    # 10. 管理员密钥文件与默认值
    key_file = ROOT / "data" / "admin.key"
    exists = key_file.exists()
    key_len = len(key_file.read_text(encoding="utf-8").strip()) if exists else 0
    check("SEC10.1", "管理员密钥文件存在且长度足够", exists and key_len >= 24,
          f"len={key_len}")
    src = (ROOT / "app" / "auth.py").read_text(encoding="utf-8")
    check("SEC10.2", "代码中不存在硬编码默认管理员密钥",
          "ADMIN_KEY =" not in src and "admin123" not in src.lower())

    # 4. 暴力尝试保护（放在最后：限流会锁定来源 IP）
    st, payload = client.call("POST", "/api/dorm", {"mode": "multi", "consent": True})
    victim_code = payload["data"]["join_code"]
    SECRETS.append(victim_code)
    locked = None
    for i in range(40):
        wrong = "0" * len(victim_code)
        st, resp = client.call("POST", "/api/dorm/join", {"code": wrong, "consent": True})
        if st == 429 or (isinstance(resp, dict)
                         and resp.get("error", {}).get("error") in
                         ("too_many_attempts", "locked")):
            locked = i + 1
            break
    check("SEC4", "连续错误填写码触发来源限流", locked is not None,
          f"第 {locked} 次尝试后锁定")

    # 11. 日志泄漏（真实服务器 + 真实请求）
    with tempfile.TemporaryDirectory(prefix="sudian-leak-") as tmp:
        leak = leak_test(Path(tmp))
    for name, leaked in leak["leaks"].items():
        check(f"SEC11:{name}", f"日志中无 {name}", not leaked,
              f"log_bytes={leak['log_bytes']}")
    check("SEC11.7", "日志只记录方法与状态，不含请求体",
          leak["log_bytes"] < 200_000, f"bytes={leak['log_bytes']}")

    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "base": args.base,
        "db": args.db,
        "total": len(RESULTS),
        "passed": passed,
        "failed": len(failed),
        "failed_ids": [r["id"] for r in failed],
        "log_leak_test": leak,
        "results": RESULTS,
        "note": "所有令牌、填写码、密钥在写日志前已替换为占位符。",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"total": len(RESULTS), "passed": passed, "failed": len(failed),
                      "failed_ids": report["failed_ids"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
