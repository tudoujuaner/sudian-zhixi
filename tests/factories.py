"""测试用答案工厂：生成完整、合法的问卷答案。

这些数据只用于自动化测试，不会写入正式数据库。
"""

from __future__ import annotations

from app.survey import SURVEY

M21_ROWS = [r.code for r in SURVEY.field("M21").rows]
M33_ROWS = [r.code for r in SURVEY.field("M33").rows]


def public_answers(**overrides) -> dict:
    base = {
        "P01": {"value": 4},
        "P02": {"value": 4},
        "P03": {"value": 30},
        "P04": {"choice": "10to15"},
        "P05": {"choice": "yes"},
        "P06": {"choice": "wall"},
        "P07": {"choice": "range"},
        "P08": {"value": 150.0},
        "P09": {"choice": "meter"},
        "P10": {"value": 30},
        "P11": {"choices": ["ac", "fridge", "router"], "quantities": {"ac": 1, "router": 1}},
        "P12": {"rows": {
            "ac": {"code": "in_use"},
            "fridge": {"code": "standby"},
            "router": {"code": "in_use"},
        }},
        "P13": {"choice": "yes_enforced"},
        "P14": {"choices": ["rest", "study", "fun"]},
        "P15": {"choice": "some"},
        "P16": {"choice": "batch"},
        "P17": {"choice": "quiet"},
        "P18": {"choice": "zoning"},
        "P19": {"choice": "4to6"},
        "P20": {"choice": "mid"},
        "P21": {"rows": {
            "ac": {"code": "daily"},
            "fridge": {"code": "several_week"},
            "router": {"code": "daily"},
        }},
        "P22": {"choice": "2"},
    }
    base.update(overrides)
    return base


def member_answers(devices: list[str] | None = None, **overrides) -> dict:
    devices = devices or ["laptop", "phone", "desktop"]
    rows_m03 = {d: {"code": "often"} for d in devices}
    rows_m38 = {d: {"code": "daily"} for d in devices}
    base = {
        "M01": {"value": 28},
        "M02": {"choices": devices, "quantities": {}},
        "M03": {"rows": rows_m03},
        "M04": {"choice": "4"},
        "M05": {"choice": "3"},
        "M06": {"choice": "3"},
        "M07": {"choice": "5"},
        "M08": {"choice": "3"},
        "M09": {"choice": "3"},
        "M10": {"choice": "2"},
        "M11": {"choice": "2"},
        "M12": {"choice": "3"},
        "M13": {"choice": "3"},
        "M14": {"choice": "3"},
        "M15": {"choice": "2"},
        "M16": {"choice": "4"},
        "M17": {"choice": "3"},
        "M18": {"choice": "3"},
        "M19": {"choice": "4"},
        "M20": {"choice": "3"},
        "M21": {"rows": {row: {"code": "2"} for row in M21_ROWS}},
        "M22": {"choices": ["bed", "desk", "shared_area"]},
        "M23": {"choice": "3"},
        "M24": {"choice": "partial"},
        "M25": {"choice": "3"},
        "M26": {"choice": "1to3"},
        "M27": {"choice": "3"},
        "M28": {"choice": "3"},
        "M29": {"choice": "1h"},
        "M30": {"choice": "3"},
        "M31": {"choice": "3"},
        "M32": {"choice": "31to60"},
        "M33": {"rows": {row: {"code": "3"} for row in M33_ROWS}},
        "M34": {"choice": "few_areas"},
        "M35": {"choice": "3"},
        "M36": {"choice": "monthly1"},
        "M37": {"choice": "mostly"},
        "M38": {"rows": rows_m38},
        "M39": {"choice": "23to24"},
    }
    base.update(overrides)
    return base


def night_profile(**overrides) -> dict:
    """夜间型成员：应触发蝙蝠候选/匹配。"""
    base = {
        "M08": {"choice": "5"},
        "M09": {"choice": "5"},
        "M11": {"choice": "4"},
        "M39": {"choice": "after01"},
    }
    base.update(overrides)
    return member_answers(**base)


def organizer_profile(**overrides) -> dict:
    """组织型成员：应触发狼/掌门候选。"""
    rows = {row: {"code": "4"} for row in M33_ROWS}
    rows["coordinate"] = {"code": "5"}
    rows["initiate"] = {"code": "5"}
    base = {
        "M33": {"rows": rows},
        "M23": {"choice": "5"},
    }
    base.update(overrides)
    return member_answers(**base)


def messy_dorm(**overrides) -> dict:
    base = {
        "P15": {"choice": "messy"},
        "P16": {"choice": "pile"},
        "P17": {"choice": "loud"},
    }
    base.update(overrides)
    return public_answers(**base)
