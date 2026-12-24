"""HTTP API。

约定：
* 成功 {"ok": true, "data": ...}；失败 {"ok": false, "error": {...}}
* 成员鉴权：X-Member-Token（或 Authorization: Bearer）
* 管理员鉴权：X-Admin-Key
* 任何响应都不回显填写码明文，除非是创建/轮换那一刻的返回。
"""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qs

from . import auth, config, db, export, matching, pipeline, store
from .ratelimit import AttemptLimiter
from .clustering import (
    build_dataset,
    dataset_preview,
    latest_runs,
    list_runs,
    numpy_status,
    run_dataset,
)
from .rules import (
    IDENTITIES,
    MANUAL_IDENTITIES,
    PLACES,
    RULE_VERSION,
    SPECIES,
    validate_catalog,
)
from .survey import PUBLIC_FIELDS, SURVEY, SURVEY_VERSION, Answer, ValidationError

# 失败尝试限流：填写码按来源 15 分钟窗口；管理员密钥单独计数
JOIN_LIMITER = AttemptLimiter(config.JOIN_MAX_FAILED_ATTEMPTS,
                              window_seconds=15 * 60,
                              lock_seconds=config.JOIN_LOCK_MINUTES * 60)
ADMIN_LIMITER = AttemptLimiter(10, window_seconds=15 * 60,
                               lock_seconds=config.JOIN_LOCK_MINUTES * 60)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}

    def payload(self) -> dict:
        body = {"error": self.code, "message": self.message}
        for key, value in self.extra.items():
            if key in ("error", "message"):
                continue
            body[key] = value
        return {"ok": False, "error": body}


class Ctx:
    def __init__(self, conn, method: str, path: str, params: dict, query: dict,
                 body: dict, headers: dict):
        self.conn = conn
        self.method = method
        self.path = path
        self.params = params
        self.query = query
        self.body = body or {}
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self._member = None
        self._member_loaded = False

    # -- 鉴权 --
    @property
    def client_addr(self) -> str:
        """由服务器注入的客户端地址；API 直连调用时回退为 unknown。"""
        return (self.headers.get("x-client-addr") or "unknown").strip()

    @property
    def member_token(self) -> str | None:
        tok = self.headers.get("x-member-token")
        if tok:
            return tok.strip()
        authz = self.headers.get("authorization", "")
        if authz.lower().startswith("bearer "):
            return authz[7:].strip()
        return None

    @property
    def member(self):
        if not self._member_loaded:
            self._member = auth.lookup_member(self.conn, self.member_token)
            self._member_loaded = True
        return self._member

    def require_member(self):
        row = self.member
        if row is None:
            raise ApiError(401, "unauthorized", "缺少或无效的填写令牌")
        if row["status"] == "withdrawn":
            raise ApiError(403, "withdrawn", "该成员记录已退出，无法继续访问")
        return row

    def require_creator(self):
        row = self.require_member()
        if not row["is_creator"]:
            raise ApiError(403, "forbidden", "只有创建者可以执行该操作")
        return row

    def is_admin(self) -> bool:
        return auth.check_admin(self.headers.get("x-admin-key"))

    def require_admin(self):
        key = self.client_addr
        locked, retry = ADMIN_LIMITER.status(key)
        if locked:
            raise ApiError(429, "admin_locked",
                           f"管理员密钥尝试次数过多，请 {max(retry // 60, 1)} 分钟后再试")
        if not self.is_admin():
            # 只对“提交了错误密钥”计数；完全没带密钥属于未登录，不计入猜测次数
            if self.headers.get("x-admin-key"):
                ADMIN_LIMITER.record_failure(key)
            raise ApiError(401, "admin_unauthorized", "需要管理员密钥")
        ADMIN_LIMITER.reset(key)
        return True

    def dorm(self, dorm_id: str):
        row = self.conn.execute("SELECT * FROM dorm WHERE dorm_id = ?", (dorm_id,)).fetchone()
        if row is None:
            raise ApiError(404, "not_found", "宿舍不存在")
        return row

    def member_dorm(self):
        m = self.require_member()
        return self.dorm(m["dorm_id"])


ROUTES: list[tuple[str, re.Pattern, str, bool]] = []


