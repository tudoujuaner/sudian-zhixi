"""匹配结果持久化与查询。

自动结果 source=auto；用户手动选择 source=manual，绝不伪装成算法识别。
每次重算只清理自动结果，手动选择与用户拒绝标记保留。
"""

from __future__ import annotations

import json

from . import auth, db
from .rules import (
    CANDIDATE,
    INSUFFICIENT,
    MANUAL_IDENTITIES,
    MANUAL_ONLY,
    MATCHED,
    PLACES,
    PERSON_RULES,
    PLACE_RULES,
    RULE_VERSION,
    SPECIES,
    evaluate_all,
    identity_by_id,
    persistable,
    place_by_id,
    species_by_id,
)
from .rules.catalog import IDENTITIES
from .rules.evidence import DormView, MemberView
from .store import audit, load_answers, load_public_answers


def _insert_result(conn, subject_id: str, subject_type: str, res, now: str) -> None:
    conn.execute(
        "INSERT INTO match_result (match_id, subject_id, subject_type, candidate_id,"
        " candidate_kind, score, evidence_json, status, rule_ids_json, rule_version,"
        " source, selected, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'auto', 0, ?, ?)"
        " ON CONFLICT(subject_id, subject_type, candidate_kind, candidate_id) DO UPDATE SET"
        " score = excluded.score, evidence_json = excluded.evidence_json,"
        " status = excluded.status, rule_ids_json = excluded.rule_ids_json,"
        " rule_version = excluded.rule_version, updated_at = excluded.updated_at"
        " WHERE match_result.source = 'auto'",
        (auth.new_id("MR"), subject_id, subject_type, res.candidate_id,
         res.candidate_kind, res.score,
         json.dumps(res.evidence(), ensure_ascii=False), res.status,
         json.dumps([res.rule_id]), res.rule_version, now, now))


def recompute_member(conn, member_row, answers: dict | None = None) -> list:
    answers = answers if answers is not None else load_answers(conn, member_row["member_id"])
    view = MemberView(member_row["member_id"], member_row["anon_code"], answers,
                      member_row["status"])
    results = evaluate_all(PERSON_RULES, view)
    now = db.utcnow()
    # 清理旧的自动结果（保留 manual 选择）
    conn.execute(
        "DELETE FROM match_result WHERE subject_id = ? AND subject_type = 'member'"
        " AND source = 'auto'", (member_row["member_id"],))
    for res in persistable(results):
        _insert_result(conn, member_row["member_id"], "member", res, now)
    return results


def recompute_dorm(conn, dorm_id: str, members: list[MemberView] | None = None,
                   public: dict | None = None) -> list:
    public = public if public is not None else load_public_answers(conn, dorm_id)
    if members is None:
        rows = conn.execute(
            "SELECT * FROM member WHERE dorm_id = ? AND status != 'withdrawn'"
            " ORDER BY anon_code", (dorm_id,)).fetchall()
        members = [MemberView(r["member_id"], r["anon_code"], load_answers(conn, r["member_id"]),
                              r["status"]) for r in rows]
    view = DormView(dorm_id, members, public)
    results = evaluate_all(PLACE_RULES, view)
    now = db.utcnow()
    conn.execute(
        "DELETE FROM match_result WHERE subject_id = ? AND subject_type = 'dorm'"
        " AND source = 'auto'", (dorm_id,))
    for res in persistable(results):
        _insert_result(conn, dorm_id, "dorm", res, now)
    return results


def _rows(conn, subject_id: str, subject_type: str) -> list[db.sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM match_result WHERE subject_id = ? AND subject_type = ?"
        " ORDER BY selected DESC, score DESC, candidate_id",
        (subject_id, subject_type)).fetchall()


def _row_dict(row) -> dict:
    ev = json.loads(row["evidence_json"]) if row["evidence_json"] else {}
    return {
        "match_id": row["match_id"],
        "candidate_id": row["candidate_id"],
        "candidate_kind": row["candidate_kind"],
        "candidate_name": _candidate_name(row["candidate_kind"], row["candidate_id"]),
        "score": row["score"],
        "status": row["status"],
        "source": row["source"],
        "selected": bool(row["selected"]),
        "rule_ids": json.loads(row["rule_ids_json"] or "[]"),
        "rule_version": row["rule_version"],
        "evidence": ev,
        "explanation": ev.get("explanation") or "",
        "reason": ev.get("reason") or "",
        "manually_selected": bool(ev.get("manually_selected")),
        "optional": bool(ev.get("optional")),
        "requires_human_confirm": bool(ev.get("requires_human_confirm")),
        "updated_at": row["updated_at"],
    }


