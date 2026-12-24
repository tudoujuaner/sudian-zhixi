"""确定性匹配规则引擎（交接包第 8 章）。

输出四种状态：matched / candidate / manual_only / insufficient_evidence。
每条结果都带 rule_id、rule_version、证据组、维度、阈值与观察值，可完整追溯。
AI 不参与判定，只可能在后续环节润色解释文案。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .. import config

RULE_VERSION = config.RULE_VERSION

MATCHED = "matched"
CANDIDATE = "candidate"
MANUAL_ONLY = "manual_only"
INSUFFICIENT = "insufficient_evidence"

STATUS_ORDER = {MATCHED: 3, CANDIDATE: 2, MANUAL_ONLY: 1, INSUFFICIENT: 0}


@dataclass(frozen=True)
class EvidenceGroup:
    name: str
    dimension: str
    direct: bool
    fields: tuple[str, ...]
    check: Callable[[object], dict]
    min_members: int = 0

    def evaluate(self, ctx) -> dict:
        if self.min_members and getattr(ctx, "n", 0) < self.min_members:
            return {"satisfied": False, "observed": {"reason": "成员数不足"},
                    "skipped": True}
        try:
            res = self.check(ctx)
        except Exception as exc:  # 证据缺失不应让整个引擎崩溃
            return {"satisfied": False, "observed": {"error": str(exc)}}
        return {"satisfied": bool(res.get("hit")), "observed": res}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    candidate_kind: str  # species | identity | place
    candidate_id: str
    candidate_name: str
    groups: tuple[EvidenceGroup, ...]
    required_groups: tuple[str, ...]
    explanation: str
    mode: str = "auto"  # auto | candidate_only | manual_only
    exclusions: tuple[EvidenceGroup, ...] = ()
    notes: str = ""
    optional: bool = False
    requires_human_confirm: bool = False

    @property
    def rule_version(self) -> str:
        return RULE_VERSION


@dataclass
class RuleResult:
    rule_id: str
    candidate_kind: str
    candidate_id: str
    candidate_name: str
    status: str
    score: float
    groups: list[dict] = field(default_factory=list)
    dimensions: list[str] = field(default_factory=list)
    reason: str = ""
    explanation: str = ""
    rule_version: str = RULE_VERSION
    optional: bool = False
    requires_human_confirm: bool = False
    notes: str = ""

    def evidence(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "rule_version": self.rule_version,
            "candidate_kind": self.candidate_kind,
            "candidate_id": self.candidate_id,
            "score": self.score,
            "status": self.status,
            "dimensions": self.dimensions,
            "groups": self.groups,
            "reason": self.reason,
            "explanation": self.explanation,
            "notes": self.notes,
            "optional": self.optional,
            "requires_human_confirm": self.requires_human_confirm,
        }

    def as_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "rule_version": self.rule_version,
            "candidate_kind": self.candidate_kind,
            "candidate_id": self.candidate_id,
            "candidate_name": self.candidate_name,
            "status": self.status,
            "score": self.score,
            "dimensions": self.dimensions,
            "reason": self.reason,
            "explanation": self.explanation,
            "groups": self.groups,
            "optional": self.optional,
            "requires_human_confirm": self.requires_human_confirm,
            "notes": self.notes,
        }


def evaluate(rule: Rule, ctx) -> RuleResult:
    groups: list[dict] = []
    satisfied_dims: list[str] = []
    direct_hit = False
    total_weight = 0.0
    hit_weight = 0.0
    by_name: dict[str, bool] = {}

    for g in rule.groups:
        res = g.evaluate(ctx)
        satisfied = res["satisfied"]
        by_name[g.name] = satisfied
        weight = 2.0 if g.direct else 1.0
        total_weight += weight
        if satisfied:
            hit_weight += weight
            if g.direct:
                direct_hit = True
            if g.dimension not in satisfied_dims:
                satisfied_dims.append(g.dimension)
        groups.append({
            "group": g.name,
            "dimension": g.dimension,
            "direct": g.direct,
            "satisfied": satisfied,
            "fields": list(g.fields),
            "observed": res.get("observed", {}),
            "skipped": res.get("skipped", False),
        })

    excluded_by = None
    for ex in rule.exclusions:
        if ex.evaluate(ctx)["satisfied"]:
            excluded_by = ex
            break

    score = round(100.0 * hit_weight / total_weight, 1) if total_weight else 0.0
    required_ok = all(by_name.get(name, False) for name in rule.required_groups)
    required_skipped = any(g["skipped"] and g["group"] in rule.required_groups
                           for g in groups)

    reason = ""
    if required_skipped:
        # 例如“至少两名成员”这类前置条件不满足：不适用，而不是弱候选
        status = INSUFFICIENT
        reason = "成员数不足，该规则在当前宿舍不适用"
    elif excluded_by is not None:
        status = INSUFFICIENT
        reason = f"被排除条件命中：{excluded_by.dimension}"
    elif rule.mode == "manual_only":
        status = MANUAL_ONLY
        reason = rule.notes or "规则限定为手动选择，不参与自动匹配"
    elif required_ok and direct_hit and len(satisfied_dims) >= 2:
        if rule.mode == "candidate_only":
            status = CANDIDATE
            reason = rule.notes or "规则限定最高只输出候选"
        else:
            status = MATCHED
            reason = "满足必需证据组，含直接证据与至少两个独立维度"
    elif hit_weight > 0:
        status = CANDIDATE
        missing = [n for n in rule.required_groups if not by_name.get(n)]
        reason = "证据不完整" + (f"，缺少：{'、'.join(missing)}" if missing else "")
    else:
        status = INSUFFICIENT
        reason = "无可用证据"

    if rule.requires_human_confirm and status == MATCHED:
        status = CANDIDATE
        reason = (reason + "；该地点必须人工二次确认").strip("；")

    return RuleResult(
        rule_id=rule.rule_id,
        candidate_kind=rule.candidate_kind,
        candidate_id=rule.candidate_id,
        candidate_name=rule.candidate_name,
        status=status,
        score=score,
        groups=groups,
        dimensions=satisfied_dims,
        reason=reason,
        explanation=rule.explanation,
        optional=rule.optional,
        requires_human_confirm=rule.requires_human_confirm,
        notes=rule.notes,
    )


def evaluate_all(rules: tuple[Rule, ...], ctx) -> list[RuleResult]:
    results = [evaluate(r, ctx) for r in rules]
    results.sort(key=lambda r: (-STATUS_ORDER[r.status], -r.score, r.rule_id))
    return results


def persistable(results: list[RuleResult]) -> list[RuleResult]:
    """写入 match_result 的子集：匹配与候选。

    manual_only 不落库：它们由候选池直接提供给“手动选择”入口，
    避免每名成员都生成十几条噪声记录；完整评估仍可在 /api/me/atlas
    的 evaluation 字段中看到。
    """
    return [r for r in results if r.status in (MATCHED, CANDIDATE)]
