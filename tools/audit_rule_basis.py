"""匹配依据审计（只读）。

遍历所有人物/地点规则，导出：
  * 原型定义、证据组、字段、直接/辅助、是否必需、排除条件、阈值（源码摘录）
  * 规则模式与候选池模式是否一致
  * 字段是否存在于问卷、组内/组间字段重叠
  * 规则是否有测试覆盖
  * 在演示库和正式库上的匹配状态、各证据组命中率、每名成员/每间宿舍的命中结果

不修改任何代码、问卷、数据库或配置；只写出 reports/logs/rule_basis_audit.json。
"""

from __future__ import annotations

import inspect
import io
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import store  # noqa: E402
from app.rules import (  # noqa: E402
    ALL_RULES,
    PERSON_RULES,
    PLACE_RULES,
    build_dorm_view,
    build_member_view,
    evaluate_all,
)
from app.rules.catalog import (  # noqa: E402
    IDENTITIES,
    MANUAL_IDENTITIES,
    PLACES,
    SPECIES,
)
from app.survey import SURVEY  # noqa: E402

# 交接包 V2.0 规则表中明确列出的“可使用证据”题目（未列出的回答字段视为实现扩展）。
# 身份证没有具体题号时用 None 表示“交接包只给了定性描述，未列题号”。
SPEC_FIELDS: dict[str, set[str] | None] = {
    "PS-NIUMA-01": {"M32", "M21"},
    "PS-WOL-01": {"M33"},
    "PS-SNA-01": {"M30"},
    "PS-SPI-01": {"M37"},
    "PS-RAT-01": {"M34"},
    "PS-HAM-01": {"M35", "M26"},
    "PS-RAB-01": {"M29"},
    "PS-MON-01": {"M31"},
    "PS-PEN-01": {"M27", "M33"},
    "PS-SHE-01": {"M33", "M27"},
    "PS-DOG-01": {"M33", "M27"},
    "PS-BEA-01": {"M21", "M22"},
    "PS-TOR-01": set(),
    "PS-BAT-01": {"M08", "M09", "M10", "M11", "M39"},
    "PS-PIG-01": {"M06", "M21"},
    "PS-DUC-01": {"M21", "M22"},
    "PS-FRO-01": {"M22", "M29"},
    "PS-CAT-01": {"M28", "M22"},
    "PS-ROA-01": {"M21", "M22"},
    "PS-NL-01": set(),
    "PS-NF-01": set(),
    "ID-VAM-01": {"M08", "M09", "M10", "M11", "M39"},
    "ID-MAG-01": set(),
    "ID-CUL-01": set(),
    "ID-LAN-01": {"M33"},
    "ID-GUA-01": {"M33"},
    "ID-SEC-01": {"M33"},
    "ID-TRI-01": set(),
    "ID-EMP-01": set(),
    "ID-RET-01": set(),
    "ID-SLA-01": set(),
    "ID-GOO-01": None,  # 交接包只描述“任务与休闲切换”，未列具体题号
    "ID-LEF-01": set(),
    "ID-CON-01": set(),
    "ID-REL-01": set(),
    "ID-SIN-01": {"M21"},
    "ID-MONK-01": {"M23", "M25"},
    "ID-OPE-01": set(),
    "PL-HUANGONG-01": {"P13", "P14", "P18"},
    "PL-WANGFU-01": None,
    "PL-DAGUANYUAN-01": {"P14", "P18", "M22"},
    "PL-YUSHANFANG-01": {"M06", "M21"},
    "PL-SIMIAO-01": None,  # 交接包只描述“安静+安静活动”，未列题号
    "PL-SHUILIAN-01": {"P05", "M21"},
    "PL-ZAOTANG-01": None,  # 交接包说明与水帘洞共享证据，未单独列题号
    "PL-PANSIDONG-01": {"M37", "P11"},
    "PL-SHANZHAI-01": {"M33"},
    "PL-XIANMEN-01": None,
    "PL-GUBAO-01": None,  # 交接包只描述“夜间行为比例”，未列题号
    "PL-MOFAXUEYUAN-01": None,
    "PL-GOUXIONGLING-01": None,  # 交接包只描述“休息场景”，未列题号
    "PL-QINGQINGCAOYUAN-01": None,  # 交接包只描述“共同活动”，未列题号
    "PL-WANGBA-01": {"M38"},
    "PL-DIANJINGFANG-01": {"M21", "M38"},
    "PL-DIANWANCHENG-01": None,  # 交接包未列题号
    "PL-KTV-01": {"M21"},
    "PL-BIANLIDIAN-01": {"M36"},
    "PL-SAIBOHUISHOUZHAN-01": {"P12", "M03", "M26"},
    "PL-ZHUJUAN-01": {"P15", "P16"},
    "PL-LAJIDUI-01": {"P16"},
    "PL-LENGGONG-01": None,
    "PL-DIXIAWANG-01": None,
}


