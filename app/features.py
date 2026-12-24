"""宿舍层汇总与派生特征（交接包第 5 章）。

原则：
* 连续/有序变量 -> 中位数、四分位距、最小/最大值 + 有效回答人数。
* 分类变量 -> 保留各类别人数/比例，不强行压成一个标签。
* 有序频率题 -> 保留每人原始值；宿舍层只做中位数与分值比例，不求和成“人格分”。
* 活动矩阵 -> 按活动分别汇总参与比例与频率分布。
* 缺失值按原因码分别统计，NA_* 与 NULL 不混为一类。
* 每个派生特征都记录公式、来源字段、方法与版本。
"""

from __future__ import annotations

from dataclasses import dataclass

from . import config
from .survey import SURVEY, Answer, STATUS_ANSWERED, STATUS_NULL

FEATURE_VERSION = config.FEATURE_VERSION
MISSING_CODES = ("NA_NOT_APPLICABLE", "NA_DONT_KNOW", "NA_DECLINE", STATUS_NULL)


# ------------------------------------------------------------------ 基础取值

def ordinal_of(ans: Answer | None, fid: str) -> float | None:
    """取分析用有序值；非 ANSWERED 或缺 ordinal 时返回 None（绝不填 0）。"""
    if ans is None or ans.status != STATUS_ANSWERED:
        return None
    field = SURVEY.by_id.get(fid)
    if field is None:
        return None
    if field.kind in ("integer", "number"):
        try:
            return float(ans.value)
        except (TypeError, ValueError):
            return None
    if field.kind == "single" and ans.choice_code:
        opt = field.option(ans.choice_code)
        return opt.ordinal if opt else None
    return None


def choice_of(ans: Answer | None) -> str | None:
    if ans is None or ans.status != STATUS_ANSWERED:
        return None
    return ans.choice_code


def multi_codes(ans: Answer | None) -> list[str]:
    if ans is None or ans.status != STATUS_ANSWERED or not isinstance(ans.value, dict):
        return []
    return list(ans.value.get("choices") or [])


def matrix_cells(ans: Answer | None) -> dict[str, dict]:
    if ans is None or ans.status != STATUS_ANSWERED or not isinstance(ans.value, dict):
        return {}
    return dict(ans.value.get("rows") or {})


def matrix_ordinal(ans: Answer | None, row: str) -> float | None:
    cell = matrix_cells(ans).get(row)
    if not cell or cell.get("na"):
        return None
    v = cell.get("ordinal")
    return float(v) if v is not None else None


def weekly_days(ans: Answer | None, row: str) -> float | None:
    """M21 活动矩阵的每周天数（由档位中点换算）。"""
    cell = matrix_cells(ans).get(row)
    if not cell or cell.get("na"):
        return None
    level = SURVEY.field("M21").level(cell.get("code", ""))
    return level.weekly_days if level else None


# ------------------------------------------------------------------ 统计工具

def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    data = sorted(values)
    if len(data) == 1:
        return float(data[0])
    pos = (len(data) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(data) - 1)
    frac = pos - lo
    return float(data[lo] * (1 - frac) + data[hi] * frac)


def median(values: list[float]) -> float | None:
    return percentile(values, 0.5)


@dataclass
class MissingTally:
    n_valid: int = 0
    n_not_applicable: int = 0
    n_dont_know: int = 0
    n_decline: int = 0
    n_null: int = 0

    def add(self, ans: Answer | None) -> None:
        if ans is None or ans.status == STATUS_NULL:
            self.n_null += 1
            return
        if ans.status == STATUS_ANSWERED:
            self.n_valid += 1
        elif ans.status == "NA_NOT_APPLICABLE":
            self.n_not_applicable += 1
        elif ans.status == "NA_DONT_KNOW":
            self.n_dont_know += 1
        elif ans.status == "NA_DECLINE":
            self.n_decline += 1

    def as_dict(self) -> dict:
        return {
            "n_valid": self.n_valid,
            "n_not_applicable": self.n_not_applicable,
            "n_dont_know": self.n_dont_know,
            "n_decline": self.n_decline,
            "n_null": self.n_null,
        }


# ------------------------------------------------------------------ 宿舍汇总

