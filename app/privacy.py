"""自由文本的隐私处理。

M40 是唯一的自由文本题，最容易被填写者写入手机号、学号、姓名或门牌号。
规格要求“所有导出文件使用匿名 ID”“不采集真实姓名、学号、手机号、精确门牌号”。

因此：
* 标准答案导出（answers）**不包含 M40 原文**；
* 完整数据包（bundle）同样剔除 M40；
* 若研究者确实需要文本，只能走专门的 text_notes 导出，且导出前强制脱敏；
* 脱敏只做可判定的模式（手机号、身份证、邮箱、QQ/微信、长数字串），
  无法可靠识别的姓名/地址仍可能残留，必须在导出文件中保留提示行。
"""

from __future__ import annotations

import re

FREE_TEXT_FIELDS: frozenset[str] = frozenset({"M40"})

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("身份证", re.compile(r"(?<![0-9A-Za-z])\d{17}[0-9Xx](?![0-9A-Za-z])")),
    ("手机号", re.compile(r"(?<![0-9])1[3-9]\d{9}(?![0-9])")),
    ("邮箱", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("社交账号", re.compile(r"(?:QQ|qq|微信|wechat|WeChat|Wechat)\s*[:：]?\s*[A-Za-z0-9_-]{5,20}")),
    ("长数字串", re.compile(r"(?<![0-9])\d{7,}(?![0-9])")),
)

REDACTION_NOTE = ("自由文本已脱敏：手机号/身份证/邮箱/社交账号/长数字串已替换为占位符；"
                  "姓名、地址等无法可靠识别的信息仍可能残留，使用前须人工复核。")


def redact_pii(text: str | None) -> tuple[str, dict[str, int]]:
    """返回 (脱敏文本, 各类型命中次数)。"""
    if not text:
        return "", {}
    out = str(text)
    counts: dict[str, int] = {}
    for label, pattern in _PATTERNS:
        def _sub(match: re.Match, label: str = label) -> str:
            counts[label] = counts.get(label, 0) + 1
            return f"[已脱敏:{label}]"
        out = pattern.sub(_sub, out)
    return out, counts


def contains_pii(text: str | None) -> bool:
    if not text:
        return False
    return any(pattern.search(str(text)) for _label, pattern in _PATTERNS)