def route(method: str, pattern: str, admin: bool = False):
    regex = re.compile("^" + pattern + "$")

    def deco(fn):
        ROUTES.append((method, regex, fn.__name__, admin))
        _HANDLERS[fn.__name__] = fn
        return fn
    return deco


_HANDLERS: dict = {}


# ------------------------------------------------------------------ 基础

@route("GET", r"/api/health")
def health(ctx: Ctx) -> dict:
    problems = validate_catalog()
    numpy = numpy_status()
    return {
        "status": "ok" if not problems else "degraded",
        "survey_version": SURVEY_VERSION,
        "rule_version": RULE_VERSION,
        "catalog_problems": problems,
        "numpy": numpy,
        "clustering_available": numpy["available"],
        "time": db.utcnow(),
    }


@route("GET", r"/api/survey")
def get_survey(ctx: Ctx) -> dict:
    return SURVEY.as_dict()


@route("GET", r"/api/meta")
def get_meta(ctx: Ctx) -> dict:
    return {
        "survey_version": SURVEY_VERSION,
        "rule_version": RULE_VERSION,
        "feature_version": config.FEATURE_VERSION,
        "cluster_version": config.CLUSTER_VERSION,
        "min_members_for_detail": config.MIN_MEMBERS_FOR_DETAIL,
        "min_dorms_for_cluster": config.MIN_DORMS_FOR_CLUSTER,
        "join_code_ttl_hours": config.JOIN_CODE_TTL_HOURS,
        "numpy": numpy_status(),
        "species": [{"id": s.id, "name": s.name, "auto": s.auto} for s in SPECIES],
        "identities": [{"id": s.id, "name": s.name, "auto": s.auto}
                       for s in (*IDENTITIES, *MANUAL_IDENTITIES)],
        "places": [{"id": p.id, "name": p.name, "optional": p.optional,
                    "requires_human_confirm": p.requires_human_confirm} for p in PLACES],
        "narrative_styles": [
            {"id": "warm", "name": "温和叙述"},
            {"id": "deadpan", "name": "冷面吐槽"},
            {"id": "epic", "name": "史诗旁白"},
            {"id": "documentary", "name": "纪录片解说"},
            {"id": "fairytale", "name": "童话口吻"},
        ],
        "notices": [
            "人物与地点是创意化表达，不是科学人格、心理或社会身份诊断。",
            "P08 电量完全自愿；P22 缴费次数不换算为电量。",
            "宿舍是聚类单位；多人填写不会增加宿舍样本量。",
        ],
    }


# ------------------------------------------------------------------ 进入问卷

@route("POST", r"/api/dorm")
def create_dorm(ctx: Ctx) -> dict:
    body = ctx.body
    mode = body.get("mode")
    if not body.get("consent", False):
        raise ApiError(400, "consent_required", "未同意匿名提交，问卷结束；未创建任何记录")
    if mode not in ("single", "multi"):
        raise ApiError(400, "invalid_mode", "请选择单人填写或多人协同填写")
    alias = (body.get("alias") or "").strip() or None
    with db.transaction(ctx.conn):
        created = store.create_dorm(ctx.conn, mode, alias)
        member = created["member"]
        summary = pipeline.recompute_dorm(ctx.conn, created["dorm_id"])
    return {
        "dorm": {"dorm_id": created["dorm_id"], "dorm_alias": created["dorm_alias"],
                 "mode": created["mode"], "status": "active"},
        "member": {"member_id": member["member_id"], "anon_code": member["anon_code"],
                   "token": member["token"], "is_creator": True},
        "join_code": created["join_code"],
        "join_code_expires_at": created["join_code_expires_at"],
        "n_members": summary.get("n_members", 1),
    }


@route("POST", r"/api/dorm/join")
def join_dorm(ctx: Ctx) -> dict:
    code = str(ctx.body.get("code") or "").strip()
    if not ctx.body.get("consent", False):
        raise ApiError(400, "consent_required", "未同意匿名提交，问卷结束")

    # 填写码只有 20–27 bit 熵：必须在入口按来源限流，否则可被在线枚举。
    addr = ctx.client_addr
    locked, retry = JOIN_LIMITER.status(addr)
    if locked:
        raise ApiError(429, "too_many_attempts",
                       f"填写码尝试次数过多，请 {max(retry // 60, 1)} 分钟后再试")
    with db.transaction(ctx.conn):
        try:
            joined = store.join_dorm(ctx.conn, code)
        except ValidationError as exc:
            JOIN_LIMITER.record_failure(addr)
            raise ApiError(400, exc.code, exc.message)
        JOIN_LIMITER.reset(addr)
        member = joined["member"]
        pipeline.recompute_dorm(ctx.conn, joined["dorm_id"])
    return {
        "dorm": {"dorm_id": joined["dorm_id"], "dorm_alias": joined["dorm_alias"],
                 "mode": "multi", "status": "active"},
        "member": {"member_id": member["member_id"], "anon_code": member["anon_code"],
                   "token": member["token"], "is_creator": False},
        "join_code_expires_at": joined["join_code_expires_at"],
    }


