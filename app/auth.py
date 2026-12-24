"""匿名凭据与访问控制。

* 成员令牌：随机 32 字节，仅存 SHA-256 哈希；令牌由浏览器本地保存。
* 填写码：6–8 位随机数字，仅存 PBKDF2-HMAC-SHA256 哈希 + 每宿舍独立盐。
* 管理员：SUDIAN_ADMIN_KEY 环境变量；未设置时在 data/admin.key 生成。
* 失败锁定：同一宿舍连续失败 JOIN_MAX_FAILED_ATTEMPTS 次后锁定一段时间。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from . import config, db


# ---------------------------------------------------------------- 哈希工具

def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_member_token() -> str:
    return secrets.token_urlsafe(32)


def hash_member_token(token: str) -> str:
    return sha256_hex("member:" + token)


def generate_join_code(digits: int | None = None) -> str:
    n = digits or secrets.choice([6, 7, 8])
    first = secrets.choice("123456789")
    rest = "".join(secrets.choice("0123456789") for _ in range(n - 1))
    return first + rest


def new_salt() -> str:
    return secrets.token_hex(16)


def hash_join_code(code: str, salt: str, iterations: int | None = None) -> str:
    it = iterations or config.JOIN_CODE_PBKDF2_ITERATIONS
    dk = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"),
                             bytes.fromhex(salt), it, dklen=32)
    return dk.hex()


def verify_join_code(code: str, salt: str, expected_hash: str,
                     iterations: int | None = None) -> bool:
    return hmac.compare_digest(hash_join_code(code, salt, iterations), expected_hash)


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6)}"


def anon_alias() -> str:
    """系统随机生成的宿舍匿名名称（不含身份信息）。"""
    return "宿舍-" + secrets.token_hex(2).upper()


# ---------------------------------------------------------------- 管理员

def admin_key() -> str:
    key = os.environ.get("SUDIAN_ADMIN_KEY", "").strip()
    if key:
        return key
    path = config.ADMIN_KEY_FILE
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(24)
    path.write_text(key, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def check_admin(header_value: str | None) -> bool:
    if not header_value:
        return False
    return hmac.compare_digest(header_value.strip(), admin_key())


# ---------------------------------------------------------------- 成员令牌

def lookup_member(conn, token: str | None):
    if not token:
        return None
    row = conn.execute(
        "SELECT * FROM member WHERE token_hash = ?", (hash_member_token(token),)
    ).fetchone()
    return row


def require_member(conn, token: str | None):
    row = lookup_member(conn, token)
    if row is None:
        raise PermissionError("需要有效的填写令牌")
    if row["status"] == "withdrawn":
        raise PermissionError("该成员记录已退出")
    return row


# ---------------------------------------------------------------- 失败锁定

def lock_state(conn, dorm_row) -> tuple[bool, int]:
    """返回 (是否锁定, 锁定剩余秒数)。"""
    until = dorm_row["join_locked_until"]
    if not until:
        return False, 0
    now = datetime.now(timezone.utc)
    try:
        ts = datetime.fromisoformat(until)
    except ValueError:
        return False, 0
    if ts <= now:
        return False, 0
    return True, int((ts - now).total_seconds())


def reset_join_failures(conn, dorm_id: str) -> None:
    conn.execute(
        "UPDATE dorm SET failed_join_attempts = 0, join_locked_until = NULL WHERE dorm_id = ?",
        (dorm_id,),
    )


def join_code_expired(dorm_row) -> bool:
    exp = dorm_row["join_code_expires_at"]
    if not exp:
        return False
    try:
        return datetime.fromisoformat(exp) <= datetime.now(timezone.utc)
    except ValueError:
        return False