def aggregate(member_answers: list[dict[str, Answer]], public: dict[str, Answer]) -> dict:
    """输入若干成员的答案与宿舍公共答案，输出宿舍层汇总（纯函数）。"""
    n = len(member_answers)
    summary: dict = {
        "n_members": n,
        "generated_at": None,
        "public": {},
        "member_aggregates": {},
        "activity_matrix": {},
        "missing": {},
        "warnings": [],
    }

    for fid, ans in public.items():
        field = SURVEY.by_id.get(fid)
        if field is None:
            continue
        summary["public"][fid] = {
            "answer_status": ans.status,
            "choice_code": ans.choice_code,
            "value": ans.value,
            "ordinal": ordinal_of(ans, fid),
            "label": _label_of(fid, ans),
        }

    # ---- 成员变量聚合 ----
    for field in SURVEY.fields_m:
        if field.kind == "text":
            # 自由文本不进入宿舍层汇总，避免隐私与不可控内容
            summary["missing"][field.id] = {"n_text_excluded": n}
            continue

        if field.kind == "matrix":
            rows = _matrix_row_universe(member_answers, field.id)
            per_row = {}
            for row in rows:
                if field.id == "M21":
                    vals = [weekly_days(a.get(field.id), row) for a in member_answers]
                    vals = [v for v in vals if v is not None]
                    per_row[row] = {
                        "weekly_days_median": median(vals),
                        "weekly_days_mean": round(sum(vals) / len(vals), 2) if vals else None,
                        "n_valid": len(vals),
                    }
                else:
                    vals = [matrix_ordinal(a.get(field.id), row) for a in member_answers]
                    vals = [v for v in vals if v is not None]
                    codes = []
                    for a in member_answers:
                        cell = matrix_cells(a.get(field.id)).get(row)
                        if cell and not cell.get("na"):
                            codes.append(cell.get("code"))
                    per_row[row] = {
                        "label": _matrix_row_label(field.id, row),
                        "median": median(vals),
                        "min": min(vals) if vals else None,
                        "max": max(vals) if vals else None,
                        "n_valid": len(vals),
                        "distribution": _counts(codes),
                    }
            summary["member_aggregates"][field.id] = per_row
            if field.id == "M21":
                summary["activity_matrix"] = {
                    "levels": [l.label for l in field.levels],
                    "per_activity": per_row,
                    "participation": {
                        row: round(
                            sum(1 for a in member_answers
                                if (weekly_days(a.get("M21"), row) or 0) > 0) / n, 3)
                        for row in rows
                    } if n else {},
                }
            summary["missing"][field.id] = _family_tally(member_answers, field.id)
            continue

        if field.kind == "multi":
            counts: dict[str, int] = {}
            for a in member_answers:
                for code in multi_codes(a.get(field.id)):
                    counts[code] = counts.get(code, 0) + 1
            summary["member_aggregates"][field.id] = {
                "kind": "multi",
                "counts": counts,
                "labels": {o.code: o.label for o in field.options},
                "ratios": {k: round(v / n, 3) for k, v in counts.items()} if n else {},
                "n_valid": sum(1 for a in member_answers
                               if a.get(field.id) and a[field.id].status == STATUS_ANSWERED),
            }
            summary["missing"][field.id] = _family_tally(member_answers, field.id)
            continue

        vals = [ordinal_of(a.get(field.id), field.id) for a in member_answers]
        valid = [v for v in vals if v is not None]
        codes = [choice_of(a.get(field.id)) for a in member_answers]
        nominal = _is_nominal(field.id)
        entry = {
            "label": field.prompt,
            "kind": "nominal" if nominal else "ordinal",
            "n_valid": len(valid),
            "median": median(valid),
            "q1": percentile(valid, 0.25),
            "q3": percentile(valid, 0.75),
            "min": min(valid) if valid else None,
            "max": max(valid) if valid else None,
            "iqr": (percentile(valid, 0.75) - percentile(valid, 0.25))
            if len(valid) > 1 else None,
            "distribution": _counts([c for c in codes if c]),
        }
        if nominal:
            entry.pop("median", None)
        if len(set(c for c in codes if c)) > 1:
            entry["disagreement"] = True
        summary["member_aggregates"][field.id] = entry
        summary["missing"][field.id] = _family_tally(member_answers, field.id)

    summary["warnings"] = _summary_warnings(summary, n)
    return summary


