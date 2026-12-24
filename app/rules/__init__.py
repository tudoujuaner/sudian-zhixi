"""规则引擎包：候选池、证据视图、人物/地点规则。"""

from __future__ import annotations

from ..survey import Answer
from .catalog import (
    DELETED_IDENTITIES,
    EXCLUDED_PLACES,
    FORBIDDEN_SPECIES,
    IDENTITIES,
    MANUAL_IDENTITIES,
    PLACES,
    RENAMED_PLACES,
    SPECIES,
    identity_by_id,
    place_by_id,
    species_by_id,
)
from .engine import (
    CANDIDATE,
    INSUFFICIENT,
    MANUAL_ONLY,
    MATCHED,
    RULE_VERSION,
    EvidenceGroup,
    Rule,
    RuleResult,
    evaluate,
    evaluate_all,
    persistable,
)
from .evidence import DormView, MemberView
from .person import PERSON_RULES
from .place import PLACE_RULES

ALL_RULES: tuple[Rule, ...] = PERSON_RULES + PLACE_RULES
PERSON_RULE_IDS = tuple(r.rule_id for r in PERSON_RULES)
PLACE_RULE_IDS = tuple(r.rule_id for r in PLACE_RULES)


def build_member_view(member_row, answers: dict[str, Answer]) -> MemberView:
    return MemberView(member_id=member_row["member_id"],
                      anon_code=member_row["anon_code"],
                      answers=answers,
                      status=member_row["status"])


def build_dorm_view(dorm_id: str, member_views: list[MemberView],
                    public: dict[str, Answer]) -> DormView:
    return DormView(dorm_id=dorm_id, members=member_views, public=public)


def validate_catalog() -> list[str]:
    """启动时自检：规则与候选池必须一致，排除项不得出现。"""
    problems: list[str] = []
    species_ids = {s.id for s in SPECIES}
    identity_ids = {s.id for s in (*IDENTITIES, *MANUAL_IDENTITIES)}
    place_ids = {p.id for p in PLACES}
    place_names = {p.name for p in PLACES}

    for rule in PERSON_RULES:
        if rule.candidate_kind == "species" and rule.candidate_id not in species_ids:
            problems.append(f"{rule.rule_id} 指向未知物种 {rule.candidate_id}")
        if rule.candidate_kind == "identity" and rule.candidate_id not in identity_ids:
            problems.append(f"{rule.rule_id} 指向未知身份 {rule.candidate_id}")
        if not rule.groups and rule.mode != "manual_only":
            problems.append(f"{rule.rule_id} 无证据组但非手动规则")
        names = {g.name for g in rule.groups}
        for req in rule.required_groups:
            if req not in names:
                problems.append(f"{rule.rule_id} 必需证据组 {req} 未定义")

    for rule in PLACE_RULES:
        if rule.candidate_id not in place_ids:
            problems.append(f"{rule.rule_id} 指向未知地点 {rule.candidate_id}")

    for name in EXCLUDED_PLACES:
        if name in place_names:
            problems.append(f"排除地点出现在地点池：{name}")
    for old, new in RENAMED_PLACES.items():
        if old in place_names or new not in place_names:
            problems.append(f"地点改名未落实：{old} -> {new}")
    forbidden_labels = {s.name for s in SPECIES} | {s.name for s in IDENTITIES}
    for bad in (*FORBIDDEN_SPECIES, *DELETED_IDENTITIES):
        if bad in forbidden_labels:
            problems.append(f"已删除/未纳入的候选仍在池中：{bad}")

    rule_ids = [r.rule_id for r in ALL_RULES]
    if len(rule_ids) != len(set(rule_ids)):
        problems.append("rule_id 存在重复")
    return problems


__all__ = [
    "ALL_RULES", "CANDIDATE", "DELETED_IDENTITIES", "DormView", "EXCLUDED_PLACES",
    "FORBIDDEN_SPECIES", "IDENTITIES", "INSUFFICIENT", "MANUAL_IDENTITIES",
    "MANUAL_ONLY", "MATCHED", "MemberView", "PERSON_RULES", "PERSON_RULE_IDS",
    "PLACES", "PLACE_RULES", "PLACE_RULE_IDS", "RENAMED_PLACES", "RULE_VERSION",
    "SPECIES", "build_dorm_view", "build_member_view", "evaluate", "evaluate_all",
    "identity_by_id", "persistable", "place_by_id", "species_by_id",
    "validate_catalog",
]