def _member_payload(conn, member_row) -> dict:
    row = conn.execute("SELECT * FROM member WHERE member_id = ?",
                       (member_row["member_id"],)).fetchone()
    dorm = conn.execute("SELECT * FROM dorm WHERE dorm_id = ?",
                        (row["dorm_id"],)).fetchone()
    answers = store.load_answers(conn, row["member_id"])
    missing = SURVEY.missing_required(answers)
    return {
        "member": {
            "member_id": row["member_id"],
            "anon_code": row["anon_code"],
            "is_creator": bool(row["is_creator"]),
            "status": row["status"],
        },
        "dorm": {
            "dorm_id": dorm["dorm_id"],
            "dorm_alias": dorm["dorm_alias"],
            "mode": dorm["mode"],
            "status": dorm["status"],
            "survey_version": dorm["survey_version"],
            "join_code_expires_at": dorm["join_code_expires_at"],
            "join_code_revoked": bool(dorm["join_code_revoked"]),
        },
        "answers": store.member_answers_payload(conn, row["member_id"]),
        "missing_required": missing,
        "complete": not missing,
        "n_answers": len(answers),
    }


@route("GET", r"/api/me")
def get_me(ctx: Ctx) -> dict:
    row = ctx.require_member()
    return _member_payload(ctx.conn, row)


@route("PUT", r"/api/me/answers")
def put_me_answers(ctx: Ctx) -> dict:
    row = ctx.require_member()
    answers = ctx.body.get("answers")
    if not isinstance(answers, dict) or not answers:
        raise ApiError(400, "empty_answers", "answers 必须是非空对象")
    with db.transaction(ctx.conn):
        try:
            result = store.save_answers(ctx.conn, row["member_id"], answers)
        except store.MultiValidationError as exc:
            pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
            raise ApiError(400, "validation_failed",
                           "部分答案未通过校验，其余已保存", exc.as_dict())
        except ValidationError as exc:
            raise ApiError(400, exc.code, exc.message, {"field_id": exc.field_id})
        consent_refused = (answers.get("A02", {}) or {}).get("choice") == "refuse" \
            if isinstance(answers.get("A02"), dict) else False
        if consent_refused:
            store.declare_consent_refused(ctx.conn, row["dorm_id"], row["member_id"])
            ctx.conn.execute(
                "DELETE FROM member_answer WHERE member_id = ?", (row["member_id"],))
            ctx.conn.execute("UPDATE dorm SET status = 'declined' WHERE dorm_id = ?",
                             (row["dorm_id"],))
        elif row["status"] == "submitted":
            ctx.conn.execute("UPDATE member SET status = 'active' WHERE member_id = ?",
                             (row["member_id"],))
        pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
        payload = _member_payload(ctx.conn, row)
    payload["saved"] = result["saved"]
    payload["pruned"] = result["pruned"]
    payload["consent_refused"] = consent_refused
    return payload


@route("POST", r"/api/me/submit")
def submit_me(ctx: Ctx) -> dict:
    row = ctx.require_member()
    with db.transaction(ctx.conn):
        try:
            result = store.submit_member(ctx.conn, row)
        except store.MultiValidationError as exc:
            raise ApiError(400, "required_missing", "还有必填项未完成", exc.as_dict())
        pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
        payload = _member_payload(ctx.conn, row)
    payload["submitted"] = result
    return payload


@route("POST", r"/api/me/withdraw")
def withdraw_me(ctx: Ctx) -> dict:
    row = ctx.require_member()
    with db.transaction(ctx.conn):
        result = store.withdraw_member(ctx.conn, row, actor_kind="member", purge=True)
        pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
    return {"withdrawn": result, "note": "个人原始答案已按隐私规则删除，宿舍汇总已重算"}