def _is_nominal(fid: str) -> bool:
    # 这些字段的类别值不可排序（方向不一致或纯类别）
    return fid in {"M29", "M32", "M37", "M39", "M24", "M34", "M35", "M36"}


def _label_of(fid: str, ans: Answer) -> str | None:
    field = SURVEY.by_id.get(fid)
    if field is None or ans.choice_code is None:
        return None
    opt = field.option(ans.choice_code)
    return opt.label if opt else None


def _counts(codes: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in codes:
        out[c] = out.get(c, 0) + 1
    return out


def _family_tally(member_answers: list[dict[str, Answer]], fid: str) -> dict:
    tally = MissingTally()
    for a in member_answers:
        tally.add(a.get(fid))
    return tally.as_dict()


def _matrix_row_universe(member_answers: list[dict[str, Answer]], fid: str) -> list[str]:
    field = SURVEY.field(fid)
    if field.rows:
        return [r.code for r in field.rows]
    seen: list[str] = []
    for a in member_answers:
        for row in matrix_cells(a.get(fid)).keys():
            if row not in seen:
                seen.append(row)
    return seen


def _matrix_row_label(fid: str, row: str) -> str:
    field = SURVEY.field(fid)
    for r in field.rows:
        if r.code == row:
            return r.label
    if field.rows_from:
        src = SURVEY.by_id.get(field.rows_from)
        if src:
            opt = src.option(row)
            if opt:
                return opt.label
    return row


def _summary_warnings(summary: dict, n: int) -> list[str]:
    warns = []
    if n == 0:
        warns.append("尚无成员答案，宿舍层汇总为空。")
    elif n < config.MIN_MEMBERS_FOR_DETAIL:
        warns.append("有效成员少于 3 人，已按隐私规则隐藏成员比例细节。")
    if n == 1:
        warns.append("单人视角：只能代表填写者本人观察，不代表全体室友。")
    return warns


# ------------------------------------------------------------------ 派生特征

@dataclass
class FeatureSpec:
    feature_id: str
    label: str
    source_fields: str
    method: str
    formula: str
    kind: str = "numeric"

    def meta(self) -> dict:
        return {
            "feature_id": self.feature_id, "label": self.label,
            "source_fields": self.source_fields, "method": self.method,
            "formula": self.formula, "kind": self.kind,
            "version": FEATURE_VERSION,
        }


def _med(member_answers: list[dict[str, Answer]], fid: str) -> tuple[float | None, int]:
    vals = [ordinal_of(a.get(fid), fid) for a in member_answers]
    valid = [v for v in vals if v is not None]
    return median(valid), len(valid)


def _ratio(member_answers: list[dict[str, Answer]], fid: str, pred) -> tuple[float | None, int]:
    valid = 0
    hit = 0
    for a in member_answers:
        v = ordinal_of(a.get(fid), fid)
        if v is None:
            continue
        valid += 1
        if pred(v):
            hit += 1
    if valid == 0:
        return None, 0
    return round(hit / valid, 4), valid


def build_dorm_features(member_answers: list[dict[str, Answer]],
                        public: dict[str, Answer],
                        member_statuses: list[str] | None = None) -> dict[str, dict]:
    """生成宿舍层派生特征：feature_id -> {value, meta, n_valid}。"""
    out: dict[str, dict] = {}
    n_members = len(member_answers)

    def put(spec: FeatureSpec, value, n_valid: int, extra_json: dict | None = None):
        out[spec.feature_id] = {
            "value": value,
            "n_valid": n_valid,
            "meta": spec.meta(),
            "extra": extra_json,
        }

    specs = [
        FeatureSpec("dorm.n_members", "有效成员数", "member", "count",
                    "统计 status != withdrawn 的成员数"),
        FeatureSpec("dorm.n_submitted", "已提交成员数", "member", "count",
                    "统计 status = submitted 的成员数"),
        FeatureSpec("dorm.m01_resident_days_med", "在宿舍居住天数中位数", "M01",
                    "median", "members 的 M01 中位数"),
        FeatureSpec("dorm.m06_heat_freq_med", "加热/烧水频率中位数", "M06", "median",
                    "members 的 M06 有序值中位数"),
        FeatureSpec("dorm.m08_night_freq_med", "23点后用电频率中位数", "M08", "median",
                    "members 的 M08 有序值中位数"),
        FeatureSpec("dorm.m09_lightsout_freq_med", "熄灯后娱乐频率中位数", "M09", "median",
                    "members 的 M09 有序值中位数"),
        FeatureSpec("dorm.m11_overnight_freq_med", "夜间设备持续运行频率中位数", "M11",
                    "median", "members 的 M11 有序值中位数"),
        FeatureSpec("dorm.m12_standby_freq_med", "待机频率中位数", "M12", "median",
                    "members 的 M12 有序值中位数"),
        FeatureSpec("dorm.m13_leaveon_freq_med", "离开不关设备频率中位数", "M13", "median",
                    "members 的 M13 有序值中位数"),
        FeatureSpec("dorm.m16_shutoff_freq_med", "离开主动关闭设备频率中位数", "M16",
                    "median", "members 的 M16 有序值中位数"),
        FeatureSpec("dorm.m17_daylight_freq_med", "优先利用自然光频率中位数", "M17",
                    "median", "members 的 M17 有序值中位数"),
        FeatureSpec("dorm.m19_willingness_med", "改变意愿中位数", "M19", "median",
                    "members 的 M19 有序值中位数"),
        FeatureSpec("dorm.m20_bill_attention_med", "关注电费频率中位数", "M20", "median",
                    "members 的 M20 有序值中位数"),
        FeatureSpec("dorm.activity_weekly_hours_proxy", "活动强度代理", "M21", "sum_median",
                    "逐成员对 M21 各活动 weekly_days 求和后取中位数（天/周）"),
        FeatureSpec("dorm.member_score_high_night",
                    "夜间高频率成员比例", "M08,M09,M11", "ratio",
                    "M08 或 M09 或 M11 有序值 >= 4 的成员比例"),
    ]

    put(specs[0], n_members, n_members)
    statuses = member_statuses or []
    put(specs[1], sum(1 for s in statuses if s == "submitted"), n_members)
    for spec in specs[2:13]:
        fid = spec.source_fields.split(",")[0]
        value, nv = _med(member_answers, fid)
        put(spec, value, nv)

    # 活动强度
    totals = []
    for a in member_answers:
        days = [weekly_days(a.get("M21"), row.code) for row in SURVEY.field("M21").rows]
        days = [d for d in days if d is not None]
        if days:
            totals.append(sum(days))
    put(specs[13], median(totals), len(totals),
        {"n_missing_activity_total": n_members - len(totals)})

    # 夜间高频率成员比例
    hits = 0
    valid = 0
    for a in member_answers:
        vals = [ordinal_of(a.get(f), f) for f in ("M08", "M09", "M11")]
        vals = [v for v in vals if v is not None]
        if not vals:
            continue
        valid += 1
        if max(vals) >= 4:
            hits += 1
    put(specs[14], round(hits / valid, 4) if valid else None, valid)

    # ---- 公共信息派生 ----
    def pub(fid):
        return public.get(fid)

    pub_specs = [
        FeatureSpec("dorm.p02_residents", "实际居住人数", "P02", "direct",
                    "P02 原始数值"),
        FeatureSpec("dorm.p03_lived_days", "有人居住天数", "P03", "direct",
                    "P03 原始数值"),
        FeatureSpec("dorm.p11_device_count", "公共设备种类数", "P11", "count",
                    "P11 已选设备数（排除“无公共设备”）"),
        FeatureSpec("dorm.p19_ac_hours_ordinal", "空调日均时长档位", "P19", "ordinal",
                    "P19 有序档位（0=不使用 … 5=8小时以上；季节差异大=缺失）"),
        FeatureSpec("dorm.p13_energy_agreement", "节能约定档位", "P13", "ordinal",
                    "P13 有序档位（有且基本执行=3 …）"),
    ]
    for spec in pub_specs:
        fid = spec.source_fields
        ans = pub(fid)
        if fid == "P11":
            codes = [c for c in multi_codes(ans) if c != "none"]
            put(spec, len(codes), len(codes))
        elif spec.method == "ordinal":
            put(spec, ordinal_of(ans, fid), 1 if ordinal_of(ans, fid) is not None else 0)
        else:
            val = ordinal_of(ans, fid)
            put(spec, val, 1 if val is not None else 0)

    # ---- 电量（自愿；缺失不插补） ----
    p08 = pub("P08")
    p09 = pub("P09")
    p10 = pub("P10")
    p02 = pub("P02")
    kwh = ordinal_of(p08, "P08") if p08 and p08.is_answered else None
    days = ordinal_of(p10, "P10")
    residents = ordinal_of(p02, "P02")
    verifiable = bool(
        kwh is not None and days and days > 0 and residents and residents > 0
        and p09 is not None and p09.status == STATUS_ANSWERED
        and (p09.choice_code in {"meter", "bill"}))
    per_day = (kwh / days) if (kwh is not None and days and days > 0) else None
    per_person_day = (per_day / residents) if (
        per_day is not None and residents and residents > 0) else None

    put(FeatureSpec("dorm.p08_kwh_raw", "宿舍总电量原始值", "P08", "direct",
                    "P08 原始数值（kWh）"), kwh, 1 if kwh is not None else 0,
        {"source_choice": None if p09 is None else p09.choice_code,
         "metered_days": days, "residents": residents})
    put(FeatureSpec("dorm.elec_kwh_per_day", "日均用电量", "P08,P10", "ratio",
                    "P08 / P10（P10 有效且 >0）"), per_day,
        1 if per_day is not None else 0)
    put(FeatureSpec("dorm.elec_kwh_per_person_day", "人均日均用电量", "P08,P10,P02",
                    "ratio", "P08 / P10 / P02（三者均有效）"), per_person_day,
        1 if per_person_day is not None else 0)
    put(FeatureSpec("dorm.elec_verifiable", "电量是否可核实", "P08,P09,P10,P02", "flag",
                    "P08 有数值 且 P09 来源属于电表/账单/缴费页面 且 P10>0 且 P02>0"),
        1.0 if verifiable else 0.0, 1)

    # 缺失原因码统计（电量专章）
    put(FeatureSpec("dorm.p08_missing_code", "电量缺失原因码", "P08", "code",
                    "P08 的 answer_status；无记录记 NULL"),
        None, 0,
        {"answer_status": p08.status if p08 is not None else STATUS_NULL,
         "choice_code": p08.choice_code if p08 is not None else None})

    # 缴费次数仅作辅助描述，绝不换算电量
    pay = pub("P22")
    put(FeatureSpec("dorm.p22_payment_count_ordinal", "缴费次数档位（仅描述）", "P22",
                    "ordinal", "P22 有序档位；仅作辅助描述，不换算为电量"),
        ordinal_of(pay, "P22"), 1 if ordinal_of(pay, "P22") is not None else 0)
    return out


# ------------------------------------------------------------------ 聚类特征集

CLUSTER_FEATURES: list[FeatureSpec] = [
    FeatureSpec("dorm.p19_ac_hours_ordinal", "空调日均时长档位", "P19", "ordinal",
                "P19 有序档位"),
    FeatureSpec("dorm.p11_device_count", "公共设备种类数", "P11", "count",
                "P11 已选设备数（排除无设备）"),
    FeatureSpec("dorm.p02_residents", "实际居住人数", "P02", "direct", "P02 原始值"),
    FeatureSpec("dorm.m08_night_freq_med", "23点后用电频率", "M08", "median",
                "成员 M08 中位数"),
    FeatureSpec("dorm.m11_overnight_freq_med", "夜间持续运行频率", "M11", "median",
                "成员 M11 中位数"),
    FeatureSpec("dorm.m12_standby_freq_med", "待机频率", "M12", "median",
                "成员 M12 中位数"),
    FeatureSpec("dorm.m13_leaveon_freq_med", "离开不关设备频率", "M13", "median",
                "成员 M13 中位数"),
    FeatureSpec("dorm.m17_daylight_freq_med", "优先自然光频率", "M17", "median",
                "成员 M17 中位数"),
    FeatureSpec("dorm.m06_heat_freq_med", "加热设备使用频率", "M06", "median",
                "成员 M06 中位数"),
    FeatureSpec("dorm.activity_weekly_hours_proxy", "活动强度代理", "M21", "sum_median",
                "成员 M21 每周天数合计的中位数"),
]

ELECTRICITY_FEATURE = FeatureSpec(
    "dorm.elec_kwh_per_person_day", "人均日均用电量", "P08,P10,P02", "ratio",
    "P08 / P10 / P02")

DATASETS = {
    "A": CLUSTER_FEATURES + [ELECTRICITY_FEATURE],
    "B": CLUSTER_FEATURES,
}
