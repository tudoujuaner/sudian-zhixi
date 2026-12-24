"""重算管线：任何答案/公共信息/成员状态变化后调用。

顺序：宿舍汇总 -> 派生特征落库 -> 地点匹配重算 -> 每个成员的人物匹配重算。
派生特征只写 derived_dorm_feature，不覆盖任何原始答案。
"""

from __future__ import annotations

import json

from . import config, db, features, matching
from .rules.evidence import MemberView
from .store import load_answers, load_public_answers


def _member_rows(conn, dorm_id: str):
    return conn.execute(
        "SELECT * FROM member WHERE dorm_id = ? AND status != 'withdrawn'"
        " ORDER BY anon_code", (dorm_id,)).fetchall()


def recompute_dorm(conn, dorm_id: str) -> dict:
    rows = _member_rows(conn, dorm_id)
    answers_list = [load_answers(conn, r["member_id"]) for r in rows]
    statuses = [r["status"] for r in rows]
    public = load_public_answers(conn, dorm_id)

    summary = features.aggregate(answers_list, public)
    summary["generated_at"] = db.utcnow()

    feats = features.build_dorm_features(answers_list, public, statuses)

    now = db.utcnow()
    conn.execute("DELETE FROM derived_dorm_feature WHERE dorm_id = ?", (dorm_id,))
    for fid, item in feats.items():
        meta = item["meta"]
        conn.execute(
            "INSERT INTO derived_dorm_feature (dorm_id, feature_id, value_num, value_json,"
            " method, formula, source_fields, version, n_valid, computed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (dorm_id, fid, item["value"],
             json.dumps(item["extra"], ensure_ascii=False) if item["extra"] else None,
             meta["method"], meta["formula"], meta["source_fields"],
             meta["version"], item["n_valid"], now))

    views = [MemberView(r["member_id"], r["anon_code"], a, r["status"])
             for r, a in zip(rows, answers_list)]
    matching.recompute_dorm(conn, dorm_id, members=views, public=public)
    for r, a in zip(rows, answers_list):
        matching.recompute_member(conn, r, answers=a)

    conn.execute("UPDATE dorm SET updated_at = ? WHERE dorm_id = ?", (now, dorm_id))
    return summary


def dorm_features(conn, dorm_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM derived_dorm_feature WHERE dorm_id = ? ORDER BY feature_id",
        (dorm_id,)).fetchall()
    return [{
        "feature_id": r["feature_id"],
        "value": r["value_num"],
        "extra": json.loads(r["value_json"]) if r["value_json"] else None,
        "method": r["method"],
        "formula": r["formula"],
        "source_fields": r["source_fields"],
        "version": r["version"],
        "n_valid": r["n_valid"],
        "computed_at": r["computed_at"],
    } for r in rows]


def feature_map(conn, dorm_id: str) -> dict[str, float | None]:
    return {r["feature_id"]: r["value"]
            for r in conn.execute(
                "SELECT feature_id, value_num FROM derived_dorm_feature WHERE dorm_id = ?",
                (dorm_id,)).fetchall()}


def mask_summary(summary: dict) -> dict:
    """少于 3 名成员时隐藏可反推个人的细分结果。"""
    n = summary.get("n_members", 0)
    if n >= config.MIN_MEMBERS_FOR_DETAIL:
        return summary
    masked = json.loads(json.dumps(summary, ensure_ascii=False))
    for entry in masked.get("member_aggregates", {}).values():
        if not isinstance(entry, dict):
            continue
        if "distribution" in entry:
            entry["distribution"] = {"masked": True}
        if "ratios" in entry:
            entry["ratios"] = {"masked": True}
        for key in ("min", "max", "iqr"):
            entry.pop(key, None)
        entry["privacy_masked"] = True
    for row in masked.get("activity_matrix", {}).get("per_activity", {}).values():
        if isinstance(row, dict) and "distribution" in row:
            row["distribution"] = {"masked": True}
    masked["activity_matrix"]["participation"] = {"masked": True}
    masked["privacy_masked"] = True
    masked.setdefault("warnings", []).append("成员数少于 3 人，已隐藏成员比例与个体分布细节。")
    return masked


def dorm_completion(conn, dorm_id: str) -> dict:
    from .survey import SURVEY, required_missing
    rows = _member_rows(conn, dorm_id)
    members = []
    for r in rows:
        answers = load_answers(conn, r["member_id"])
        missing = SURVEY.missing_required(answers)
        members.append({
            "member_id": r["member_id"],
            "anon_code": r["anon_code"],
            "status": r["status"],
            "is_creator": bool(r["is_creator"]),
            "answered_fields": len(answers),
            "missing_required": missing,
            "complete": not missing,
        })
    # 公共信息必须按“当前跳题路径”判断必填：
    # P08 未填时，P09/P10 并不适用，不能算作缺失。
    public = load_public_answers(conn, dorm_id)
    public_missing = required_missing(SURVEY.fields_p, public, SURVEY.by_id)
    return {
        "members": members,
        "n_members": len(members),
        "n_submitted": sum(1 for m in members if m["status"] == "submitted"),
        "public_missing_required": public_missing,
        "public_complete": not public_missing,
    }
