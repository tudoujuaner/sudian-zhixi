"""问卷字段模型：选项、缺失原因码、跳题条件、答案校验。

设计要点（对应交接包第 2.4 节与第 5 章）：

* 每个选项可携带 ``na``，表示选中该选项等价于某类缺失。选中时
  ``answer_status`` 记为对应的 NA_* 码，``value`` 置空，同时保留
  ``choice_code``，因此“不清楚 / 不愿回答 / 不适用”永远不会被压成 0。
* ``NULL`` 只表示“未填写/被跳过”，由“无记录”表达，不写入任何数值。
* ``ordinal`` 只是分析用的排序值，不代表等距心理量表。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

NA_NOT_APPLICABLE = "NA_NOT_APPLICABLE"
NA_DONT_KNOW = "NA_DONT_KNOW"
NA_DECLINE = "NA_DECLINE"
STATUS_ANSWERED = "ANSWERED"
STATUS_NULL = "NULL"
NA_CODES = (NA_NOT_APPLICABLE, NA_DONT_KNOW, NA_DECLINE)


class ValidationError(ValueError):
    def __init__(self, message: str, field_id: str | None = None, code: str = "invalid"):
        super().__init__(message)
        self.message = message
        self.field_id = field_id
        self.code = code

    def as_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "field_id": self.field_id}


@dataclass(frozen=True)
class Option:
    code: str
    label: str
    na: str | None = None
    ordinal: float | None = None
    weekly_days: float | None = None
    note: str | None = None


@dataclass(frozen=True)
class MatrixRow:
    code: str
    label: str


@dataclass
class Field:
    id: str
    module: str
    section: str
    prompt: str
    kind: str  # single | multi | integer | number | text | matrix | system
    required: bool = True
    options: tuple[Option, ...] = ()
    levels: tuple[Option, ...] = ()
    rows: tuple[MatrixRow, ...] = ()
    rows_from: str | None = None
    rows_exclude: tuple[str, ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    unit: str | None = None
    conditions: dict | None = None
    allows_skip: bool = False
    hint: str | None = None
    privacy_note: str | None = None
    quantity: bool = False
    max_select: int | None = None
    text_max_len: int = 800

    # ---- 便捷访问 ----
    def option(self, code: str) -> Option | None:
        for opt in self.options:
            if opt.code == code:
                return opt
        return None

    def level(self, code: str) -> Option | None:
        for lv in self.levels:
            if lv.code == code:
                return lv
        return None

    def option_labels(self) -> list[str]:
        return [o.label for o in self.options]

    @property
    def is_analysable(self) -> bool:
        return self.kind in ("single", "integer", "number", "matrix", "multi")


@dataclass(frozen=True)
class Answer:
    value: Any
    status: str = STATUS_ANSWERED
    choice_code: str | None = None

    @property
    def is_answered(self) -> bool:
        return self.status == STATUS_ANSWERED and self.value is not None


def _norm(payload: Any) -> dict:
    if payload is None:
        return {}
    if isinstance(payload, (str, int, float, bool)):
        return {"value": payload}
    if not isinstance(payload, dict):
        raise ValidationError("答案格式必须是对象")
    return payload


def _explicit_na(payload: dict) -> str | None:
    na = payload.get("na")
    if na is None:
        return None
    if na not in NA_CODES:
        raise ValidationError(f"未知的缺失原因码：{na}")
    return na


def validate_field(field: Field, payload: Any,
                   rows: "list[MatrixRow] | None" = None) -> Answer:
    """把客户端载荷校验成一条 Answer。rows 用于动态矩阵（由另一题的选择决定）。"""
    data = _norm(payload)
    na = _explicit_na(data)

    if na is not None:
        if na != NA_NOT_APPLICABLE and not any(o.na == na for o in field.options + field.levels):
            raise ValidationError(
                f"{field.id} 不接受该缺失原因码 {na}", field.id, "na_not_allowed")
        if na == NA_NOT_APPLICABLE and not any(o.na == NA_NOT_APPLICABLE for o in field.options + field.levels):
            raise ValidationError(f"{field.id} 未提供“不适用”选项", field.id, "na_not_allowed")
        return Answer(None, na, None)

    if field.kind == "system":
        raise ValidationError(f"{field.id} 由系统生成，不接受人工填写", field.id, "readonly")

    if field.kind == "single":
        code = data.get("choice", data.get("value"))
        if isinstance(code, dict):
            code = code.get("code")
        if code in (None, ""):
            raise ValidationError(f"{field.id} 需要选择一个选项", field.id, "missing")
        opt = field.option(str(code))
        if opt is None:
            # 允许直接提交选项文本
            opt = next((o for o in field.options if o.label == str(code)), None)
        if opt is None:
            raise ValidationError(f"{field.id} 的选项 {code!r} 不存在", field.id, "unknown_option")
        if opt.na:
            return Answer(None, opt.na, opt.code)
        return Answer({"code": opt.code, "label": opt.label}, STATUS_ANSWERED, opt.code)

    if field.kind == "multi":
        raw = data.get("choices", data.get("value", []))
        if isinstance(raw, str):
            raw = [raw]
        if raw is None:
            raw = []
        if not isinstance(raw, list):
            raise ValidationError(f"{field.id} 需要选项数组", field.id, "invalid")
        codes: list[str] = []
        for item in raw:
            code = item.get("code") if isinstance(item, dict) else item
            opt = field.option(str(code))
            if opt is None:
                opt = next((o for o in field.options if o.label == str(code)), None)
            if opt is None:
                raise ValidationError(f"{field.id} 的选项 {code!r} 不存在", field.id, "unknown_option")
            if opt.na:
                return Answer(None, opt.na, opt.code)
            if opt.code not in codes:
                codes.append(opt.code)
        if not codes:
            raise ValidationError(f"{field.id} 至少选择一个选项", field.id, "missing")
        exclusive = [o for o in field.options if o.code in ("none",)]
        if exclusive and len(codes) > 1 and any(e.code in codes for e in exclusive):
            raise ValidationError(f"{field.id} 选择“无”时不能同时选择其他项", field.id, "exclusive")
        if field.max_select and len(codes) > field.max_select:
            raise ValidationError(f"{field.id} 最多选择 {field.max_select} 项", field.id, "too_many")
        quantities: dict[str, Any] = {}
        raw_q = data.get("quantities") or {}
        if field.quantity and isinstance(raw_q, dict):
            for code, qty in raw_q.items():
                if code not in codes:
                    continue
                if qty in (None, ""):
                    continue
                if isinstance(qty, str) and qty.lower() in ("unknown", "不清楚", "dk"):
                    quantities[code] = "unknown"
                    continue
                try:
                    n = int(qty)
                except (TypeError, ValueError):
                    raise ValidationError(
                        f"{field.id} 的数量必须是整数或“不清楚”", field.id, "invalid_quantity")
                if n < 0 or n > 99:
                    raise ValidationError(f"{field.id} 的数量超出范围", field.id, "invalid_quantity")
                quantities[code] = n
        return Answer({"choices": codes, "quantities": quantities}, STATUS_ANSWERED, None)

    if field.kind in ("integer", "number"):
        raw = data.get("value", data.get("number"))
        if isinstance(raw, dict):
            raw = raw.get("value")
        if raw in (None, "") and data.get("choice") is not None:
            # 允许直接选择“不清楚/不适用”等非数值选项
            opt = field.option(str(data["choice"]))
            if opt is None:
                raise ValidationError(
                    f"{field.id} 的选项 {data['choice']!r} 不存在", field.id, "unknown_option")
            if not opt.na:
                raise ValidationError(f"{field.id} 需要填写数值", field.id, "missing")
            return Answer(None, opt.na, opt.code)
        if raw in (None, ""):
            raise ValidationError(f"{field.id} 需要填写数值", field.id, "missing")
        try:
            num = float(raw)
        except (TypeError, ValueError):
            raise ValidationError(f"{field.id} 必须是数字", field.id, "invalid_number")
        if field.kind == "integer" and num != int(num):
            raise ValidationError(f"{field.id} 必须是整数", field.id, "invalid_number")
        if field.min_value is not None and num < field.min_value:
            raise ValidationError(
                f"{field.id} 不能小于 {int(field.min_value)}", field.id, "out_of_range")
        if field.max_value is not None and num > field.max_value:
            raise ValidationError(
                f"{field.id} 不能大于 {int(field.max_value)}", field.id, "out_of_range")
        return Answer(int(num) if field.kind == "integer" else num, STATUS_ANSWERED, None)

    if field.kind == "text":
        raw = data.get("text", data.get("value", ""))
        text = "" if raw is None else str(raw).strip()
        if len(text) > field.text_max_len:
            raise ValidationError(
                f"{field.id} 超过 {field.text_max_len} 字", field.id, "too_long")
        if not text:
            return Answer(None, STATUS_NULL, None)
        return Answer(text, STATUS_ANSWERED, None)

    if field.kind == "matrix":
        cells = data.get("rows") or {}
        if not isinstance(cells, dict):
            raise ValidationError(f"{field.id} 需要行对象", field.id, "invalid")
        expected = {r.code for r in (rows if rows is not None else field.rows)}
        out: dict[str, Any] = {}
        for row_code, cell in cells.items():
            if row_code not in expected:
                raise ValidationError(
                    f"{field.id} 包含未知行 {row_code}", field.id, "unknown_row")
            code = cell.get("code") if isinstance(cell, dict) else cell
            lv = field.level(str(code))
            if lv is None:
                lv = next((x for x in field.levels if x.label == str(code)), None)
            if lv is None:
                raise ValidationError(
                    f"{field.id}.{row_code} 的取值 {code!r} 不存在", field.id, "unknown_option")
            if lv.na:
                out[row_code] = {"code": lv.code, "label": lv.label, "na": lv.na}
            else:
                out[row_code] = {"code": lv.code, "label": lv.label, "na": None,
                                 "ordinal": lv.ordinal}
        return Answer({"rows": out}, STATUS_ANSWERED, None)

    raise ValidationError(f"{field.id} 类型未知：{field.kind}", field.id, "invalid")


def cond_matches(cond: dict, answers: dict[str, Answer]) -> bool:
    """判断跳题条件是否成立。answers 为 field_id -> Answer。"""
    if "all" in cond:
        return all(cond_matches(c, answers) for c in cond["all"])
    if "any" in cond:
        return any(cond_matches(c, answers) for c in cond["any"])
    fid = cond["field"]
    op = cond.get("op", "eq")
    ans = answers.get(fid)
    if op == "answered":
        return bool(ans and ans.is_answered)
    if op == "not_answered":
        return not (ans and ans.is_answered)
    target = cond.get("value")
    if ans is None:
        return False
    if op == "eq":
        return ans.choice_code == target
    if op == "in":
        return ans.choice_code in target
    if op == "neq":
        return ans.choice_code != target
    raise ValueError(f"未知条件操作符 {op}")


def field_visible(field: Field, answers: dict[str, Answer], fields_by_id: dict[str, Field]) -> bool:
    """条件字段是否应当显示/可答。"""
    for dep in _dependencies(field):
        dep_field = fields_by_id.get(dep)
        if dep_field is not None and not field_visible(dep_field, answers, fields_by_id):
            return False
    if not field.conditions:
        return True
    return cond_matches(field.conditions, answers)


def _dependencies(field: Field) -> list[str]:
    deps: list[str] = []

    def walk(cond: dict | None) -> None:
        if not cond:
            return
        if "field" in cond:
            deps.append(cond["field"])
        for key in ("all", "any"):
            for sub in cond.get(key, []) or []:
                walk(sub)

    walk(field.conditions)
    if field.rows_from:
        deps.append(field.rows_from)
    return deps


def required_missing(fields: Iterable[Field], answers: dict[str, Answer],
                     fields_by_id: dict[str, Field]) -> list[str]:
    missing = []
    for f in fields:
        if not f.required:
            continue
        if not field_visible(f, answers, fields_by_id):
            continue
        ans = answers.get(f.id)
        if ans is None or ans.status == STATUS_NULL:
            missing.append(f.id)
    return missing
