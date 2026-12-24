"""HTTP 服务器：标准库实现，零第三方依赖。

* /api/* -> app.api.dispatch
* 其余路径 -> web/ 静态文件（单页应用）
* 不记录请求体；日志只记录方法、路径、状态码，不含令牌与答案。
"""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import api, config, db

MAX_BODY = 4 * 1024 * 1024
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


class Handler(BaseHTTPRequestHandler):
    server_version = "SudianZhixi/2.1"
    protocol_version = "HTTP/1.1"

    # -- 工具 --
    def _send(self, status: int, body: bytes, content_type: str,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if self.close_connection and "Connection" not in (extra or {}):
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, status: int, obj, extra: dict | None = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra)

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            # 请求体未读取：必须关闭连接，否则同一 keep-alive 连接上的后续请求会错位
            self.close_connection = True
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("请求体必须是 UTF-8 JSON")
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _headers(self) -> dict:
        # 客户端自带的 X-Client-Addr 一律丢弃，只信任 TCP 对端地址（用于限流）
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() != "x-client-addr"}
        headers["X-Client-Addr"] = self.client_address[0]
        return headers

    # -- 路由 --
    def _handle(self, method: str) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        if path.startswith("/api/"):
            has_body = int(self.headers.get("Content-Length") or 0) > 0
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if method in ("POST", "PUT", "DELETE") and has_body and ctype != "application/json":
                self.close_connection = True
                self._json(415, {"ok": False, "error": {
                    "error": "unsupported_media_type",
                    "message": "请求体必须是 application/json"}},
                    {"Connection": "close"})
                return
            try:
                body = self._read_body()
            except ValueError as exc:
                extra = {"Connection": "close"} if self.close_connection else None
                self._json(413 if "过大" in str(exc) else 400,
                           {"ok": False, "error": {"error": "bad_request",
                                                   "message": str(exc)}}, extra)
                return
            conn = db.get_conn()
            try:
                status, payload = api.dispatch(conn, method, path,
                                               api.parse_query(parsed.query),
                                               body, self._headers())
            except Exception:
                traceback.print_exc()
                status, payload = 500, {"ok": False, "error": {
                    "error": "internal_error", "message": "服务器内部错误"}}
            if isinstance(payload, dict) and "__raw__" in payload:
                self._send(status, str(payload["__raw__"]).encode("utf-8"),
                           payload["__content_type__"],
                           {"Content-Disposition":
                            f'attachment; filename="{payload["__filename__"]}"'})
                return
            self._json(status, payload)
            return

        self._serve_static(path)

    def _serve_static(self, path: str) -> None:
        if path in ("/", ""):
            path = "/index.html"
        rel = os.path.normpath(path.lstrip("/")).replace("\\", "/")
        if rel.startswith("..") or rel.startswith("web/"):
            self._json(404, {"ok": False, "error": {"error": "not_found"}})
            return
        target = config.WEB_DIR / rel
        try:
            target = target.resolve()
            if not str(target).startswith(str(config.WEB_DIR.resolve())):
                raise FileNotFoundError
            if not target.is_file():
                raise FileNotFoundError
        except (FileNotFoundError, OSError):
            self._json(404, {"ok": False, "error": {"error": "not_found",
                                                    "message": "页面不存在"}})
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = target.read_bytes()
        if content_type.startswith("text/") or content_type in (
                "application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        self._send(200, data, content_type)

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def log_message(self, fmt: str, *args) -> None:
        # 不输出查询串与请求体，避免任何凭据进入日志
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def make_server(host: str | None = None, port: int | None = None,
                db_path=None) -> ThreadingHTTPServer:
    if db_path is not None:
        config.DB_PATH = db_path
    httpd = ThreadingHTTPServer((host or config.HOST, port or config.PORT), Handler)
    httpd.daemon_threads = True
    return httpd


def serve(host: str | None = None, port: int | None = None) -> None:
    conn = db.connect()
    applied = db.apply_migrations(conn)
    conn.close()
    httpd = make_server(host, port)
    actual_host, actual_port = httpd.server_address[:2]
    print(f"宿电智析 V2.1 已启动：http://{actual_host}:{actual_port}")
    if applied:
        print(f"已应用迁移：{', '.join(applied)}")
    print(f"数据库：{config.DB_PATH}")
    print("按 Ctrl+C 停止。")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止…")
    finally:
        httpd.shutdown()
        httpd.server_close()