# ------------------------------------------------------------------ 公共信息

@route("GET", r"/api/dorm/public")
def get_public(ctx: Ctx) -> dict:
    row = ctx.require_member()
    state = store.public_answer_state(ctx.conn, row["dorm_id"])
    answered = len(state["answers"])
    return {
        "dorm_id": row["dorm_id"],
        "public_answers": state["answers"],
        "conflicts": state["conflicts"],
        "confirmations": state["confirmations"],
        "coverage": {"answered": answered, "total": len(PUBLIC_FIELDS)},
        "can_edit": bool(row["is_creator"]),
    }


@route("PUT", r"/api/dorm/public")
def put_public(ctx: Ctx) -> dict:
    row = ctx.require_creator()
    answers = ctx.body.get("answers")
    if not isinstance(answers, dict) or not answers:
        raise ApiError(400, "empty_answers", "answers 必须是非空对象")
    with db.transaction(ctx.conn):
        try:
            result = store.save_public_answers(ctx.conn, row["dorm_id"],
                                               row["member_id"], answers, is_creator=True)
        except store.MultiValidationError as exc:
            raise ApiError(400, "validation_failed", "部分公共答案未通过校验", exc.as_dict())
        except ValidationError as exc:
            raise ApiError(400, exc.code, exc.message, {"field_id": exc.field_id})
        pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
        state = store.public_answer_state(ctx.conn, row["dorm_id"])
    return {"saved": result["saved"], "state": state}


@route("POST", r"/api/dorm/public/checkin")
def checkin_public(ctx: Ctx) -> dict:
    row = ctx.require_member()
    field_id = ctx.body.get("field_id")
    decision = ctx.body.get("decision")
    proposed = ctx.body.get("proposed")
    with db.transaction(ctx.conn):
        try:
            result = store.confirm_public_field(ctx.conn, row["dorm_id"], row["member_id"],
                                                field_id, decision, proposed)
        except ValidationError as exc:
            raise ApiError(400, exc.code, exc.message, {"field_id": field_id})
        except LookupError as exc:
            raise ApiError(404, "not_found", str(exc))
        pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
        state = store.public_answer_state(ctx.conn, row["dorm_id"])
    return {"result": result, "state": state}


@route("POST", r"/api/dorm/join-code/rotate")
def rotate_code(ctx: Ctx) -> dict:
    row = ctx.require_creator()
    dorm = ctx.dorm(row["dorm_id"])
    if dorm["mode"] != "multi":
        raise ApiError(400, "not_multi", "单人模式没有填写码")
    with db.transaction(ctx.conn):
        result = store.rotate_join_code(ctx.conn, row["dorm_id"], row["member_id"])
    return result


@route("POST", r"/api/dorm/join-code/revoke")
def revoke_code(ctx: Ctx) -> dict:
    row = ctx.require_creator()
    with db.transaction(ctx.conn):
        store.revoke_join_code(ctx.conn, row["dorm_id"], row["member_id"])
    return {"revoked": True}


# ------------------------------------------------------------------ 汇总与图鉴

def _dorm_brief(conn, dorm_row) -> dict:
    return {
        "dorm_id": dorm_row["dorm_id"],
        "dorm_alias": dorm_row["dorm_alias"],
        "mode": dorm_row["mode"],
        "status": dorm_row["status"],
        "survey_version": dorm_row["survey_version"],
        "created_at": dorm_row["created_at"],
        "join_code_expires_at": dorm_row["join_code_expires_at"],
        "join_code_revoked": bool(dorm_row["join_code_revoked"]),
    }