def _candidate_name(kind: str, cid: str) -> str:
    if kind == "species":
        s = species_by_id(cid)
        return s.name if s else cid
    if kind == "identity":
        s = identity_by_id(cid)
        return s.name if s else cid
    p = place_by_id(cid)
    return p.name if p else cid


def member_atlas(conn, member_row) -> dict:
    answers = load_answers(conn, member_row["member_id"])
    view = MemberView(member_row["member_id"], member_row["anon_code"], answers,
                      member_row["status"])
    live = evaluate_all(PERSON_RULES, view)
    stored = [_row_dict(r) for r in _rows(conn, member_row["member_id"], "member")]
    return {
        "member_id": member_row["member_id"],
        "anon_code": member_row["anon_code"],
        "dorm_id": member_row["dorm_id"],
        "rule_version": RULE_VERSION,
        "results": stored,
        "evaluation": [r.as_dict() for r in live],
        "status_counts": _counts(live),
        "manual_options": _manual_options(),
    }


def dorm_atlas(conn, dorm_id: str) -> dict:
    rows = conn.execute(
        "SELECT * FROM member WHERE dorm_id = ? AND status != 'withdrawn'"
        " ORDER BY anon_code", (dorm_id,)).fetchall()
    members = [MemberView(r["member_id"], r["anon_code"], load_answers(conn, r["member_id"]),
                          r["status"]) for r in rows]
    public = load_public_answers(conn, dorm_id)
    live = evaluate_all(PLACE_RULES, DormView(dorm_id, members, public))
    stored = [_row_dict(r) for r in _rows(conn, dorm_id, "dorm")]
    manual_only_ids = {r.candidate_id for r in PLACE_RULES if r.mode == "manual_only"}
    rule_by_place = {r.candidate_id: r for r in PLACE_RULES}
    return {
        "dorm_id": dorm_id,
        "rule_version": RULE_VERSION,
        "n_members": len(members),
        "results": stored,
        "evaluation": [r.as_dict() for r in live],
        "status_counts": _counts(live),
        "manual_options": [{"candidate_id": p.id, "candidate_name": p.name,
                            "optional": p.optional,
                            "manual_only": p.id in manual_only_ids,
                            "requires_human_confirm": p.requires_human_confirm,
                            "note": (rule_by_place[p.id].notes if p.id in rule_by_place else "")}
                           for p in PLACES],
    }


def _counts(results) -> dict:
    out = {"matched": 0, "candidate": 0, "manual_only": 0, "insufficient_evidence": 0}
    for r in results:
        out[r.status] = out.get(r.status, 0) + 1
    return out


def _manual_options() -> dict:
    return {
        "species": [{"candidate_id": s.id, "candidate_name": s.name, "auto": s.auto}
                    for s in SPECIES],
        "identity": [{"candidate_id": s.id, "candidate_name": s.name, "auto": s.auto}
                     for s in (*IDENTITIES, *MANUAL_IDENTITIES)],
    }


