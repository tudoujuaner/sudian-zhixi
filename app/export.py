"""导出：匿名原始答案、派生特征、匹配结果、实验日志。

所有导出只使用匿名的 dorm_id / member_id / anon_code，不含令牌、填写码或
任何可识别个人的信息。

自由文本（M40）单独处理：标准答案导出与完整数据包都**不含原文**；
确需文本时使用 text_notes 导出，并在导出时强制脱敏（见 app/privacy.py）。
"""

from __future__ import annotations

import csv
import io
import json

from . import config, db, pipeline
from .privacy import FREE_TEXT_FIELDS, REDACTION_NOTE, redact_pii

_FREE_TEXT_SQL = "(" + ",".join(f"'{fid}'" for fid in sorted(FREE_TEXT_FIELDS)) + ")"


def _csv(rows: list[dict], fields: list[str]) -> str:
    buf = io.StringIO()
    buf.write("\ufeff")  # Excel 友好
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue()


def export_answers(conn) -> str:
    # 自由文本字段被排除：原文可能包含姓名、手机号、门牌号。
    rows = conn.execute(
        "SELECT m.dorm_id, m.member_id, m.anon_code, m.status AS member_status,"
        " a.field_id, a.answer_status, a.choice_code, a.value_json, a.updated_at"
        " FROM member_answer a JOIN member m ON m.member_id = a.member_id"
        " JOIN dorm d ON d.dorm_id = m.dorm_id"
        " WHERE d.survey_version = ? AND a.field_id NOT IN " + _FREE_TEXT_SQL +
        " ORDER BY m.dorm_id, m.anon_code, a.field_id", (config.SURVEY_VERSION,)).fetchall()
    out = []
    for r in rows:
        out.append({
            "dorm_id": r["dorm_id"],
            "member_id": r["member_id"],
            "anon_code": r["anon_code"],
            "member_status": r["member_status"],
            "field_id": r["field_id"],
            "answer_status": r["answer_status"],
            "choice_code": r["choice_code"],
            "value_json": r["value_json"],
            "updated_at": r["updated_at"],
        })
    return _csv(out, ["dorm_id", "member_id", "anon_code", "member_status", "field_id",
                      "answer_status", "choice_code", "value_json", "updated_at"])


def export_public_answers(conn) -> str:
    rows = conn.execute(
        "SELECT p.dorm_id, p.field_id, p.answer_status, p.choice_code, p.value_json,"
        " p.verified_status, p.source_member_id, p.updated_at"
        " FROM dorm_public_answer p JOIN dorm d ON d.dorm_id = p.dorm_id"
        " WHERE d.survey_version = ? ORDER BY p.dorm_id, p.field_id",
        (config.SURVEY_VERSION,)).fetchall()
    out = [dict(r) for r in rows]
    # source_member_id 是内部匿名 ID，可导出；不包含令牌
    return _csv(out, ["dorm_id", "field_id", "answer_status", "choice_code", "value_json",
                      "verified_status", "source_member_id", "updated_at"])


def export_derived(conn) -> str:
    rows = conn.execute(
        "SELECT dorm_id, feature_id, value_num, value_json, method, formula,"
        " source_fields, version, n_valid, computed_at"
        " FROM derived_dorm_feature ORDER BY dorm_id, feature_id").fetchall()
    return _csv([dict(r) for r in rows],
                ["dorm_id", "feature_id", "value_num", "value_json", "method", "formula",
                 "source_fields", "version", "n_valid", "computed_at"])


def export_matches(conn) -> str:
    rows = conn.execute(
        "SELECT subject_id, subject_type, candidate_kind, candidate_id, score, status,"
        " source, selected, rule_ids_json, rule_version, evidence_json, updated_at"
        " FROM match_result ORDER BY subject_type, subject_id, candidate_kind").fetchall()
    return _csv([dict(r) for r in rows],
                ["subject_id", "subject_type", "candidate_kind", "candidate_id", "score",
                 "status", "source", "selected", "rule_ids_json", "rule_version",
                 "evidence_json", "updated_at"])


def export_cluster_runs(conn) -> str:
    rows = conn.execute(
        "SELECT run_id, dataset_name, dataset_version, scaler, k, seed, n_samples,"
        " n_features, status, notes, metrics_json, stability_json, created_at, finished_at"
        " FROM cluster_run ORDER BY created_at").fetchall()
    return _csv([dict(r) for r in rows],
                ["run_id", "dataset_name", "dataset_version", "scaler", "k", "seed",
                 "n_samples", "n_features", "status", "notes", "metrics_json",
                 "stability_json", "created_at", "finished_at"])


