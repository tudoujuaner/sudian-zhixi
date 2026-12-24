"""规则引擎的证据取值层。

把原始答案包装成只读视图，所有取值都走这里，保证：
* 缺失原因码不会被当成 0；
* 同一题目不被重复计分（去重在 engine 里按证据组/维度处理）。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..features import (
    choice_of,
    matrix_cells,
    matrix_ordinal,
    multi_codes,
    ordinal_of,
    weekly_days,
)
from ..survey import SURVEY, Answer


@dataclass
class MemberView:
    member_id: str
    anon_code: str
    answers: dict[str, Answer]
    status: str = "active"

    # -- 有序 / 类别 --
    def o(self, fid: str) -> float | None:
        return ordinal_of(self.answers.get(fid), fid)

    def c(self, fid: str) -> str | None:
        return choice_of(self.answers.get(fid))

    def answered(self, fid: str) -> bool:
        ans = self.answers.get(fid)
        return bool(ans and ans.is_answered)

    # -- 活动矩阵 --
    def act(self, row: str) -> float | None:
        return weekly_days(self.answers.get("M21"), row)

    def act_cell(self, row: str) -> dict | None:
        return matrix_cells(self.answers.get("M21")).get(row)

    def activity_days_total(self) -> float | None:
        days = [self.act(r.code) for r in SURVEY.field("M21").rows]
        days = [d for d in days if d is not None]
        return sum(days) if days else None

    def activity_kinds(self, minimum_band: float = 2.0) -> int:
        """有实际发生的活动种类数（每周至少 2 天）。"""
        n = 0
        for r in SURVEY.field("M21").rows:
            d = self.act(r.code)
            if d is not None and d >= minimum_band:
                n += 1
        return n

    # -- 协作矩阵 --
    def coop(self, row: str) -> float | None:
        return matrix_ordinal(self.answers.get("M33"), row)

    # -- 多选 --
    def multi(self, fid: str) -> set[str]:
        return set(multi_codes(self.answers.get(fid)))

    def areas(self) -> set[str]:
        return self.multi("M22")

    def devices(self) -> set[str]:
        return self.multi("M02")

    def device_count(self) -> int:
        return len([d for d in self.devices() if d != "none"])

    def device_quantities(self) -> dict:
        ans = self.answers.get("M02")
        if ans is None or not isinstance(ans.value, dict):
            return {}
        return dict(ans.value.get("quantities") or {})

    # -- 矩阵：设备状态 / 使用频率 --
    def device_status(self, code: str) -> dict | None:
        return matrix_cells(self.answers.get("M03")).get(code)

    def device_usage(self, code: str) -> float | None:
        return matrix_ordinal(self.answers.get("M38"), code)

    def pending_items(self) -> float | None:
        return self.o("M26")

    def has(self, fid: str) -> bool:
        return self.answers.get(fid) is not None


@dataclass
class DormView:
    dorm_id: str
    members: list[MemberView]
    public: dict[str, Answer]

    # -- 公共信息 --
    def pc(self, fid: str) -> str | None:
        return choice_of(self.public.get(fid))

    def po(self, fid: str) -> float | None:
        return ordinal_of(self.public.get(fid), fid)

    def p_multi(self, fid: str) -> set[str]:
        return set(multi_codes(self.public.get(fid)))

    # -- 成员比例 --
    def ratio(self, fn) -> tuple[float | None, int]:
        valid = 0
        hit = 0
        for m in self.members:
            v = fn(m)
            if v is None:
                continue
            valid += 1
            if v:
                hit += 1
        if valid == 0:
            return None, 0
        return hit / valid, valid

    def ratio_at_least(self, fid: str, threshold: float) -> tuple[float | None, int]:
        return self.ratio(lambda m: None if m.o(fid) is None else (m.o(fid) >= threshold))

    def ratio_act(self, row: str, threshold: float = 2.0) -> tuple[float | None, int]:
        return self.ratio(lambda m: None if m.act(row) is None else (m.act(row) >= threshold))

    def ratio_coop(self, row: str, threshold: float = 4.0) -> tuple[float | None, int]:
        return self.ratio(lambda m: None if m.coop(row) is None else (m.coop(row) >= threshold))

    def ratio_multi(self, fid: str, code: str) -> tuple[float | None, int]:
        return self.ratio(lambda m: code in m.multi(fid))

    def ratio_area_count(self, minimum: int) -> tuple[float | None, int]:
        return self.ratio(lambda m: None if not m.multi("M22") else (len(m.multi("M22")) >= minimum))

    def median_o(self, fid: str) -> float | None:
        from ..features import median
        vals = [m.o(fid) for m in self.members]
        vals = [v for v in vals if v is not None]
        return median(vals)

    def members_with(self, predicate) -> int:
        return sum(1 for m in self.members if predicate(m))

    @property
    def n(self) -> int:
        return len(self.members)