@route("GET", r"/api/dorm/summary")
def get_summary(ctx: Ctx) -> dict:
    row = ctx.require_member()
    dorm = ctx.dorm(row["dorm_id"])
    answers_list = []
    members = store.dorm_members(ctx.conn, row["dorm_id"])
    for m in members:
        answers_list.append(store.load_answers(ctx.conn, m["member_id"]))
    public = store.load_public_answers(ctx.conn, row["dorm_id"])
    from .features import aggregate
    summary = aggregate(answers_list, public)
    masked = pipeline.mask_summary(summary)
    places = matching.dorm_atlas(ctx.conn, row["dorm_id"])
    return {
        "dorm": _dorm_brief(ctx.conn, dorm),
        "viewer": {"member_id": row["member_id"], "anon_code": row["anon_code"],
                   "is_creator": bool(row["is_creator"])},
        "completion": pipeline.dorm_completion(ctx.conn, row["dorm_id"]),
        "summary": masked,
        "features": pipeline.dorm_features(ctx.conn, row["dorm_id"]),
        "places": {"results": places["results"],
                   "status_counts": places["status_counts"]},
        "privacy": {
            "member_detail_masked": len(members) < config.MIN_MEMBERS_FOR_DETAIL,
            "min_members_for_detail": config.MIN_MEMBERS_FOR_DETAIL,
            "note": ("室友只能看到宿舍汇总；个人原始答案仅本人与授权管理员可见。"
                     if len(members) >= config.MIN_MEMBERS_FOR_DETAIL else
                     "成员少于 3 人，已隐藏成员比例与个体分布细节。"),
        },
    }


@route("GET", r"/api/me/atlas")
def get_my_atlas(ctx: Ctx) -> dict:
    row = ctx.require_member()
    return matching.member_atlas(ctx.conn, row)


@route("GET", r"/api/dorm/atlas")
def get_dorm_atlas(ctx: Ctx) -> dict:
    row = ctx.require_member()
    return matching.dorm_atlas_for_member(ctx.conn, row["dorm_id"], row)


@route("POST", r"/api/me/match")
def post_my_match(ctx: Ctx) -> dict:
    row = ctx.require_member()
    kind = ctx.body.get("kind")
    if kind not in ("species", "identity"):
        raise ApiError(400, "invalid_kind", "kind 必须是 species 或 identity")
    with db.transaction(ctx.conn):
        try:
            result = matching.set_manual(ctx.conn, row["member_id"], "member", kind,
                                         ctx.body.get("candidate_id"),
                                         ctx.body.get("action", "select"),
                                         actor=row["member_id"])
        except LookupError as exc:
            raise ApiError(404, "not_found", str(exc))
        except ValueError as exc:
            raise ApiError(400, "invalid_action", str(exc))
    return {"result": result,
            "atlas": matching.member_atlas(ctx.conn, row)}


@route("POST", r"/api/dorm/match")
def post_dorm_match(ctx: Ctx) -> dict:
    row = ctx.require_creator()
    with db.transaction(ctx.conn):
        try:
            result = matching.set_manual(ctx.conn, row["dorm_id"], "dorm", "place",
                                         ctx.body.get("candidate_id"),
                                         ctx.body.get("action", "select"),
                                         actor=row["member_id"])
        except LookupError as exc:
            raise ApiError(404, "not_found", str(exc))
        except ValueError as exc:
            raise ApiError(400, "invalid_action", str(exc))
    return {"result": result, "atlas": matching.dorm_atlas(ctx.conn, row["dorm_id"])}


# ------------------------------------------------------------------ 管理员

@route("GET", r"/api/admin/overview", admin=True)
def admin_overview(ctx: Ctx) -> dict:
    ctx.require_admin()
    dorms = ctx.conn.execute(
        "SELECT COUNT(*) AS n FROM dorm WHERE survey_version = ?",
        (SURVEY_VERSION,)).fetchone()["n"]
    members = ctx.conn.execute("SELECT COUNT(*) AS n FROM member").fetchone()["n"]
    submitted = ctx.conn.execute(
        "SELECT COUNT(*) AS n FROM member WHERE status = 'submitted'").fetchone()["n"]
    conflicts = ctx.conn.execute(
        "SELECT COUNT(*) AS n FROM public_conflict WHERE status = 'open'").fetchone()["n"]
    latest = latest_runs(ctx.conn)
    return {
        "survey_version": SURVEY_VERSION,
        "rule_version": RULE_VERSION,
        "n_dorms": dorms,
        "n_members": members,
        "n_submitted": submitted,
        "open_conflicts": conflicts,
        "clusters": {k: (None if v is None else {
            "run_id": v["run_id"], "status": v["status"], "k": v["k"],
            "n_samples": v["n_samples"], "created_at": v["created_at"],
            "metrics": v["metrics"]}) for k, v in latest.items()},
        "db_path": str(config.DB_PATH),
        "integrity": db.integrity_check(ctx.conn),
        "catalog_problems": validate_catalog(),
        "numpy": numpy_status(),
    }


