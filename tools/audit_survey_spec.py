"""逐字段核对 V2.0 问卷与交接包原文（题干、选项、必填、条件）。

只读：读取 docx 与 app/survey/v2.py，输出差异清单，不修改任何内容。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docx import Document  # noqa: E402

from app.survey import SURVEY  # noqa: E402

DEFAULT_DOCX = Path(r"C:\Users\Administrator\Downloads\宿电智析_DSH完整实施交接包_V2.0.docx")


def spec_tables(docx_path: Path) -> dict[str, dict]:
    doc = Document(str(docx_path))
    out: dict[str, dict] = {}
    for table in doc.tables:
        header = [c.text.strip() for c in table.rows[0].cells]
        if "必填" not in header:
            continue
        i_req = header.index("必填")
        for row in table.rows[1:]:
            cells = [c.text.strip() for c in row.cells]
            fid = cells[0]
            if re.fullmatch(r"[APM]\d{2}", fid):
                out[fid] = {"prompt": cells[1], "options": cells[2],
                            "required": cells[i_req]}
    return out


FREQ_SCALE = ["从不", "很少", "有时", "经常", "几乎总是"]


def split_options(text: str) -> list[str]:
    parts = re.split(r"[；;]", text)
    cleaned = []
    for part in parts:
        part = part.strip()
        part = re.sub(r"^多选[:：]?", "", part).strip()
        part = re.sub(r"^矩阵[:：]?", "", part).strip()
        if part and len(part) <= 24:
            cleaned.append(part)
    return cleaned


def normalize_spec_options(text: str) -> list[str] | None:
    """把交接包里的简写展开成与代码一致的标签。

    * 「1–5」「同上」指第 2.4 节的 1–5 量表；
    * 「1从不」这类带序号的标签去掉序号；
    * 「不使用空调选不适用」「无此类设备选不适用」等价于「不适用」。
    返回 None 表示该题不是可枚举的单选题（矩阵/数值/文本）。
    """
    tokens = [t.strip() for t in re.split(r"[；;]", text) if t.strip()]
    expected: list[str] = []
    uses_scale = False
    for tok in tokens:
        if tok in ("1–5", "1-5", "1—5", "同上"):
            uses_scale = True
            continue
        if tok.endswith("选不适用") and len(tok) <= 20:
            # 「无此类设备选不适用」「不使用空调选不适用」等价于「不适用」
            if "不适用" not in expected:
                expected.append("不适用")
            continue
        if tok.startswith(("矩阵", "多选", "整数", "填写", "非必填")):
            return None
        # 只去掉「1从不」这类量表序号，不能误伤「10–15㎡」「1次」「21:00前」
        label = re.sub(
            r"^[1-5](?=(?:从不|很少|有时|经常|几乎总是|完全不愿意|不太愿意|视情况|比较愿意|非常愿意))",
            "", tok).strip()
        if label and len(label) <= 16:
            expected.append(label)
    if uses_scale:
        expected = [x for x in FREQ_SCALE if x not in expected] + expected
    if not expected:
        return None
    # 去重保序
    seen = set()
    out = []
    for x in expected:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--docx", default=str(DEFAULT_DOCX))
    ap.add_argument("--out", default=str(ROOT / "reports" / "logs" / "survey_spec_audit.json"))
    args = ap.parse_args()
    docx_path = Path(args.docx)
    if not docx_path.exists():
        print(f"交接包不存在：{docx_path}", file=sys.stderr)
        return 2

    spec = spec_tables(docx_path)
    results = []
    prompt_mismatch = []
    required_mismatch = []
    option_notes = []

    for field in SURVEY.fields:
        item = spec.get(field.id)
        if item is None:
            results.append({"id": field.id, "status": "missing_in_spec"})
            prompt_mismatch.append({"id": field.id, "reason": "交接包未找到该字段"})
            continue

        prompt_ok = item["prompt"].strip() == field.prompt.strip()
        if not prompt_ok:
            prompt_mismatch.append({"id": field.id, "spec": item["prompt"],
                                    "code": field.prompt})

        spec_req = item["required"]
        if spec_req.startswith("是"):
            req_ok = field.required is True
        elif spec_req.startswith("否"):
            req_ok = field.required is False
        elif spec_req in ("条件必填", "创建时必填") or "后" in spec_req:
            req_ok = field.required is True and bool(field.conditions)
        elif spec_req == "系统生成":
            req_ok = field.kind == "system" and field.required is False
        else:
            req_ok = None
        if req_ok is False:
            required_mismatch.append({"id": field.id, "spec": spec_req,
                                      "code": field.required,
                                      "conditions": field.conditions})

        opts_ok = None
        note = ""
        if field.kind == "single":
            spec_opts = normalize_spec_options(item["options"])
            code_opts = [o.label for o in field.options]
            if spec_opts is None:
                note = "交接包未逐项列出选项，按题干核对"
            else:
                opts_ok = spec_opts == code_opts
                if not opts_ok:
                    note = f"spec={spec_opts} code={code_opts}"
        elif field.kind == "multi":
            spec_opts = split_options(item["options"])
            code_opts = [o.label for o in field.options]
            missing = [o for o in code_opts if o not in item["options"]]
            opts_ok = not missing
            if missing:
                note = f"选项未出现在 spec 文本中：{missing}"
        else:
            note = "题面为矩阵/数值/文本，按题干核对"

        results.append({
            "id": field.id, "prompt_ok": prompt_ok,
            "required_ok": req_ok, "options_ok": opts_ok, "note": note,
            "kind": field.kind, "required": field.required,
            "n_options": len(field.options), "n_levels": len(field.levels),
        })

    extra = sorted(set(spec) - {f.id for f in SURVEY.fields})
    summary = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "docx": str(docx_path),
        "spec_field_count": len(spec),
        "code_field_count": len(SURVEY.fields),
        "prompt_mismatches": prompt_mismatch,
        "required_mismatches": required_mismatch,
        "extra_in_spec": extra,
        "single_choice_option_mismatches": [
            r for r in results if r.get("options_ok") is False],
        "checked_field_count": len([r for r in results if "prompt_ok" in r]),
        "fields": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "spec_fields": len(spec),
        "code_fields": len(SURVEY.fields),
        "prompt_mismatches": len(prompt_mismatch),
        "required_mismatches": len(required_mismatch),
        "single_option_mismatches": len(summary["single_choice_option_mismatches"]),
        "extra_in_spec": extra,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