def set_manual(conn, subject_id: str, subject_type: str, kind: str,
               candidate_id: str, action: str, actor: str | None = None) -> dict:
    if subject_type == "member":
        if kind == "species" and species_by_id(candidate_id) is None:
            raise LookupError("未知的物种候选")
        if kind == "identity" and identity_by_id(candidate_id) is None:
            raise LookupError("未知的身份候选")
    else:
        if kind != "place" or place_by_id(candidate_id) is None:
            raise LookupError("未知的地点候选")
    if action not in ("select", "confirm", "clear", "reject"):
        raise ValueError("action 必须是 select/confirm/clear/reject")

    now = db.utcnow()
    existing = conn.execute(
        "SELECT * FROM match_result WHERE subject_id = ? AND subject_type = ?"
        " AND candidate_kind = ? AND candidate_id = ?",
        (subject_id, subject_type, kind, candidate_id)).fetchone()

    if action == "clear":
        conn.execute(
            "UPDATE match_result SET selected = 0, updated_at = ?"
            " WHERE subject_id = ? AND subject_type = ? AND candidate_kind = ?",
            (now, subject_id, subject_type, kind))
        audit(conn, "member", actor, "match.clear", subject_id,
              {"kind": kind, "candidate": candidate_id})
        return {"cleared": True}

    if action == "reject":
        if existing is None:
            raise LookupError("该候选尚无记录，无法拒绝")
        ev = json.loads(existing["evidence_json"] or "{}")
        ev["rejected_by_user"] = True
        ev["rejected_at"] = now
        conn.execute(
            "UPDATE match_result SET selected = 0, evidence_json = ?, updated_at = ?"
            " WHERE match_id = ?",
            (json.dumps(ev, ensure_ascii=False), now, existing["match_id"]))
        audit(conn, "member", actor, "match.reject", subject_id,
              {"kind": kind, "candidate": candidate_id})
        return {"rejected": True}

    # select / confirm：用户主动选择，source 必须标记为 manual
    if existing is None:
        ev = {
            "rule_id": None,
            "rule_version": RULE_VERSION,
            "candidate_kind": kind,
            "candidate_id": candidate_id,
            "score": 0,
            "status": MANUAL_ONLY,
            "dimensions": [],
            "groups": [],
            "reason": "用户手动选择（source=manual），非算法识别",
            "notes": "手动选择结果不参与自动匹配证据",
        }
        conn.execute(
            "INSERT INTO match_result (match_id, subject_id, subject_type, candidate_id,"
            " candidate_kind, score, evidence_json, status, rule_ids_json, rule_version,"
            " source, selected, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 0, ?, 'manual_only', '[]', ?, 'manual', 1, ?, ?)",
            (auth.new_id("MR"), subject_id, subject_type, candidate_id, kind,
             json.dumps(ev, ensure_ascii=False), RULE_VERSION, now, now))
    else:
        ev = json.loads(existing["evidence_json"] or "{}")
        ev["manually_selected"] = True
        ev["manually_selected_at"] = now
        # 保留规则原始证据，仅追加“这是用户选择”的标记
        conn.execute(
            "UPDATE match_result SET selected = 1, source = 'manual',"
            " evidence_json = ?, updated_at = ? WHERE match_id = ?",
            (json.dumps(ev, ensure_ascii=False), now, existing["match_id"]))

    conn.execute(
        "UPDATE match_result SET selected = 0 WHERE subject_id = ? AND subject_type = ?"
        " AND candidate_kind = ? AND candidate_id != ?",
        (subject_id, subject_type, kind, candidate_id))
    audit(conn, "member", actor, "match.select", subject_id,
          {"kind": kind, "candidate": candidate_id})
    return {"selected": candidate_id, "kind": kind}


def dorm_atlas_for_member(conn, dorm_id: str, member_row) -> dict:
    """宿舍图鉴页：地点结果 + 只属于本人的角色结果（不暴露室友个人匹配）。"""
    places = dorm_atlas(conn, dorm_id)
    own = member_atlas(conn, member_row)
    return {
        "dorm": {k: v for k, v in places.items() if k != "own"},
        "own": {
            "member_id": own["member_id"], "anon_code": own["anon_code"],
            "results": own["results"], "status_counts": own["status_counts"],
            "manual_options": own["manual_options"],
        },
    }


def get_status(conn, subject_id: str, subject_type: str) -> dict:
    rows = _rows(conn, subject_id, subject_type)
    return {"results": [_row_dict(r) for r in rows],
            "status_counts": _counts_rows(rows)}


def _counts_rows(rows) -> dict:
    out = {"matched": 0, "candidate": 0, "manual_only": 0, "insufficient_evidence": 0}
    for r in rows:
        out[r["status"]] = out.get(r["status"], 0) + 1
    return out


def clear_all(conn, subject_id: str, subject_type: str) -> None:
    conn.execute("DELETE FROM match_result WHERE subject_id = ? AND subject_type = ?",
                 (subject_id, subject_type))