def compact_source(fn) -> str:
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return ""
    return re.sub(r"\s+", " ", src).strip()


def catalog_mode(rule) -> str:
    if rule.candidate_kind == "species":
        s = next((x for x in SPECIES if x.id == rule.candidate_id), None)
        return s.auto if s else "missing"
    if rule.candidate_kind == "identity":
        s = next((x for x in (*IDENTITIES, *MANUAL_IDENTITIES) if x.id == rule.candidate_id), None)
        return s.auto if s else "missing"
    p = next((x for x in PLACES if x.id == rule.candidate_id), None)
    if not p:
        return "missing"
    if p.requires_human_confirm:
        return "requires_human_confirm"
    return "manual_only" if rule.mode == "manual_only" else "auto"


def rule_metadata(rule, test_text: str) -> dict:
    group_fields = [set(g.fields) for g in rule.groups]
    all_fields = sorted(set().union(*group_fields)) if group_fields else []
    exclusion_fields = sorted({f for ex in rule.exclusions for f in ex.fields})
    overlaps = []
    for i in range(len(rule.groups)):
        for j in range(i + 1, len(rule.groups)):
            shared = group_fields[i] & group_fields[j]
            if shared:
                overlaps.append({"groups": [rule.groups[i].name, rule.groups[j].name],
                                 "fields": sorted(shared)})
    groups_out = []
    for g in rule.groups:
        groups_out.append({
            "name": g.name,
            "dimension": g.dimension,
            "direct": g.direct,
            "fields": list(g.fields),
            "min_members": g.min_members,
            "required": g.name in rule.required_groups,
            "check_source": compact_source(g.check)[:900],
            "fields_exist": all(f in SURVEY.by_id for f in g.fields),
        })
    exclusions_out = []
    for ex in rule.exclusions:
        exclusions_out.append({
            "name": ex.name,
            "dimension": ex.dimension,
            "direct": ex.direct,
            "fields": list(ex.fields),
            "min_members": ex.min_members,
            "check_source": compact_source(ex.check)[:600],
        })
    spec = SPEC_FIELDS.get(rule.rule_id, "UNKNOWN")
    spec_fields = None if spec in (None, "UNKNOWN") else set(spec)
    spec_missing = sorted(spec_fields - set(all_fields)) if spec_fields is not None else []
    spec_extra = sorted(set(all_fields) - spec_fields) if spec_fields is not None else []
    cm = catalog_mode(rule)
    mismatch = False
    if rule.candidate_kind in ("species", "identity"):
        # 候选池的 auto 字段与规则实际 mode 必须一致；差异会让界面/清单与引擎口径不一致
        mismatch = cm != rule.mode
    return {
        "rule_id": rule.rule_id,
        "candidate_kind": rule.candidate_kind,
        "candidate_id": rule.candidate_id,
        "candidate_name": rule.candidate_name,
        "mode": rule.mode,
        "catalog_mode": cm,
        "catalog_rule_mode_mismatch": mismatch,
        "optional": rule.optional,
        "requires_human_confirm": rule.requires_human_confirm,
        "required_groups": list(rule.required_groups),
        "groups": groups_out,
        "exclusions": exclusions_out,
        "all_fields": all_fields,
        "exclusion_fields": exclusion_fields,
        "group_field_overlaps": overlaps,
        "fields_exist": all(f in SURVEY.by_id for f in (*all_fields, *exclusion_fields)),
        "field_shared_with_exclusion": sorted(set(all_fields) & set(exclusion_fields)),
        "spec_fields": sorted(spec_fields) if spec_fields is not None else None,
        "spec_fields_status": ("unknown" if spec == "UNKNOWN" else
                               ("not_in_spec" if spec is None else
                                ("missing_from_code" if spec_missing else
                                 ("extra_fields" if spec_extra else "match")))),
        "spec_missing_fields": spec_missing,
        "spec_extra_fields": spec_extra,
        "has_direct_group": any(g.direct for g in rule.groups),
        "required_has_direct": any(g.direct for g in rule.groups
                                   if g.name in rule.required_groups),
        "threshold_provenance": ("D-暂定设计值（无文献/数据/专家验证）"
                                 if rule.mode != "manual_only" else "—（仅手动，无自动阈值）"),
        "notes": rule.notes,
        "explanation": rule.explanation,
        "has_rule_id_test": rule.rule_id in test_text,
        "has_name_test": rule.candidate_name in test_text,
    }


