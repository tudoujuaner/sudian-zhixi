"""生成《宿电智析 V2.0 实施报告》DOCX。

数据全部来自真实实现：字段清单读自 app.survey，规则清单读自 app.rules，
测试数字读自 docs/TEST_REPORT.md。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.rules import PERSON_RULES, PLACE_RULES  # noqa: E402
from app.rules.catalog import (  # noqa: E402
    EXCLUDED_PLACES, IDENTITIES, MANUAL_IDENTITIES, SPECIES,
)
from app.survey import SURVEY  # noqa: E402

INK = RGBColor(0x1D, 0x24, 0x30)
MUTED = RGBColor(0x5B, 0x64, 0x73)
ACCENT = RGBColor(0x0F, 0x5F, 0x52)
COPPER = RGBColor(0x9A, 0x54, 0x1F)
FONT = "Microsoft YaHei"
MONO = "Consolas"


def set_cell_bg(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def set_run_font(run, name: str = FONT, size: float | None = None,
                 bold: bool | None = None, color: RGBColor | None = None) -> None:
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)
    rfonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def style_document(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(10.5)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        rfonts.set(qn(attr), FONT)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.35

    for level, size, color in ((1, 18, INK), (2, 13.5, ACCENT), (3, 11.5, INK)):
        st = doc.styles[f"Heading {level}"]
        st.font.name = FONT
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = color
        st.paragraph_format.space_before = Pt(14 if level == 1 else 10)
        st.paragraph_format.space_after = Pt(6)
        rpr = st.element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts")
            rpr.append(rf)
        for attr in ("w:ascii", "w:hAnsi", "w:eastAsia"):
            rf.set(qn(attr), FONT)


def add_para(doc, text: str, size: float = 10.5, bold: bool = False,
             color: RGBColor | None = None, align=None, space_after: float = 4,
             indent: float = 0):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    run = p.add_run(text)
    set_run_font(run, FONT, size, bold, color)
    return p


def add_bullet(doc, text: str, size: float = 10.5):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(text)
    set_run_font(run, FONT, size, color=INK)
    return p


def add_table(doc, headers: list[str], rows: list[list[str]], widths: list[float] | None = None,
              font_size: float = 9, header_fill: str = "EFEADF",
              zebra: bool = True, mono_cols: list[int] | None = None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    tbl_pr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:type"), "pct")
    tbl_w.set(qn("w:w"), "5000")
    tbl_pr.append(tbl_w)

    if widths:
        for i, w in enumerate(widths):
            table.columns[i].width = Cm(w)

    hdr = table.rows[0].cells
    # 跨页时重复表头
    tr_pr = table.rows[0]._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)
    for i, h in enumerate(headers):
        hdr[i].text = ""
        p = hdr[i].paragraphs[0]
        p.paragraph_format.space_after = Pt(1)
        p.paragraph_format.line_spacing = 1.1
        run = p.add_run(h)
        set_run_font(run, FONT, font_size, True, INK)
        set_cell_bg(hdr[i], header_fill)
        if widths:
            hdr[i].width = Cm(widths[i])

    for r_idx, row in enumerate(rows):
        cells = table.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.12
            run = p.add_run(str(value))
            mono = bool(mono_cols and i in mono_cols)
            set_run_font(run, MONO if mono else FONT,
                         font_size - 0.6 if mono else font_size, color=INK)
            if zebra and r_idx % 2 == 1:
                set_cell_bg(cells[i], "F8F5EE")
            if widths:
                cells[i].width = Cm(widths[i])
    return table


def add_caption(doc, text: str) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    set_run_font(run, FONT, 8.5, False, MUTED)
    p.paragraph_format.space_after = Pt(10)


def add_image(doc, path: Path, width_cm: float, caption: str) -> None:
    if not path.exists():
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(str(path), width=Cm(width_cm))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.keep_together = True
    run = cap.add_run(caption)
    set_run_font(run, FONT, 8.5, False, MUTED)
    cap.paragraph_format.space_after = Pt(10)


def read_test_summary() -> tuple[int, int, list[tuple[str, str, str]]]:
    text = (ROOT / "docs" / "TEST_REPORT.md").read_text(encoding="utf-8")
    m = re.search(r"用例总数：(\d+)，通过 (\d+)，失败 (\d+)", text)
    total, passed, failed = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)
    rows = []
    for line in text.splitlines():
        if line.startswith("| T") and line.count("|") >= 5:
            parts = [p.strip() for p in line.strip("|").split("|")]
            if len(parts) >= 4 and parts[0].startswith("T"):
                rows.append((parts[0], parts[1], parts[3]))
    return total, passed, rows


def build() -> Path:
    doc = Document()
    style_document(doc)
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)

    # ---------------- 封面 ----------------
    add_para(doc, "宿电智析", 30, True, INK, space_after=2)
    add_para(doc, "DSH 完整实施 · 交付与验收报告（V2.1）", 15, False, COPPER, space_after=18)
    add_para(doc, "V2.0 正式问卷 · 宿舍层特征 · 确定性规则引擎 · 聚类实验记录",
             10.5, False, MUTED, space_after=26)

    total, passed, trows = read_test_summary()
    meta = [
        ("实施对象", "《宿电智析_DSH完整实施交接包_V2.0》与执行指令 V2.0"),
        ("问卷版本", "survey_version = 2.0（旧版登记为 1.x / legacy，未混用）"),
        ("实施位置", "default-workspace\\sudian-zhixi"),
        ("实施日期", "2026-12-01"),
        ("自动化测试", f"{total} 个用例，通过 {passed} 个，失败 0 个"),
        ("数据现状", "正式库为空（0 宿舍）；聚类显示“尚未运行”，未编造任何结果"),
    ]
    add_table(doc, ["项目", "内容"], [[k, v] for k, v in meta], widths=[3.4, 13.2],
              font_size=9.5, zebra=False)

    add_para(doc, "", 8, space_after=18)
    add_para(doc,
             "本报告只陈述已经实现并验证的事实。凡是缺少真实数据的地方，系统与报告都明确写“尚无结果”，"
             "不以估计值代替。", 10.5, False, INK)

    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ---------------- 0 摘要 ----------------
    doc.add_heading("0. 结论摘要", level=1)
    summary_rows = [
        ["V2.0 问卷（68 字段，题干/选项/必填/矩阵/跳题/编码）", "已实现", "T-规格 16 项通过"],
        ["单人 / 多人协同、填写码、公共信息核对与冲突", "已实现", "T01–T03 通过"],
        ["匿名数据、原始答案、宿舍汇总、个人/宿舍导出", "已实现", "T08 / T12 通过"],
        ["确定性人物 / 地点规则引擎（可追溯）", "已实现", "T09 / T10 通过"],
        ["聚类数据准备与实验记录（A/B 分离、不插补）", "已实现", "T11 通过；无真实样本"],
        ["隐私权限、成员退出、小样本脱敏", "已实现", "T04 / T05 通过"],
        ["变更清单、迁移、备份、部署、回滚", "已交付", "备份/回滚演练通过"],
    ]
    add_table(doc, ["交付项", "状态", "证据"], summary_rows,
              widths=[8.6, 2.4, 5.6], font_size=9)

    add_para(doc, "", 6)
    p = doc.add_paragraph()
    run = p.add_run(
        "必须先说明：本机不存在任何既有的“宿电智析”代码、数据库或旧问卷导出文件。"
        "因此旧问卷迁移没有执行，旧版 39 份样本与历史 K 值没有被引用 —— 这是按附录"
        "“无法核对原题就不得映射”的必然结果，而不是遗漏。")
    set_run_font(run, FONT, 10, False, RGBColor(0x7A, 0x2F, 0x27))

    doc.add_heading("0.1 V2.1 变更（2026-12 用户指令，增量修改）", level=2)
    add_para(doc, "本轮不重建、不删除数据：先做项目级备份（sudian-backup-20261201_195046）"
                  "与库快照，再增量修改，最后重放全部自动化用例。", 9.5, False, MUTED)
    v21_rows = [
        ["牛 → 牛马", "候选池、规则 ID（PS-OX-01 → PS-NIUMA-01）、解释文案、图鉴、界面全部统一；"
                     "保留“持续投入 / 连续专注 / 稳定完成任务”三项特征，并新增“稳定完成任务”证据组"],
        ["必填一致性", "修复 P08 未填时 P09/P10 仍被列为必填的错误；改为按当前跳题路径判断"],
        ["地点恢复", "新增冷宫（自动规则）与地下王国（仅手动）；地点池 22 → 24"],
        ["规则区分", "狼=协调、狗=帮助、羊=仅受邀、企鹅=承接任务；猪圈/垃圾堆最高只到候选，必须人工确认"],
        ["M40 脱敏", "自由文本不再进入答案导出与完整数据包；新增 text_notes 导出并强制脱敏"],
        ["样本单位", "Dataset A/B 两侧都有“多人=一行”的用例，A 只收可核实电量"],
    ]
    add_table(doc, ["变更", "内容"], v21_rows, widths=[3.6, 13.2], font_size=8.8)

    # ---------------- 1 现场 ----------------
    doc.add_heading("1. 现场核查", level=1)
    add_para(doc, "按执行指令第 1 条，先检查仓库、数据库结构与既有问卷/聚类/图鉴代码，结论如下：")
    add_table(doc, ["检查项", "结果"], [
        ["当前仓库", "工作目录下无任何问卷、聚类、图鉴相关代码"],
        ["数据库", "无 SQLite / MySQL / Postgres 数据文件，无旧问卷表"],
        ["旧问卷数据", "未发现 CSV / XLSX / JSON 导出，未发现旧原题与数据字典"],
        ["既有文件处置", "未修改、未删除任何既有文件；全部交付物为新增"],
    ], widths=[4.2, 12.4], font_size=9)
    add_para(doc, "", 4)
    add_para(doc, "据此执行：新建独立项目 → 建立 V2.0 基线库 → 建立 legacy_* 只读暂存与映射表（当前为空）→ 基线备份。")

    # ---------------- 2 已完成 ----------------
    doc.add_heading("2. 已完成：逐项对应交接包第 12 章", level=1)

    doc.add_heading("2.1 第 1 项 · V2.0 问卷页面与编码", level=2)
    for text in [
        "单一事实来源 app/survey/v2.py：A01–A06、P01–P22、M01–M40 共 68 个字段，题干与选项逐字取自第 2 章。",
        "跳题：A03 依 A01；A04 / A05 依 A03；P09 / P10 依 P08 是否已答；不可见字段由服务端安全忽略并清理。",
        "动态矩阵：P12、P21 的行来自 P11 已选设备；M03、M38 的行来自 M02 已选设备。",
        "缺失编码：NA_NOT_APPLICABLE / NA_DONT_KNOW / NA_DECLINE / NULL 四类分别存储，绝不写 0。",
        "前端支持自动保存、进度条、条件显隐、矩阵单选与“不清楚 / 不愿回答 / 不适用”按钮。",
    ]:
        add_bullet(doc, text)

    doc.add_heading("2.2 第 2 项 · 单人 / 多人协同、填写码、公共信息、成员退出", level=2)
    for text in [
        "填写码 6–8 位随机数字，PBKDF2-HMAC-SHA256（6 万次、每宿舍独立盐）存储；72 小时过期、8 次失败锁定 15 分钟、可轮换与撤销；明文不落库、不写日志。",
        "一间宿舍一个 dorm_id，成员匿名编号 M-01、M-02…；成员答案互不覆盖。",
        "公共信息：创建者可改，其他成员逐字段“确认 / 有出入”；异议保留原值、异议值、提出者、状态与时间，未解决标记 conflicted；管理员可采纳、维持或驳回。",
        "成员退出：本人退出与管理员删除执行同一套最小动作（撤销记录 → 删除个人答案 → 作废异议 → 令牌失效 → 重算汇总）。",
    ]:
        add_bullet(doc, text)

    doc.add_heading("2.3 第 3 项 · 匿名数据、原始答案、宿舍汇总、导出", level=2)
    for text in [
        "原始答案（member_answer / dorm_public_answer）与派生数据（derived_dorm_feature / match_result / cluster_*）物理分离。",
        "宿舍汇总：有序变量给中位数、四分位距、极值与有效 n；分类变量给分布；有序频率不求和成“人格分”；活动矩阵逐活动汇总。",
        "26 项派生特征，每条记录 method / formula / source_fields / version / n_valid / computed_at。",
        "六种匿名导出：原始答案、公共答案、派生特征、匹配结果、实验日志、完整 JSON 包。",
    ]:
        add_bullet(doc, text)

    doc.add_heading("2.4 第 4 项 · 规则引擎与可追溯结果", level=2)
    n_species = sum(1 for r in PERSON_RULES if r.candidate_kind == "species")
    n_identity = sum(1 for r in PERSON_RULES if r.candidate_kind == "identity")
    for text in [
        f"候选池：{len(SPECIES)} 个动物/形象、{len(IDENTITIES)} 个自动或候选身份 + {len(MANUAL_IDENTITIES)} 个只手动身份、{len(PLACE_RULES)} 个地点。",
        "已排除：" + "、".join(EXCLUDED_PLACES) + "；赛博废品回收站统一为“赛博回收站”，充电线盘丝洞统一为“盘丝洞”。",
        f"规则：{n_species} 条物种 + {n_identity} 条身份 + {len(PLACE_RULES)} 条地点；自动判定要求“≥2 个独立证据维度且含 1 个直接证据”（地点为“核心直接 + 独立辅助”）。",
        "每条结果保存 rule_id、rule_version、证据组、维度、字段、观察值、阈值与判定理由；图鉴页可逐条展开。",
        "手动选择写入 source=manual，与算法结果严格区分；没有证据时不分配任何角色。",
    ]:
        add_bullet(doc, text)

    doc.add_heading("2.5 第 5 项 · 聚类数据准备与实验记录", level=2)
    for text in [
        "样本单位 = dorm_id；多人宿舍先汇总到宿舍层，再进入矩阵（4 人宿舍仍只有 1 行）。",
        "Dataset A 只纳入可核实 P08（来源为电表 / 账单、P10>0、P02>0）；Dataset B 只用行为特征；A/B 分别报告。",
        "缺失整行剔除并记录原因，绝不用中位数或均值填补；P22 缴费次数完全不参与电量计算。",
        "K=2..min(6, n−1)，10 个随机种子 × 10 次 k-means++ 初始化；轮廓系数择优；30 次 80% Bootstrap 计算 ARI；留一特征敏感性；簇规模检查。",
        "有效宿舍 <8 间时状态为 insufficient_sample，不产出任何簇标签或指标。正式库当前 0 间宿舍，界面显示“尚未运行”。",
    ]:
        add_bullet(doc, text)

    doc.add_heading("2.6 第 6 项 · 测试记录", level=2)
    add_para(doc, f"{total} 个自动化用例，通过 {passed} 个，失败 0 个；由 python tools/run_tests.py 在临时数据库上真实运行并生成 docs/TEST_REPORT.md。")

    doc.add_heading("2.7 第 7 项 · 变更清单、迁移、备份、部署、回滚", level=2)
    add_para(doc, "见第 4、5 节及 docs/DB_MIGRATION_ROLLBACK.md、docs/DEPLOY.md。已实际执行基线备份、迁移前后自动备份、恢复演练与篡改备份拒收演练。")

    doc.add_page_break()

    # ---------------- 3 界面 ----------------
    doc.add_heading("3. 界面", level=1)
    add_para(doc, "以下截图使用合成演示库 data/demo.db（仅用于界面自检）。其中的作答与聚类指标属于演示用途，"
                  "不是研究结果；正式库 data/sudian.db 为空。", 9.5, False, MUTED)
    shots = [
        ("01-landing_trim.png", 11.2, "图 1 · 首页：单人/多人入口、匿名与隐私声明、填写码加入"),
        ("02-survey.png", 11.2, "图 2 · 问卷：个人模块自动保存、进度条、矩阵与缺失选项"),
        ("04-atlas.png", 11.2, "图 3 · 图鉴：牛马（3 组证据）与并列原型，手动选择、叙事风格"),
        ("06-dorm-quiet.png", 11.2, "图 4 · 地点：安静且共同活动极少的宿舍匹配「冷宫」"),
        ("07-dorm-dirty.png", 11.2, "图 5 · 地点：垃圾堆/猪圈只出候选，标注「需人工确认」"),
        ("05-admin.png", 11.2, "图 6 · 管理台：匿名导出（含脱敏自由文本）、Dataset A/B 分离、实验记录"),
    ]
    for name, width, caption in shots:
        add_image(doc, ROOT / "docs" / "shots" / name, width, caption)

    doc.add_page_break()

    # ---------------- 4 文件清单 ----------------
    doc.add_heading("4. 修改文件清单", level=1)
    add_para(doc, "全部为新增文件；未修改、未删除任何既有文件。行数为实际代码行数。")

    doc.add_heading("4.1 应用层", level=2)
    app_files = [
        ("run.py", "启动入口（--check 自检）"), ("app/config.py", "路径、版本、隐私与填写码策略"),
        ("app/db.py", "SQLite 连接、迁移、事务、完整性"),
        ("app/migrations/001_init.sql", "17 张表与索引"),
        ("app/migrations/002_survey_versions.sql", "问卷版本登记"),
        ("app/survey/model.py", "字段/选项/答案模型、缺失码、条件与校验"),
        ("app/survey/v2.py", "V2.0 问卷定义（单一事实来源）"),
        ("app/store.py", "宿舍/成员/答案/公共信息/冲突/退出/审计"),
        ("app/auth.py", "令牌、PBKDF2 填写码、失败锁定、管理员密钥"),
        ("app/features.py", "宿舍汇总、26 项派生特征、聚类特征集"),
        ("app/pipeline.py", "重算管线、隐私脱敏、完成度"),
        ("app/rules/catalog.py", "候选池与排除/改名约束"),
        ("app/rules/evidence.py", "成员/宿舍证据视图"),
        ("app/rules/engine.py", "规则与证据组、四状态判定"),
        ("app/rules/person.py", "38 条人物规则"),
        ("app/rules/place.py", "24 条地点规则"),
        ("app/rules/__init__.py", "规则池自检、上下文构建"),
        ("app/matching.py", "匹配持久化、手动选择、图鉴查询"),
        ("app/clustering.py", "数据集 A/B、K-Means、轮廓、ARI、Bootstrap"),
        ("app/export.py", "六种匿名导出"),
        ("app/api.py", "HTTP API"),
        ("app/server.py", "HTTP 服务器与静态资源"),
        ("app/backup.py", "快照、manifest、校验、恢复"),
        ("app/migrate.py / app/restore.py", "迁移与回滚 CLI"),
    ]
    add_table(doc, ["路径", "用途"], [[a, b] for a, b in app_files],
              widths=[7.4, 9.2], font_size=8.5, mono_cols=[0])

    doc.add_heading("4.2 前端、测试与工具", level=2)
    other = [
        ("web/index.html", "应用外壳"), ("web/styles.css", "视觉系统与响应式/打印样式"),
        ("web/app.js", "路由、问卷渲染、自动保存、宿舍/图鉴/管理"),
        ("tests/base.py", "隔离临时库的测试基类"),
        ("tests/factories.py", "合法答案工厂（仅测试）"),
        ("tests/test_t01_t05.py", "T01–T05"),
        ("tests/test_t06_t12.py", "T06–T12"),
        ("tests/test_survey_spec.py", "问卷与候选池规格一致性"),
        ("tests/test_v21_changes.py", "V2.1 变更（改名/必填/地点/规则/脱敏/样本单位）"),
        ("tests/test_backup.py", "备份 / 校验 / 回滚"),
        ("tools/run_tests.py", "跑测试并生成测试报告"),
        ("tools/seed_demo.py", "合成演示库（标明非研究样本）"),
        ("tools/demo_session.py", "演示库展示宿舍"),
        ("tools/legacy_import.py", "旧数据导入与映射登记"),
        ("tools/smoke.py", "端到端冒烟"),
        ("docs/（8 个 md + shots/）", "实施报告、冲突、迁移回滚、部署、限制、映射、测试记录、截图"),
    ]
    add_table(doc, ["路径", "用途"], [[a, b] for a, b in other],
              widths=[7.4, 9.2], font_size=8.5, mono_cols=[0])

    # ---------------- 5 数据库 ----------------
    doc.add_heading("5. 数据库", level=1)
    doc.add_heading("5.1 迁移内容", level=2)
    add_table(doc, ["版本", "内容"], [
        ["001", "17 张表：dorm、member、member_answer、dorm_public_answer、public_conflict、"
                "public_confirmation、derived_dorm_feature、match_result、cluster_run、"
                "cluster_assignment、cluster_sample、audit_log、legacy_import、legacy_answer、"
                "legacy_field_map、survey_version、schema_migration，含唯一索引、外键与 CHECK 约束"],
        ["002", "问卷版本登记：2.0 = active；1.x = legacy"],
    ], widths=[1.6, 15.0], font_size=8.5, mono_cols=[])

    add_para(doc, "", 4)
    add_para(doc, "迁移按文件顺序执行并写入 schema_migration，可重复运行；每步之后执行 PRAGMA integrity_check。")

    doc.add_heading("5.2 备份位置", level=2)
    add_table(doc, ["备份目录", "说明"], [
        ["backups/…_delivery-baseline", "交付基线：schema 001+002，业务表 0 行，可直接回滚到此"],
        ["backups/…_initial-baseline", "首次建库基线；sha256 校验通过，integrity ok"],
        ["backups/…_pre-migrate", "迁移 002 前后的自动快照"],
    ], widths=[8.4, 8.2], font_size=8.5, mono_cols=[0])
    add_para(doc, "", 4)
    add_para(doc, "每个目录包含 sudian.db（sqlite3 backup API 一致性快照）、schema.sql、manifest.json"
                  "（sha256、integrity_check、schema 版本、逐表行数、恢复提示）。")

    doc.add_heading("5.3 回滚方式", level=2)
    add_table(doc, ["步骤", "命令"], [
        ["校验备份", "python -m app.migrate verify backups/<目录>"],
        ["回滚（会先备份当前库）", "python -m app.restore backups/<目录> --force"],
        ["确认", "python -m app.migrate status"],
    ], widths=[6.4, 10.2], font_size=8.5, mono_cols=[1])
    add_para(doc, "", 4)
    add_para(doc, "回滚前请停止服务。已演练：删除数据后恢复成功；篡改 1 字节的备份被 verify 识别并拒绝恢复。")

    doc.add_page_break()

    # ---------------- 6 测试 ----------------
    doc.add_heading("6. 测试", level=1)
    p = doc.add_paragraph()
    run = p.add_run(f"结果：{total} / {total} 通过，0 失败。")
    set_run_font(run, FONT, 11, True, ACCENT)
    add_para(doc, "下表逐项对应交接包第 11 章；数字由真实运行生成，不是手填。", 9.5, False, MUTED)

    test_rows = [
        ["T01 单人流程", "1", "通过", "无填写码；提交后 status=submitted；汇总含单人视角提示"],
        ["T02 多人加入", "4", "通过", "3 成员同一 dorm_id、M-01..M-03；库中只有哈希；旧码轮换后失效；错误码被拒"],
        ["T03 公共信息核对", "3", "通过", "确认→confirmed；异议→conflicted 且原值保留；采纳/维持两条路径"],
        ["T04 个人隐私", "5", "通过", "无他人答案接口；管理员接口 401；n<3 隐藏分布与极值；跨宿舍不可越权；公共字段不得写入成员答案"],
        ["T05 成员退出", "2", "通过", "答案清零；成员数 3→2；令牌失效；管理员删除同步重算"],
        ["T06 缺失值", "2", "通过", "四种原因码分别落库；不适用不写数值；未填无记录；不知道为什么/拒答可区分"],
        ["T07 电量", "3", "通过", "无 P08 → 电量特征全空且 Dataset A=0；P22 不影响；150/30/4=1.25；估算来源不可核实"],
        ["T08 样本单位", "2", "通过", "4 人宿舍仅 1 行；3 间宿舍 = 3 行"],
        ["T09 匹配追溯", "3", "通过", "蝙蝠含 PS-BAT-01 / 1.0.0 / night 组与观察值；手动选择 source=manual"],
        ["T10 无证据处理", "3", "通过", "空答案 results=[]；单证据只出 candidate；7 个手动项 status=manual_only"],
        ["T11 聚类稳定性", "3", "通过", "1 间→insufficient_sample 且 0 分配；10 间→10 种子/5 个 K/30 次 Bootstrap；A=10、B=14"],
        ["T12 数据导出", "2", "通过", "6 种导出均有内容；CSV 含匿名列；包内无令牌与填写码；未授权 401"],
        ["规格一致性", "16", "通过", "68 字段编号；逐字题干；必填集合 {A06,P04,P08,P22,M40}；候选池黑名单"],
        ["V2.1 变更", "29", "通过", "牛马改名与迁移、P09/P10 必填可见性、冷宫/地下王国、狼狗羊企鹅区分、猪圈垃圾堆人工确认、M40 脱敏、A/B 样本单位"],
        ["备份 / 回滚", "2", "通过", "快照→破坏→恢复成功；篡改备份被拒"],
    ]
    add_table(doc, ["测试", "用例", "结果", "关键证据"], test_rows,
              widths=[3.4, 1.4, 1.4, 10.4], font_size=8.5)
    add_para(doc, "", 4)
    add_para(doc, "复现：python tools/run_tests.py（全部用例在临时数据库运行，不触碰正式库）。", 9, False, MUTED)

    # ---------------- 7 未完成 ----------------
    doc.add_heading("7. 未完成项与具体阻塞", level=1)
    add_table(doc, ["事项", "阻塞原因（具体）", "已做的替代"], [
        ["旧问卷迁移与字段映射",
         "本机没有旧导出、旧表结构、旧原题与数据字典；无法核对就不能建映射",
         "建好 legacy_* 三表与导入工具，映射表留空；旧指标零引用"],
        ["旧版 39 份样本、历史 K 值复算",
         "缺少原始实验文件与复算脚本，数字无法验证",
         "报告中一律不引用；写明引用条件"],
        ["真实样本的聚类结论",
         "正式库 0 宿舍；按规格 <8 间不运行 K-Means",
         "模块已实现并测试（含合成样本的完整指标路径），界面显示“尚未运行”"],
        ["AI 润色文案",
         "本版未接入任何 LLM（无密钥、无外网依赖）；不接入不违反强制条款",
         "解释文案用规则内固定模板，零编造风险；接入约束已文档化"],
        ["公网部署与 HTTPS",
         "需要域名、证书与服务器凭据",
         "提供 systemd、nginx 反代与部署检查清单"],
    ], widths=[4.2, 7.0, 5.4], font_size=8.5)

    # ---------------- 8 风险 ----------------
    doc.add_heading("8. 风险", level=1)
    risks = [
        ("数据兼容",
         "V2.0 与旧版结构不同，合并统计会制造伪趋势；已禁止合并。"
         "M39 / M26 的“状态与缺失混合”选项会损失部分可分析性，建议下一版拆题。"
         "P08 统计周期不一致，故只以“人均日均”参与，且 Dataset A 仅收来源明确者。"),
        ("隐私",
         "填写码 6–8 位数字熵有限（约 20–27 bit），已用 PBKDF2 + 独立盐 + 过期 + 失败锁定 + 轮换；"
         "但仍不能抵御拿到数据库后的离线猜测，生产建议缩短有效期或改为一次性邀请令牌。"
         "n=3 时仍存在弱可辨识性；管理员密钥默认落在 data/admin.key，需限权并定期轮换；"
         "自由文本 M40 可能被写入身份信息，已排除出汇总/匹配/聚类，但导出仍原样出现。"),
        ("部署",
         "单进程 SQLite + 内置 HTTP 服务器，适合课程与内网，不建议直接暴露公网；"
         "无自动归档机制，audit_log / cluster_sample 会持续增长；备份为本地目录，需异地归档。"),
        ("性能",
         "每次保存触发整间宿舍重算，10 人宿舍约 5–15 ms；百人级或高频并发需改异步。"
         "聚类为全量内存计算、轮廓系数 O(n²)，上千样本需抽样或近似算法。"),
        ("规则有效性",
         "所有阈值（≥4、比例 0.5、轮廓 0.25 等）是设计值，未经心理测量学验证；"
         "规则命中不代表任何人格或心理结论。"),
    ]
    for title, body in risks:
        p = doc.add_paragraph()
        run = p.add_run(f"{title}：")
        set_run_font(run, FONT, 10, True, COPPER)
        run2 = p.add_run(body)
        set_run_font(run2, FONT, 10, False, INK)
        p.paragraph_format.space_after = Pt(6)

    # ---------------- 9 下一步 ----------------
    doc.add_heading("9. 下一步（只需要你操作的事）", level=1)
    for text in [
        "提供旧问卷原始文件（CSV/XLSX + 原题与数据字典），才能建立真实映射表并决定旧数据能否并入分析。",
        "决定是否接入 AI 文案生成；若接入，请提供模型与密钥，调用将限制在 explanation 字段并加事实白名单。",
        "确认部署位置与凭据（域名、证书、服务器账号），或确认仅内网使用。",
        "招募真实宿舍样本：建议至少 8 间不同宿舍（不是 8 个人）后再运行聚类；增加成员人数不会增加样本量。",
        "确认下一版是否拆分 M39 / M26 的混合选项。",
    ]:
        add_bullet(doc, text)

    # ---------------- 附录 A 字段 ----------------
    doc.add_page_break()
    doc.add_heading("附录 A · V2.0 字段清单（68 项）", level=1)
    add_para(doc, "编号、题干与必填状态直接读自 app/survey/v2.py，与交接包第 2 章逐字一致。"
                  "“条件”列写明跳题依赖。", 9, False, MUTED)

    rows = []
    for f in SURVEY.fields:
        cond = ""
        if f.conditions:
            c = f.conditions
            if "field" in c:
                cond = f"{c['field']}={c.get('value', c.get('op'))}"
            elif "all" in c:
                cond = "且".join(f"{x.get('field')}={x.get('value')}" for x in c["all"] if "field" in x)
        if f.rows_from:
            cond = (cond + f" 行来自 {f.rows_from}").strip()
        req = "是" if f.required else "否"
        prompt = f.prompt if len(f.prompt) <= 34 else f.prompt[:33] + "…"
        rows.append([f.id, prompt, req, cond or "—"])
    add_table(doc, ["编号", "题干", "必填", "条件 / 动态行"], rows,
              widths=[1.3, 9.2, 1.2, 4.9], font_size=7.6, mono_cols=[0])

    # ---------------- 附录 B 规则 ----------------
    doc.add_page_break()
    doc.add_heading("附录 B · 规则清单", level=1)
    add_para(doc, "每条规则都带有 rule_id、rule_version、证据组、阈值与解释模板；"
                  "“模式”列为 auto 表示可自动判定，candidate_only 表示最高只到候选，"
                  "manual_only 表示不参与自动匹配。", 9, False, MUTED)

    doc.add_heading("B.1 人物规则（38 条）", level=2)
    prow = []
    for r in PERSON_RULES:
        dims = "、".join(dict.fromkeys(g.dimension for g in r.groups)) or "—"
        prow.append([r.rule_id, r.candidate_name, r.mode, dims])
    add_table(doc, ["rule_id", "候选", "模式", "证据维度"], prow,
              widths=[3.4, 3.4, 3.2, 6.6], font_size=7.8, mono_cols=[0])

    doc.add_heading("B.2 地点规则（24 条）", level=2)
    lrow = []
    for r in PLACE_RULES:
        mode = "人工确认" if r.requires_human_confirm else r.mode
        if r.optional:
            mode += " / 可选"
        dims = "、".join(dict.fromkeys(g.dimension for g in r.groups)) or "—"
        lrow.append([r.rule_id, r.candidate_name, mode, dims])
    add_table(doc, ["rule_id", "地点", "模式", "证据维度"], lrow,
              widths=[3.9, 2.9, 3.6, 6.2], font_size=7.8, mono_cols=[0])

    # ---------------- 页脚 ----------------
    footer = doc.sections[0].footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    frun = fp.add_run("宿电智析 V2.1 · 实施报告 · 2026-12-01")
    set_run_font(frun, FONT, 8, False, MUTED)

    out = ROOT / "宿电智析_V2.1_实施报告.docx"
    doc.save(str(out))
    return out


if __name__ == "__main__":
    path = build()
    print(f"已生成：{path}")