@route("GET", r"/api/admin/dorms", admin=True)
def admin_dorms(ctx: Ctx) -> dict:
    ctx.require_admin()
    rows = ctx.conn.execute(
        "SELECT d.*, (SELECT COUNT(*) FROM member m WHERE m.dorm_id = d.dorm_id"
        " AND m.status != 'withdrawn') AS n_members,"
        " (SELECT COUNT(*) FROM public_conflict c WHERE c.dorm_id = d.dorm_id"
        " AND c.status = 'open') AS n_conflicts"
        " FROM dorm d WHERE d.survey_version = ? ORDER BY d.created_at DESC",
        (SURVEY_VERSION,)).fetchall()
    return {"dorms": [{
        "dorm_id": r["dorm_id"], "dorm_alias": r["dorm_alias"], "mode": r["mode"],
        "status": r["status"], "created_at": r["created_at"],
        "n_members": r["n_members"], "n_conflicts": r["n_conflicts"],
        "join_code_expires_at": r["join_code_expires_at"],
    } for r in rows]}


@route("GET", r"/api/admin/dorm/(?P<dorm_id>[A-Za-z0-9\-]+)", admin=True)
def admin_dorm(ctx: Ctx) -> dict:
    ctx.require_admin()
    dorm = ctx.dorm(ctx.params["dorm_id"])
    members = ctx.conn.execute(
        "SELECT member_id, anon_code, status, is_creator, created_at, submitted_at,"
        " withdrawn_at FROM member WHERE dorm_id = ? ORDER BY anon_code",
        (dorm["dorm_id"],)).fetchall()
    member_info = []
    for m in members:
        answers = store.load_answers(ctx.conn, m["member_id"])
        member_info.append({
            "member_id": m["member_id"], "anon_code": m["anon_code"],
            "status": m["status"], "is_creator": bool(m["is_creator"]),
            "created_at": m["created_at"], "submitted_at": m["submitted_at"],
            "withdrawn_at": m["withdrawn_at"], "n_answers": len(answers),
        })
    state = store.public_answer_state(ctx.conn, dorm["dorm_id"])
    return {
        "dorm": _dorm_brief(ctx.conn, dorm),
        "members": member_info,
        "public": state,
        "completion": pipeline.dorm_completion(ctx.conn, dorm["dorm_id"]),
        "features": pipeline.dorm_features(ctx.conn, dorm["dorm_id"]),
    }


@route("DELETE", r"/api/admin/member/(?P<member_id>[A-Za-z0-9\-]+)", admin=True)
def admin_delete_member(ctx: Ctx) -> dict:
    ctx.require_admin()
    with db.transaction(ctx.conn):
        try:
            result = store.delete_member_admin(ctx.conn, ctx.params["member_id"])
        except LookupError as exc:
            raise ApiError(404, "not_found", str(exc))
        row = ctx.conn.execute("SELECT dorm_id FROM member WHERE member_id = ?",
                               (ctx.params["member_id"],)).fetchone()
        if row:
            pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
    return {"deleted": result, "note": "个人答案已撤销，宿舍汇总与匹配已重算"}


@route("POST", r"/api/admin/conflict/(?P<conflict_id>[A-Za-z0-9\-]+)/resolve", admin=True)
def admin_resolve(ctx: Ctx) -> dict:
    ctx.require_admin()
    action = ctx.body.get("action")
    with db.transaction(ctx.conn):
        try:
            result = store.resolve_conflict(ctx.conn, ctx.params["conflict_id"],
                                            action, actor="admin",
                                            note=ctx.body.get("note"))
        except LookupError as exc:
            raise ApiError(404, "not_found", str(exc))
        except ValidationError as exc:
            raise ApiError(400, exc.code, exc.message)
        row = ctx.conn.execute(
            "SELECT dorm_id FROM public_conflict WHERE conflict_id = ?",
            (ctx.params["conflict_id"],)).fetchone()
        if row:
            pipeline.recompute_dorm(ctx.conn, row["dorm_id"])
    return {"result": result}