def read_only_connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def evaluate_db(path: Path) -> dict:
    conn = read_only_connect(path)
    try:
        dorms = conn.execute("SELECT * FROM dorm ORDER BY created_at").fetchall()
        rule_stats = defaultdict(lambda: {"matched": 0, "candidate": 0, "manual_only": 0,
                                          "insufficient_evidence": 0})
        group_hits = defaultdict(lambda: defaultdict(int))
        rule_subject_counts = defaultdict(int)
        member_multi = []
        dorm_multi = []
        per_dorm = []
        members_total = 0
        for dorm in dorms:
            rows = conn.execute(
                "SELECT * FROM member WHERE dorm_id = ? AND status != 'withdrawn'"
                " ORDER BY anon_code", (dorm["dorm_id"],)).fetchall()
            members = [build_member_view(r, store.load_answers(conn, r["member_id"]))
                       for r in rows]
            members_total += len(members)
            public = store.load_public_answers(conn, dorm["dorm_id"])
            public_count = len(public)
            dorm_results = evaluate_all(PLACE_RULES, build_dorm_view(
                dorm["dorm_id"], members, public))
            for res in dorm_results:
                rule_stats[res.rule_id][res.status] += 1
                for g in res.groups:
                    if g["satisfied"]:
                        group_hits[res.rule_id][g["group"]] += 1
                rule_subject_counts[res.rule_id] += 1
            matched = [r.candidate_name for r in dorm_results if r.status == "matched"]
            cands = [r.candidate_name for r in dorm_results if r.status == "candidate"]
            dorm_multi.append({"dorm_id": dorm["dorm_id"], "alias": dorm["dorm_alias"],
                               "matched": matched, "candidate": cands,
                               "n_members": len(members), "public_answers": public_count})
            per_dorm.append({
                "dorm_id": dorm["dorm_id"], "alias": dorm["dorm_alias"],
                "n_members": len(members), "public_answers": public_count,
                "place_status_counts": dict(Counter(r.status for r in dorm_results)),
                "place_matched": matched,
                "place_candidate": cands,
            })
            for r, mview in zip(rows, members):
                results = evaluate_all(PERSON_RULES, mview)
                for res in results:
                    rule_stats[res.rule_id][res.status] += 1
                    for g in res.groups:
                        if g["satisfied"]:
                            group_hits[res.rule_id][g["group"]] += 1
                    rule_subject_counts[res.rule_id] += 1
                mmatched = [x.candidate_name for x in results if x.status == "matched"]
                mcands = [x.candidate_name for x in results if x.status == "candidate"]
                member_multi.append({"anon": r["anon_code"], "status": r["status"],
                                     "dorm_alias": dorm["dorm_alias"],
                                     "matched": mmatched,
                                     "candidate_count": len(mcands),
                                     "matched_count": len(mmatched)})
        submitted_members = [m for m in member_multi if m["status"] == "submitted"]
        submitted_dorms = [d for d in dorm_multi if d["public_answers"] > 0]
        return {
            "db": str(path),
            "dorms": len(dorms),
            "members": members_total,
            "submitted_member_count": len(submitted_members),
            "active_member_count": sum(1 for m in member_multi if m["status"] == "active"),
            "submitted_dorm_count": len(submitted_dorms),
            "rule_stats": {k: dict(v) for k, v in rule_stats.items()},
            "group_hits": {k: dict(v) for k, v in group_hits.items()},
            "per_dorm": per_dorm,
            "member_matches": member_multi,
            "member_matched_count_distribution": dict(Counter(m["matched_count"] for m in member_multi)),
            "member_no_match_count": sum(1 for m in member_multi if m["matched_count"] == 0),
            "submitted_member_matched_count_distribution": dict(
                Counter(m["matched_count"] for m in submitted_members)),
            "submitted_member_no_match_count": sum(
                1 for m in submitted_members if m["matched_count"] == 0),
            "dorm_matched_count_distribution": dict(Counter(len(d["matched"]) for d in dorm_multi)),
            "dorm_no_match_count": sum(1 for d in dorm_multi if not d["matched"]),
            "submitted_dorm_matched_count_distribution": dict(
                Counter(len(d["matched"]) for d in submitted_dorms)),
            "submitted_dorm_no_match_count": sum(
                1 for d in submitted_dorms if not d["matched"]),
        }
    finally:
        conn.close()


