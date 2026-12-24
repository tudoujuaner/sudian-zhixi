"""领域层：宿舍/成员/答案/公共信息冲突/审计。

原始答案只写 member_answer 与 dorm_public_answer。
派生数据只写 derived_dorm_feature / match_result / cluster_*。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from . import auth, config, db
from .survey import (
    PUBLIC_FIELDS,
    SURVEY,
    Answer,
    STATUS_ANSWERED,
    STATUS_NULL,
    ValidationError,
    field_visible,
)


# ------------------------------------------------------------------ 审计

def audit(conn, actor_kind: str, actor_id: str | None, action: str,
          subject: str | None = None, detail: dict | None = None) -> None:
    """审计日志不写入填写码明文与个人答案明文。"""
    conn.execute(
        "INSERT INTO audit_log (at, actor_kind, actor_id, action, subject, detail_json)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (db.utcnow(), actor_kind, actor_id, action, subject,
         json.dumps(detail or {}, ensure_ascii=False)),
    )


# ------------------------------------------------------------------ 答案读写

def load_answers(conn, member_id: str) -> dict[str, Answer]:
    rows = conn.execute(
        "SELECT field_id, value_json, answer_status, choice_code"
        " FROM member_answer WHERE member_id = ?", (member_id,)).fetchall()
    out: dict[str, Answer] = {}
    for r in rows:
        value = json.loads(r["value_json"]) if r["value_json"] is not None else None
        out[r["field_id"]] = Answer(value, r["answer_status"], r["choice_code"])
    return out


def load_public_answers(conn, dorm_id: str) -> dict[str, Answer]:
    rows = conn.execute(
        "SELECT field_id, value_json, answer_status, choice_code"
        " FROM dorm_public_answer WHERE dorm_id = ?", (dorm_id,)).fetchall()
    out: dict[str, Answer] = {}
    for r in rows:
        value = json.loads(r["value_json"]) if r["value_json"] is not None else None
        out[r["field_id"]] = Answer(value, r["answer_status"], r["choice_code"])
    return out


def _upsert_member_answer(conn, member_id: str, fid: str, ans: Answer) -> None:
    now = db.utcnow()
    value_json = None if ans.value is None else json.dumps(ans.value, ensure_ascii=False)
    conn.execute(
        "INSERT INTO member_answer (member_id, field_id, value_json, answer_status,"
        " choice_code, answered_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(member_id, field_id) DO UPDATE SET"
        " value_json = excluded.value_json, answer_status = excluded.answer_status,"
        " choice_code = excluded.choice_code, updated_at = excluded.updated_at",
        (member_id, fid, value_json, ans.status, ans.choice_code, now, now))


def _prune_member_answers(conn, member_id: str) -> dict[str, int]:
    """删除已不可见字段的答案，并裁剪矩阵中不再适用的行。返回统计。"""
    answers = load_answers(conn, member_id)
    removed_fields: list[str] = []
    trimmed: dict[str, int] = {}

    for fid, ans in list(answers.items()):
        f = SURVEY.by_id.get(fid)
        if f is None:
            continue
        if not field_visible(f, answers, SURVEY.by_id):
            removed_fields.append(fid)

    for fid in removed_fields:
        conn.execute("DELETE FROM member_answer WHERE member_id = ? AND field_id = ?",
                     (member_id, fid))
        answers.pop(fid, None)

    for f in SURVEY.fields:
        if f.kind != "matrix" or not f.rows_from:
            continue
        ans = answers.get(f.id)
        if ans is None or not isinstance(ans.value, dict):
            continue
        expected = {r.code for r in SURVEY.matrix_rows(f, answers)}
        rows = dict(ans.value.get("rows") or {})
        kept = {k: v for k, v in rows.items() if k in expected}
        if len(kept) != len(rows):
            trimmed[f.id] = len(rows) - len(kept)
            new_value = {"rows": kept}
            status = STATUS_ANSWERED if kept or not expected else ans.status
            _upsert_member_answer(conn, member_id, f.id, Answer(new_value, status, None))

    return {"removed_fields": removed_fields, "trimmed_rows": trimmed}


def save_answers(conn, member_id: str, incoming: dict) -> dict:
    """按问卷顺序校验并保存；提交部分字段（自动保存）时只覆盖传入字段。

    跳题路径下不可见的字段（例如 P08 选“不知道”后的 P09/P10）不应被提交；
    这类字段在服务端被安全忽略并记录到 ``ignored``，而不是让整次保存失败。
    """
    if not isinstance(incoming, dict) or not incoming:
        raise ValidationError("no answers in payload", None, "empty")
    answers = load_answers(conn, member_id)
    saved: list[str] = []
    ignored: list[str] = []
    errors: list[dict] = []

    for f in SURVEY.fields:
        if f.id not in incoming:
            continue
        if f.module == "P":
            # 公共模块只能走 /api/dorm/public；此处静默忽略，避免原始答案串层
            ignored.append(f.id)
            continue
        if f.kind != "system" and not field_visible(f, answers, SURVEY.by_id):
            ignored.append(f.id)
            continue
        try:
            ans = SURVEY.validate_answer(f.id, incoming[f.id], answers)
        except ValidationError as exc:
            errors.append(exc.as_dict())
            continue
        _upsert_member_answer(conn, member_id, f.id, ans)
        answers[f.id] = ans
        saved.append(f.id)

    pruned = _prune_member_answers(conn, member_id)
    if errors:
        raise MultiValidationError(errors, saved=saved, pruned=pruned)
    return {"saved": saved, "ignored": ignored, "pruned": pruned}


class MultiValidationError(ValidationError):
    def __init__(self, errors: list[dict], saved: list[str] | None = None,
                 pruned: dict | None = None):
        super().__init__("部分字段校验失败", None, "partial_validation")
        self.errors = errors
        self.saved = saved or []
        self.pruned = pruned or {}

    def as_dict(self) -> dict:
        return {"error": "partial_validation", "message": self.message,
                "fields": self.errors, "saved": self.saved, "pruned": self.pruned}


# ------------------------------------------------------------------ 宿舍与成员

def create_dorm(conn, mode: str, alias: str | None = None,
                actor: str = "system") -> dict:
    if mode not in ("single", "multi"):
        raise ValidationError("mode 必须是 single 或 multi", None, "invalid_mode")
    now = db.utcnow()
    dorm_id = auth.new_id("D")
    dorm_alias = (alias or auth.anon_alias())[:24]
    join_code = None
    code_hash = code_salt = None
    expires = None
    iterations = None

    if mode == "multi":
        join_code = auth.generate_join_code()
        code_salt = auth.new_salt()
        iterations = config.JOIN_CODE_PBKDF2_ITERATIONS
        code_hash = auth.hash_join_code(join_code, code_salt, iterations)
        expires = (datetime.now(timezone.utc)
                   + timedelta(hours=config.JOIN_CODE_TTL_HOURS)).isoformat(timespec="seconds")

    conn.execute(
        "INSERT INTO dorm (dorm_id, dorm_alias, survey_version, mode, status,"
        " join_code_hash, join_code_salt, join_code_created_at, join_code_expires_at,"
        " join_code_iterations, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)",
        (dorm_id, dorm_alias, config.SURVEY_VERSION, mode, code_hash, code_salt,
         now if join_code else None, expires, iterations, now, now))

    member = create_member(conn, dorm_id, is_creator=True)
    # A 模块由入口选择直接落地，保证问卷从第一步起就自洽
    seeded = {"A01": {"choice": mode}, "A02": {"choice": "agree"}}
    if mode == "multi":
        seeded["A03"] = {"choice": "create"}
        # A05 在 A03=create 时是必填项。即使创建者留空、由系统随机生成名称，
        # 也必须把最终采用的 dorm_alias 记入 A05，否则提交时会一直报 A05 缺失。
        seeded["A05"] = {"text": dorm_alias}
    save_answers(conn, member["member_id"], seeded)
    audit(conn, actor, member["member_id"], "dorm.create", dorm_id,
          {"mode": mode, "survey_version": config.SURVEY_VERSION,
           "join_code_issued": bool(join_code)})
    return {"dorm_id": dorm_id, "dorm_alias": dorm_alias, "mode": mode,
            "member": member, "join_code": join_code, "join_code_expires_at": expires}


def create_member(conn, dorm_id: str, is_creator: bool = False) -> dict:
    token = auth.new_member_token()
    member_id = auth.new_id("M")
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM member WHERE dorm_id = ?", (dorm_id,)).fetchone()
    anon = f"M-{int(row['n']) + 1:02d}"
    now = db.utcnow()
    conn.execute(
        "INSERT INTO member (member_id, dorm_id, anon_code, token_hash, status,"
        " is_creator, created_at) VALUES (?, ?, ?, ?, 'active', ?, ?)",
        (member_id, dorm_id, anon, auth.hash_member_token(token), 1 if is_creator else 0, now))
    return {"member_id": member_id, "anon_code": anon, "token": token,
            "is_creator": bool(is_creator)}


def find_dorm_by_code(conn, code: str):
    """在未撤销、未过期、未锁定的多人宿舍中匹配填写码。"""
    code = (code or "").strip()
    if not (code.isdigit() and 6 <= len(code) <= 8):
        return None, "format"
    rows = conn.execute(
        "SELECT * FROM dorm WHERE mode = 'multi' AND status = 'active'"
        " AND join_code_hash IS NOT NULL AND join_code_revoked = 0").fetchall()
    for row in rows:
        if auth.join_code_expired(row):
            continue
        if auth.verify_join_code(code, row["join_code_salt"], row["join_code_hash"],
                                 row["join_code_iterations"]):
            return row, None
    return None, "nomatch"


def join_dorm(conn, code: str) -> dict:
    row, reason = find_dorm_by_code(conn, code)
    if row is None:
        if reason == "format":
            raise ValidationError("填写码应为 6–8 位数字", "A04", "invalid_code")
        raise ValidationError("填写码无效或已过期", "A04", "code_not_found")

    locked, wait = auth.lock_state(conn, row)
    if locked:
        raise ValidationError(f"尝试次数过多，请 {max(wait // 60, 1)} 分钟后再试",
                              "A04", "locked")
    member = create_member(conn, row["dorm_id"])
    auth.reset_join_failures(conn, row["dorm_id"])
    save_answers(conn, member["member_id"], {
        "A01": {"choice": "multi"},
        "A02": {"choice": "agree"},
        "A03": {"choice": "join"},
        "A04": {"text": code},
    })
    audit(conn, "member", member["member_id"], "dorm.join", row["dorm_id"], {})
    return {"dorm_id": row["dorm_id"], "dorm_alias": row["dorm_alias"],
            "member": member, "join_code_expires_at": row["join_code_expires_at"]}


def rotate_join_code(conn, dorm_id: str, actor: str) -> dict:
    row = conn.execute("SELECT * FROM dorm WHERE dorm_id = ?", (dorm_id,)).fetchone()
    if row is None:
        raise LookupError("宿舍不存在")
    code = auth.generate_join_code()
    salt = auth.new_salt()
    iterations = config.JOIN_CODE_PBKDF2_ITERATIONS
    expires = (datetime.now(timezone.utc)
               + timedelta(hours=config.JOIN_CODE_TTL_HOURS)).isoformat(timespec="seconds")
    conn.execute(
        "UPDATE dorm SET join_code_hash = ?, join_code_salt = ?, join_code_iterations = ?,"
        " join_code_created_at = ?, join_code_expires_at = ?, join_code_revoked = 0,"
        " failed_join_attempts = 0, join_locked_until = NULL, updated_at = ?"
        " WHERE dorm_id = ?",
        (auth.hash_join_code(code, salt, iterations), salt, iterations,
         db.utcnow(), expires, db.utcnow(), dorm_id))
    audit(conn, "member", actor, "dorm.join_code.rotate", dorm_id, {})
    return {"join_code": code, "join_code_expires_at": expires}


def revoke_join_code(conn, dorm_id: str, actor: str) -> None:
    conn.execute(
        "UPDATE dorm SET join_code_revoked = 1, updated_at = ? WHERE dorm_id = ?",
        (db.utcnow(), dorm_id))
    audit(conn, "member", actor, "dorm.join_code.revoke", dorm_id, {})


def submit_member(conn, member_row) -> dict:
    answers = load_answers(conn, member_row["member_id"])
    missing = SURVEY.missing_required(answers)
    if missing:
        raise MultiValidationError(
            [{"field_id": fid, "error": "required", "message": f"{fid} 必填"} for fid in missing])
    now = db.utcnow()
    conn.execute(
        "UPDATE member SET status = 'submitted', submitted_at = ? WHERE member_id = ?",
        (now, member_row["member_id"]))
    conn.execute("UPDATE dorm SET updated_at = ? WHERE dorm_id = ?",
                 (now, member_row["dorm_id"]))
    audit(conn, "member", member_row["member_id"], "member.submit",
          member_row["dorm_id"], {"fields": len(answers)})
    return {"member_id": member_row["member_id"], "status": "submitted",
            "answered_fields": len(answers)}


def withdraw_member(conn, member_row, actor_kind: str = "member",
                    purge: bool = True) -> dict:
    """成员退出：撤销个人记录并按隐私规则清除其原始答案。"""
    member_id = member_row["member_id"]
    dorm_id = member_row["dorm_id"]
    now = db.utcnow()
    deleted = 0
    if purge:
        cur = conn.execute("DELETE FROM member_answer WHERE member_id = ?", (member_id,))
        deleted = cur.rowcount
    conn.execute(
        "UPDATE member SET status = 'withdrawn', withdrawn_at = ?, token_hash = ?"
        " WHERE member_id = ?",
        (now, auth.hash_member_token(auth.new_member_token()), member_id))
    # 该成员提出的未解决异议一并作废，避免悬空引用
    conn.execute(
        "UPDATE public_conflict SET status = 'dismissed', updated_at = ?"
        " WHERE dorm_id = ? AND raised_by = ? AND status = 'open'",
        (now, dorm_id, member_id))
    conn.execute(
        "DELETE FROM public_confirmation WHERE member_id = ?", (member_id,))
    # 若退出的成员曾提交公共信息，公共答案保留但需要重新核对
    conn.execute(
        "UPDATE dorm_public_answer SET verified_status = 'unverified', updated_at = ?"
        " WHERE dorm_id = ? AND source_member_id = ?",
        (now, dorm_id, member_id))
    conn.execute("UPDATE dorm SET updated_at = ? WHERE dorm_id = ?", (now, dorm_id))
    audit(conn, actor_kind, member_id, "member.withdraw", dorm_id,
          {"purged_answers": deleted})
    return {"member_id": member_id, "status": "withdrawn", "purged_answers": deleted}


def delete_member_admin(conn, member_id: str) -> dict:
    row = conn.execute("SELECT * FROM member WHERE member_id = ?", (member_id,)).fetchone()
    if row is None:
        raise LookupError("成员不存在")
    return withdraw_member(conn, row, actor_kind="admin", purge=True)


def declare_consent_refused(conn, dorm_id: str, member_id: str) -> None:
    conn.execute("UPDATE dorm SET status = 'declined', updated_at = ? WHERE dorm_id = ?",
                 (db.utcnow(), dorm_id))
    audit(conn, "member", member_id, "dorm.consent_refused", dorm_id, {})


# ------------------------------------------------------------------ 公共信息

def save_public_answers(conn, dorm_id: str, member_id: str, incoming: dict,
                        is_creator: bool, is_admin: bool = False) -> dict:
    if not (is_creator or is_admin):
        raise PermissionError("只有创建者可以修改宿舍公共信息")
    existing = load_public_answers(conn, dorm_id)
    saved: list[str] = []
    ignored: list[str] = []
    for f in SURVEY.fields_p:
        if f.id not in incoming:
            continue
        if not field_visible(f, existing, SURVEY.by_id):
            ignored.append(f.id)
            continue
        ans = SURVEY.validate_answer(f.id, incoming[f.id], existing)
        existing[f.id] = ans
        value_json = None if ans.value is None else json.dumps(ans.value, ensure_ascii=False)
        now = db.utcnow()
        conn.execute(
            "INSERT INTO dorm_public_answer (dorm_id, field_id, value_json, answer_status,"
            " choice_code, source_member_id, verified_status, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'unverified', ?)"
            " ON CONFLICT(dorm_id, field_id) DO UPDATE SET"
            " value_json = excluded.value_json, answer_status = excluded.answer_status,"
            " choice_code = excluded.choice_code, source_member_id = excluded.source_member_id,"
            " verified_status = 'unverified', updated_at = excluded.updated_at",
            (dorm_id, f.id, value_json, ans.status, ans.choice_code, member_id, now))
        # 公共值变化后，旧确认失效
        conn.execute("DELETE FROM public_confirmation WHERE dorm_id = ? AND field_id = ?",
                     (dorm_id, f.id))
        saved.append(f.id)
    pruned = _prune_public_answers(conn, dorm_id, existing)
    conn.execute("UPDATE dorm SET updated_at = ? WHERE dorm_id = ?",
                 (db.utcnow(), dorm_id))
    audit(conn, "member" if not is_admin else "admin", member_id,
          "dorm_public.save", dorm_id, {"fields": saved, "ignored": ignored})
    return {"saved": saved, "ignored": ignored, "pruned": pruned}


def _prune_public_answers(conn, dorm_id: str, answers: dict[str, Answer]) -> list[str]:
    """删除因跳题而不再可见的公共字段答案（如 P08 选“不知道”后的 P09/P10）。"""
    removed: list[str] = []
    for fid in list(answers.keys()):
        f = SURVEY.by_id.get(fid)
        if f is None:
            continue
        if not field_visible(f, answers, SURVEY.by_id):
            conn.execute("DELETE FROM dorm_public_answer WHERE dorm_id = ? AND field_id = ?",
                         (dorm_id, fid))
            conn.execute("DELETE FROM public_confirmation WHERE dorm_id = ? AND field_id = ?",
                         (dorm_id, fid))
            answers.pop(fid, None)
            removed.append(fid)
    return removed


def public_answer_state(conn, dorm_id: str) -> dict:
    rows = conn.execute(
        "SELECT * FROM dorm_public_answer WHERE dorm_id = ?", (dorm_id,)).fetchall()
    conflicts = conn.execute(
        "SELECT * FROM public_conflict WHERE dorm_id = ? ORDER BY created_at",
        (dorm_id,)).fetchall()
    confirmations = conn.execute(
        "SELECT * FROM public_confirmation WHERE dorm_id = ?", (dorm_id,)).fetchall()
    public = {}
    for r in rows:
        public[r["field_id"]] = {
            "value": json.loads(r["value_json"]) if r["value_json"] else None,
            "answer_status": r["answer_status"],
            "choice_code": r["choice_code"],
            "verified_status": r["verified_status"],
            "source_member_id": r["source_member_id"],
            "updated_at": r["updated_at"],
        }
    conf_map: dict[str, list[dict]] = {}
    for c in conflicts:
        conf_map.setdefault(c["field_id"], []).append({
            "conflict_id": c["conflict_id"],
            "original_value": json.loads(c["original_value_json"]) if c["original_value_json"] else None,
            "original_choice_code": c["original_choice_code"],
            "proposed_value": json.loads(c["proposed_value_json"]) if c["proposed_value_json"] else None,
            "proposed_choice_code": c["proposed_choice_code"],
            "raised_by": c["raised_by"],
            "status": c["status"],
            "created_at": c["created_at"],
            "updated_at": c["updated_at"],
        })
    conf_ok: dict[str, int] = {}
    for c in confirmations:
        if c["decision"] == "confirmed":
            conf_ok[c["field_id"]] = conf_ok.get(c["field_id"], 0) + 1
    return {"answers": public, "conflicts": conf_map, "confirmations": conf_ok}


def confirm_public_field(conn, dorm_id: str, member_id: str, field_id: str,
                         decision: str, proposed: dict | None = None) -> dict:
    if field_id not in PUBLIC_FIELDS:
        raise ValidationError("只能核对宿舍公共字段", field_id, "not_public_field")
    if decision not in ("confirmed", "disputed"):
        raise ValidationError("decision 必须是 confirmed 或 disputed", field_id, "invalid")
    row = conn.execute(
        "SELECT * FROM dorm_public_answer WHERE dorm_id = ? AND field_id = ?",
        (dorm_id, field_id)).fetchone()
    if row is None:
        raise LookupError("该公共字段尚无答案可核对")

    now = db.utcnow()
    if decision == "confirmed":
        conn.execute(
            "INSERT INTO public_confirmation (dorm_id, field_id, member_id, decision, created_at)"
            " VALUES (?, ?, ?, 'confirmed', ?)"
            " ON CONFLICT(dorm_id, field_id, member_id) DO UPDATE SET"
            " decision = 'confirmed', created_at = excluded.created_at",
            (dorm_id, field_id, member_id, now))
        open_exists = conn.execute(
            "SELECT 1 FROM public_conflict WHERE dorm_id = ? AND field_id = ? AND status = 'open'",
            (dorm_id, field_id)).fetchone()
        if not open_exists:
            _maybe_mark_confirmed(conn, dorm_id, field_id, now)
        audit(conn, "member", member_id, "dorm_public.confirm", dorm_id, {"field": field_id})
        return {"field_id": field_id, "decision": "confirmed"}

    if proposed is None:
        raise ValidationError("提出差异时必须给出你观察到的取值", field_id, "missing_proposal")
    field = SURVEY.field(field_id)
    existing = load_public_answers(conn, dorm_id)
    try:
        ans = SURVEY.validate_answer(field_id, proposed, existing)
    except ValidationError as exc:
        raise ValidationError(f"异议取值不合法：{exc.message}", field_id, exc.code)
    conflict_id = auth.new_id("C")
    conn.execute(
        "INSERT INTO public_conflict (conflict_id, dorm_id, field_id, original_value_json,"
        " original_choice_code, proposed_value_json, proposed_choice_code, raised_by,"
        " status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)",
        (conflict_id, dorm_id, field_id, row["value_json"], row["choice_code"],
         None if ans.value is None else json.dumps(ans.value, ensure_ascii=False),
         ans.choice_code, member_id, now, now))
    conn.execute(
        "UPDATE dorm_public_answer SET verified_status = 'conflicted', updated_at = ?"
        " WHERE dorm_id = ? AND field_id = ?", (now, dorm_id, field_id))
    conn.execute(
        "DELETE FROM public_confirmation WHERE dorm_id = ? AND field_id = ?",
        (dorm_id, field_id))
    audit(conn, "member", member_id, "dorm_public.dispute", dorm_id, {"field": field_id})
    return {"conflict_id": conflict_id, "field_id": field_id, "decision": "disputed",
            "verified_status": "conflicted"}


def _maybe_mark_confirmed(conn, dorm_id: str, field_id: str, now: str) -> None:
    total = conn.execute(
        "SELECT COUNT(*) AS n FROM member WHERE dorm_id = ? AND status != 'withdrawn'",
        (dorm_id,)).fetchone()["n"]
    ok = conn.execute(
        "SELECT COUNT(*) AS n FROM public_confirmation WHERE dorm_id = ? AND field_id = ?"
        " AND decision = 'confirmed'", (dorm_id, field_id)).fetchone()["n"]
    if total > 0 and ok >= total:
        conn.execute(
            "UPDATE dorm_public_answer SET verified_status = 'confirmed', updated_at = ?"
            " WHERE dorm_id = ? AND field_id = ?", (now, dorm_id, field_id))


def resolve_conflict(conn, conflict_id: str, action: str, actor: str,
                     note: str | None = None) -> dict:
    row = conn.execute("SELECT * FROM public_conflict WHERE conflict_id = ?",
                       (conflict_id,)).fetchone()
    if row is None:
        raise LookupError("异议记录不存在")
    if row["status"] != "open":
        raise ValidationError("该异议已处理", None, "already_resolved")
    status = {"accept": "resolved_accept_proposal",
              "keep": "resolved_keep_original",
              "dismiss": "dismissed"}.get(action)
    if status is None:
        raise ValidationError("action 必须是 accept / keep / dismiss", None, "invalid")
    now = db.utcnow()
    if action == "accept":
        conn.execute(
            "UPDATE dorm_public_answer SET value_json = ?, choice_code = ?,"
            " verified_status = 'confirmed', updated_at = ?"
            " WHERE dorm_id = ? AND field_id = ?",
            (row["proposed_value_json"], row["proposed_choice_code"], now,
             row["dorm_id"], row["field_id"]))
    elif action == "keep":
        conn.execute(
            "UPDATE dorm_public_answer SET verified_status = 'confirmed', updated_at = ?"
            " WHERE dorm_id = ? AND field_id = ?", (now, row["dorm_id"], row["field_id"]))
    else:
        remaining = conn.execute(
            "SELECT COUNT(*) AS n FROM public_conflict WHERE dorm_id = ? AND field_id = ?"
            " AND status = 'open' AND conflict_id != ?",
            (row["dorm_id"], row["field_id"], conflict_id)).fetchone()["n"]
        if remaining == 0:
            conn.execute(
                "UPDATE dorm_public_answer SET verified_status = 'unverified', updated_at = ?"
                " WHERE dorm_id = ? AND field_id = ?",
                (now, row["dorm_id"], row["field_id"]))
    conn.execute(
        "UPDATE public_conflict SET status = ?, updated_at = ?, resolved_by = ?,"
        " resolution_note = ? WHERE conflict_id = ?",
        (status, now, actor, note, conflict_id))
    audit(conn, "admin", actor, "public_conflict.resolve", row["dorm_id"],
          {"conflict_id": conflict_id, "action": action})
    return {"conflict_id": conflict_id, "status": status}


# ------------------------------------------------------------------ 查询

def dorm_members(conn, dorm_id: str, include_withdrawn: bool = False) -> list[sqlite3.Row]:
    sql = "SELECT * FROM member WHERE dorm_id = ?"
    if not include_withdrawn:
        sql += " AND status != 'withdrawn'"
    sql += " ORDER BY anon_code"
    return conn.execute(sql, (dorm_id,)).fetchall()


def member_answers_payload(conn, member_id: str) -> dict:
    answers = load_answers(conn, member_id)
    return {fid: {"value": a.value, "answer_status": a.status, "choice_code": a.choice_code}
            for fid, a in answers.items()}