@route("GET", r"/api/admin/export/(?P<kind>[a-z_]+)", admin=True)
def admin_export(ctx: Ctx) -> dict:
    ctx.require_admin()
    kind = ctx.params["kind"]
    if kind not in export.EXPORTERS:
        raise ApiError(404, "unknown_export",
                       f"可用导出：{', '.join(sorted(export.EXPORTERS))}")
    fn, content_type, filename = export.EXPORTERS[kind]
    body = fn(ctx.conn)
    store.audit(ctx.conn, "admin", "admin", "export", kind, {})
    return {"__raw__": body, "__content_type__": content_type + "; charset=utf-8",
            "__filename__": filename}


@route("POST", r"/api/admin/cluster/run", admin=True)
def admin_cluster_run(ctx: Ctx) -> dict:
    ctx.require_admin()
    dataset = str(ctx.body.get("dataset") or "A").upper()
    if dataset not in ("A", "B"):
        raise ApiError(400, "invalid_dataset", "dataset 只能是 A 或 B")
    force = bool(ctx.body.get("force", False))
    with db.transaction(ctx.conn):
        result = run_dataset(ctx.conn, dataset, force=force)
    store.audit(ctx.conn, "admin", "admin", "cluster.run", result.get("run_id"),
                {"dataset": dataset, "status": result.get("status")})
    return result


@route("GET", r"/api/admin/cluster/runs", admin=True)
def admin_cluster_runs(ctx: Ctx) -> dict:
    ctx.require_admin()
    dataset = ctx.query.get("dataset")
    return {"runs": list_runs(ctx.conn, dataset),
            "latest": latest_runs(ctx.conn),
            "min_required": config.MIN_DORMS_FOR_CLUSTER}


@route("GET", r"/api/admin/cluster/preview", admin=True)
def admin_cluster_preview(ctx: Ctx) -> dict:
    ctx.require_admin()
    out = {}
    for name in ("A", "B"):
        try:
            out[name] = dataset_preview(ctx.conn, name)
        except Exception as exc:  # 预览不应 500
            out[name] = {"dataset": name, "error": str(exc)}
    return {"previews": out}


@route("POST", r"/api/admin/recompute", admin=True)
def admin_recompute(ctx: Ctx) -> dict:
    ctx.require_admin()
    dorm_id = ctx.body.get("dorm_id")
    with db.transaction(ctx.conn):
        if dorm_id:
            pipeline.recompute_dorm(ctx.conn, dorm_id)
            ids = [dorm_id]
        else:
            ids = [r["dorm_id"] for r in ctx.conn.execute(
                "SELECT dorm_id FROM dorm WHERE survey_version = ?",
                (SURVEY_VERSION,)).fetchall()]
            for did in ids:
                pipeline.recompute_dorm(ctx.conn, did)
    return {"recomputed": ids}


# ------------------------------------------------------------------ 分发

def dispatch(conn, method: str, path: str, query: dict | None = None,
             body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    path = path.rstrip("/") or "/"
    for m, regex, name, admin in ROUTES:
        if m != method:
            continue
        match = regex.match(path)
        if not match:
            continue
        handler = _HANDLERS[name]
        ctx = Ctx(conn, method, path, match.groupdict(), query or {}, body, headers)
        try:
            result = handler(ctx)
            if isinstance(result, dict) and "__raw__" in result:
                return 200, result
            return 200, {"ok": True, "data": result}
        except ApiError as exc:
            return exc.status, exc.payload()
        except ValidationError as exc:
            return 400, {"ok": False, "error": exc.as_dict()}
        except PermissionError as exc:
            return 403, {"ok": False, "error": {"error": "forbidden",
                                               "message": str(exc)}}
        except LookupError as exc:
            return 404, {"ok": False, "error": {"error": "not_found",
                                               "message": str(exc)}}
        except store.MultiValidationError as exc:
            return 400, {"ok": False, "error": exc.as_dict()}
    allowed = [m for m, regex, _n, _a in ROUTES if regex.match(path)]
    if allowed:
        return 405, {"ok": False, "error": {"error": "method_not_allowed",
                                           "message": f"请使用 {allowed[0]}"}}
    return 404, {"ok": False, "error": {"error": "not_found",
                                       "message": f"未知接口 {path}"}}


def parse_query(qs: str) -> dict:
    out = {}
    for k, v in parse_qs(qs, keep_blank_values=True).items():
        out[k] = v[0] if len(v) == 1 else v
    return out