def main() -> int:
    prod = ROOT / "data" / "sudian.db"
    demo = ROOT / "data" / "demo.db"
    test_files = sorted((ROOT / "tests").glob("*.py"))
    test_text = "\n".join(p.read_text(encoding="utf-8") for p in test_files)
    rules = [rule_metadata(r, test_text) for r in ALL_RULES]

    data = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "rule_version": ALL_RULES[0].rule_version if ALL_RULES else None,
        "rules_total": len(rules),
        "rules_by_kind": dict(Counter(r["candidate_kind"] for r in rules)),
        "rules_by_mode": dict(Counter(r["mode"] for r in rules)),
        "rules_without_rule_id_test": [r["rule_id"] for r in rules if not r["has_rule_id_test"]],
        "rules_without_name_test": [r["rule_id"] for r in rules if not r["has_name_test"]],
        "mode_mismatches": [{"rule_id": r["rule_id"], "catalog_mode": r["catalog_mode"],
                             "rule_mode": r["mode"]} for r in rules
                            if r["catalog_rule_mode_mismatch"]],
        "field_problems": [r["rule_id"] for r in rules if not r["fields_exist"]],
        "spec_evidence": {
            "match": [r["rule_id"] for r in rules if r["spec_fields_status"] == "match"],
            "extra_fields": [{"rule_id": r["rule_id"], "extra": r["spec_extra_fields"]}
                             for r in rules if r["spec_fields_status"] == "extra_fields"],
            "missing_from_code": [{"rule_id": r["rule_id"], "missing": r["spec_missing_fields"]}
                                  for r in rules if r["spec_fields_status"] == "missing_from_code"],
            "not_in_spec": [r["rule_id"] for r in rules if r["spec_fields_status"] == "not_in_spec"],
            "unknown": [r["rule_id"] for r in rules if r["spec_fields_status"] == "unknown"],
        },
        "group_overlap_inside_rule": [{"rule_id": r["rule_id"], "overlaps": r["group_field_overlaps"]}
                                      for r in rules if r["group_field_overlaps"]],
        "field_shared_with_exclusion": [{"rule_id": r["rule_id"],
                                         "fields": r["field_shared_with_exclusion"]}
                                        for r in rules if r["field_shared_with_exclusion"]],
        "auto_rules_without_direct_group": [r["rule_id"] for r in rules
                                            if r["mode"] != "manual_only"
                                            and not r["has_direct_group"]],
        "rules": rules,
        "databases": {},
    }
    for label, path in (("demo", demo), ("prod", prod)):
        if path.exists():
            try:
                data["databases"][label] = evaluate_db(path)
            except Exception as exc:  # 数据库可能被占用/只读失败
                data["databases"][label] = {"error": str(exc), "db": str(path)}

    out = ROOT / "reports" / "logs" / "rule_basis_audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "rules_total": data["rules_total"],
        "rules_by_kind": data["rules_by_kind"],
        "rules_by_mode": data["rules_by_mode"],
        "mode_mismatches": data["mode_mismatches"],
        "spec_match": len(data["spec_evidence"]["match"]),
        "spec_extra": len(data["spec_evidence"]["extra_fields"]),
        "spec_missing": len(data["spec_evidence"]["missing_from_code"]),
        "no_rule_id_test": len(data["rules_without_rule_id_test"]),
        "no_name_test": len(data["rules_without_name_test"]),
        "auto_without_direct": data["auto_rules_without_direct_group"],
        "field_shared_with_exclusion": len(data["field_shared_with_exclusion"]),
        "group_overlap": len(data["group_overlap_inside_rule"]),
        "db_keys": list(data["databases"].keys()),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
