"""运行全部测试并生成 docs/TEST_REPORT.md（真实结果，不手写）。

用法：python tools/run_tests.py
"""

from __future__ import annotations

import io
import platform
import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ACCEPTANCE = {
    "T01": "单人流程：匿名宿舍创建、P/M 填写、提交、single 视角标记",
    "T02": "多人加入：随机码、同一 dorm_id、哈希存储、轮换失效、错误码拒绝",
    "T03": "公共信息核对：确认、异议、保留原值、采纳更正、非创建者禁止编辑",
    "T04": "个人隐私：他人逐题答案不可读、管理员鉴权、小样本隐藏、跨宿舍隔离",
    "T05": "成员退出：答案清除、汇总重算、令牌失效、管理员删除",
    "T06": "缺失值：不知道/不愿回答/不适用/未填写分别存储，不转 0",
    "T07": "电量：不插补、P22 不参与电量、可核实来源判定、人均日耗计算",
    "T08": "样本单位：多人填写仍只有一行宿舍样本",
    "T09": "匹配追溯：规则号、版本、证据组、直接/辅助、触发字段与观察值",
    "T10": "无证据处理：空答案不产生结果、弱证据只给候选、手动项永不自动匹配",
    "T11": "聚类稳定性：种子敏感性、Bootstrap ARI、K 比较、样本不足记录",
    "T12": "数据导出：四类导出可用、匿名 ID、无令牌/填写码泄漏",
}

GROUPS = {
    "T01": "T01 单人流程", "T02": "T02 多人加入", "T03": "T03 公共信息核对",
    "T04": "T04 个人隐私", "T05": "T05 成员退出", "T06": "T06 缺失值",
    "T07": "T07 电量", "T08": "T08 样本单位", "T09": "T09 匹配追溯",
    "T10": "T10 无证据处理", "T11": "T11 聚类稳定性", "T12": "T12 数据导出",
    "SurveyDefinitionTest": "规格一致性 · 问卷 V2.0",
    "CatalogTest": "规格一致性 · 候选池与规则结构",
    "BackupRestoreTest": "备份 / 校验 / 回滚",
    "NiumaRenameTest": "V2.1 · 牛马改名",
    "RequiredVisibilityTest": "V2.1 · 必填一致性",
    "RestoredPlacesTest": "V2.1 · 冷宫 / 地下王国",
    "RoleDistinctionTest": "V2.1 · 狼狗羊企鹅区分",
    "DirtyPlaceConfirmTest": "V2.1 · 猪圈 / 垃圾堆人工确认",
    "FreeTextPrivacyTest": "V2.1 · M40 自由文本脱敏",
    "DatasetUnitTest": "V2.1 · 聚类样本单位",
    "NiumaRuleTest": "规则场景 · 牛马",
    "WolfRuleTest": "规则场景 · 狼",
    "DogRuleTest": "规则场景 · 狗",
    "SheepRuleTest": "规则场景 · 羊",
    "PenguinRuleTest": "规则场景 · 企鹅",
    "ManualOnlyIdentityTest": "规则场景 · 身份仅手动",
    "GoofOffRuleTest": "规则场景 · 摸鱼大师",
    "SingerRuleTest": "规则场景 · 流浪歌手",
    "SweepingMonkRuleTest": "规则场景 · 扫地僧",
    "DirtyPlaceRuleTest": "规则场景 · 猪圈/垃圾堆人工确认",
    "ColdPalaceRuleTest": "规则场景 · 冷宫",
    "UndergroundKingdomTest": "规则场景 · 地下王国",
    "PlaceCatalogTest": "规则场景 · 地点池",
}


class Collector(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records: list[dict] = []
        self._start: dict[str, float] = {}

    def startTest(self, test):
        self._start[str(test)] = time.perf_counter()
        super().startTest(test)

    def _finish(self, test, status, detail=""):
        cls = type(test).__name__
        key = next((k for k in ACCEPTANCE if cls.startswith(k)), cls)
        self.records.append({
            "group": key,
            "class": cls,
            "name": str(test).split(".")[-1],
            "doc": (test.shortDescription() or "").strip(),
            "status": status,
            "detail": detail,
            "seconds": round(time.perf_counter() - self._start.get(str(test), time.perf_counter()), 3),
        })

    def addSuccess(self, test):
        super().addSuccess(test)
        self._finish(test, "passed")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._finish(test, "failed", self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self._finish(test, "error", self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._finish(test, "skipped", reason)


def main() -> int:
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    stream = io.StringIO()
    runner = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=Collector)
    result = runner.run(suite)

    recs = result.records
    total = len(recs)
    passed = sum(1 for r in recs if r["status"] == "passed")
    failed = sum(1 for r in recs if r["status"] in ("failed", "error"))

    lines: list[str] = []
    lines.append("# 测试记录（自动生成）\n")
    lines.append(f"- 生成时间：{datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}")
    lines.append(f"- 运行环境：Python {platform.python_version()} · {platform.system()} {platform.release()}")
    lines.append(f"- 用例总数：{total}，通过 {passed}，失败 {failed}")
    lines.append("- 说明：本文件由 `python tools/run_tests.py` 生成，数字来自真实运行，不是手填。\n")

    lines.append("## 验收测试对照（交接包第 11 章）\n")
    lines.append("| 测试ID | 验收内容 | 用例数 | 结果 |")
    lines.append("|---|---|---|---|")
    for tid, desc in ACCEPTANCE.items():
        subset = [r for r in recs if r["group"] == tid]
        ok = subset and all(r["status"] == "passed" for r in subset)
        lines.append(f"| {tid} | {desc} | {len(subset)} | {'通过' if ok else '未通过'} |")

    lines.append("\n## 其他测试\n")
    lines.append("| 组 | 用例数 | 结果 |")
    lines.append("|---|---|---|")
    for key, label in GROUPS.items():
        if key in ACCEPTANCE:
            continue
        subset = [r for r in recs if r["group"] == key]
        ok = subset and all(r["status"] == "passed" for r in subset)
        lines.append(f"| {label} | {len(subset)} | {'通过' if ok else '未通过'} |")

    lines.append("\n## 明细\n")
    lines.append("| 组 | 用例 | 结果 | 耗时(s) |")
    lines.append("|---|---|---|---|")
    for r in recs:
        mark = {"passed": "✅ 通过", "failed": "❌ 失败", "error": "❌ 错误",
                "skipped": "⏭ 跳过"}.get(r["status"], r["status"])
        lines.append(f"| {r['group']} | `{r['name']}` | {mark} | {r['seconds']} |")

    if failed:
        lines.append("\n## 失败详情\n")
        for r in recs:
            if r["status"] in ("failed", "error"):
                lines.append(f"### {r['class']}.{r['name']}\n")
                lines.append("```")
                lines.append(r["detail"][-2000:])
                lines.append("```\n")

    lines.append("\n## 复现方式\n")
    lines.append("```")
    lines.append("python tools/run_tests.py          # 生成本文件")
    lines.append("python -m unittest discover -s tests -t . -v")
    lines.append("```\n")
    lines.append("测试全部在临时数据库上运行，不会触碰 `data/sudian.db`。")

    out = ROOT / "docs" / "TEST_REPORT.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(stream.getvalue()[-3000:])
    print(f"写入 {out}：{total} 用例，通过 {passed}，失败 {failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