def export_text_notes(conn) -> str:
    """自由文本专用导出：强制脱敏，并附提示行。

    这不是“匿名原始答案”的一部分；标准导出不包含 M40 原文。
    """
    rows = conn.execute(
        "SELECT m.dorm_id, m.member_id, m.anon_code, a.value_json, a.updated_at"
        " FROM member_answer a JOIN member m ON m.member_id = a.member_id"
        " JOIN dorm d ON d.dorm_id = m.dorm_id"
        " WHERE d.survey_version = ? AND a.field_id IN " + _FREE_TEXT_SQL +
        " AND a.answer_status = 'ANSWERED'"
        " ORDER BY m.dorm_id, m.anon_code", (config.SURVEY_VERSION,)).fetchall()
    out = []
    for r in rows:
        try:
            raw = json.loads(r["value_json"]) if r["value_json"] else ""
        except json.JSONDecodeError:
            raw = str(r["value_json"] or "")
        redacted, counts = redact_pii(raw)
        out.append({
            "dorm_id": r["dorm_id"],
            "member_id": r["member_id"],
            "anon_code": r["anon_code"],
            "text_redacted": redacted,
            "redactions": ";".join(f"{k}:{v}" for k, v in counts.items()),
            "note": REDACTION_NOTE,
            "updated_at": r["updated_at"],
        })
    return _csv(out, ["dorm_id", "member_id", "anon_code", "text_redacted",
                      "redactions", "note", "updated_at"])


def export_bundle(conn) -> dict:
    """完整匿名数据包（JSON），用于研究归档。"""
    dorms = [dict(r) for r in conn.execute(
        "SELECT dorm_id, dorm_alias, survey_version, mode, status, created_at"
        " FROM dorm WHERE survey_version = ? ORDER BY dorm_id",
        (config.SURVEY_VERSION,)).fetchall()]
    members = [dict(r) for r in conn.execute(
        "SELECT member_id, dorm_id, anon_code, status, is_creator, created_at,"
        " submitted_at, withdrawn_at FROM member ORDER BY dorm_id, anon_code").fetchall()]
    answers = [dict(r) for r in conn.execute(
        "SELECT member_id, field_id, value_json, answer_status, choice_code, updated_at"
        " FROM member_answer WHERE field_id NOT IN " + _FREE_TEXT_SQL +
        " ORDER BY member_id, field_id").fetchall()]
    return {
        "generated_at": db.utcnow(),
        "survey_version": config.SURVEY_VERSION,
        "feature_version": config.FEATURE_VERSION,
        "cluster_version": config.CLUSTER_VERSION,
        "rule_version": config.RULE_VERSION,
        "dorms": dorms,
        "members": members,
        "member_answers": answers,
        "public_answers": json.loads(export_public_answers_json(conn)),
        "derived_features": json.loads(export_derived_json(conn)),
        "matches": json.loads(export_matches_json(conn)),
        "cluster_runs": json.loads(export_cluster_json(conn)),
        "notes": [
            "所有 ID 均为匿名生成；不包含姓名、学号、手机号、门牌号。",
            "P08 电量缺失不做插补；P22 缴费次数未换算为电量。",
            "Dataset A 与 Dataset B 必须分别报告，不得混称同一模型。",
            "自由文本 M40 不进入本数据包；如确需文本，请使用 text_notes 导出（已强制脱敏）。",
        ],
    }


def export_public_answers_json(conn) -> str:
    rows = conn.execute(
        "SELECT dorm_id, field_id, answer_status, choice_code, value_json,"
        " verified_status, source_member_id, updated_at FROM dorm_public_answer"
        " ORDER BY dorm_id, field_id").fetchall()
    return json.dumps([dict(r) for r in rows], ensure_ascii=False)


def export_derived_json(conn) -> str:
    rows = conn.execute(
        "SELECT dorm_id, feature_id, value_num, value_json, method, formula,"
        " source_fields, version, n_valid, computed_at FROM derived_dorm_feature"
        " ORDER BY dorm_id, feature_id").fetchall()
    return json.dumps([dict(r) for r in rows], ensure_ascii=False)


def export_matches_json(conn) -> str:
    rows = conn.execute(
        "SELECT match_id, subject_id, subject_type, candidate_kind, candidate_id, score,"
        " status, source, selected, rule_ids_json, rule_version, evidence_json, updated_at"
        " FROM match_result ORDER BY subject_type, subject_id").fetchall()
    return json.dumps([dict(r) for r in rows], ensure_ascii=False)


def export_cluster_json(conn) -> str:
    rows = conn.execute(
        "SELECT run_id, dataset_name, dataset_version, feature_set_json, scaler, k, seed,"
        " n_samples, n_features, metrics_json, stability_json, status, notes, created_at,"
        " finished_at FROM cluster_run ORDER BY created_at").fetchall()
    return json.dumps([dict(r) for r in rows], ensure_ascii=False)


EXPORTERS = {
    "answers": (export_answers, "text/csv", "member_answers.csv"),
    "public_answers": (export_public_answers, "text/csv", "dorm_public_answers.csv"),
    "derived": (export_derived, "text/csv", "derived_dorm_features.csv"),
    "matches": (export_matches, "text/csv", "match_results.csv"),
    "clusters": (export_cluster_runs, "text/csv", "cluster_runs.csv"),
    "text_notes": (export_text_notes, "text/csv", "free_text_redacted.csv"),
    "bundle": (lambda conn: json.dumps(export_bundle(conn), ensure_ascii=False, indent=2),
               "application/json", "sudanzhixi_bundle.json"),
}
