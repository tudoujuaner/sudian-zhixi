"""人物图鉴规则（交接包 6.2 / 6.3）。

每名成员单独匹配。所有规则只使用问卷已采集字段，阈值写死在规则里，
并注明“直接证据 / 辅助证据”。同一证据组最多计一次；夜间行为被合并成
一个证据组（M08–M11 取最大），避免近义题目重复累计。
"""

from __future__ import annotations

from .engine import EvidenceGroup, Rule

# ------------------------------------------------------------------ 取值助手


def _ge(m, fid: str, t: float) -> dict:
    v = m.o(fid)
    return {"hit": v is not None and v >= t, "value": v, "threshold": f"≥{t}",
            "missing": v is None}


def _le(m, fid: str, t: float) -> dict:
    v = m.o(fid)
    return {"hit": v is not None and v <= t, "value": v, "threshold": f"≤{t}",
            "missing": v is None}


def _choice_in(m, fid: str, codes: set[str]) -> dict:
    v = m.c(fid)
    return {"hit": v in codes, "value": v, "allowed": sorted(codes)}


def _night_max(m) -> dict:
    vals = {}
    for fid in ("M08", "M09", "M11"):
        v = m.o(fid)
        if v is not None:
            vals[fid] = v
    hi = max(vals.values()) if vals else None
    return {"hit": hi is not None and hi >= 4, "value": hi, "threshold": "≥4",
            "items": vals, "note": "M08–M11 合为一个夜间证据组，只计一次"}


def _coop_ge(m, row: str, t: float) -> dict:
    v = m.coop(row)
    return {"hit": v is not None and v >= t, "value": v, "threshold": f"≥{t}",
            "item": row}


def _areas_n(m, t: int) -> dict:
    n = len(m.areas())
    return {"hit": n >= t, "value": n, "threshold": f"≥{t} 个区域"}


def _act_days(m, row: str, t: float) -> dict:
    v = m.act(row)
    return {"hit": v is not None and v >= t, "value": v,
            "threshold": f"≥{t} 天/周", "activity": row}


def _has_area(m, code: str) -> dict:
    return {"hit": code in m.areas(), "value": sorted(m.areas()), "required": code}


def _device_count(m, t: int) -> dict:
    n = m.device_count()
    return {"hit": n >= t, "value": n, "threshold": f"≥{t}"}


def _activity_kinds(m, t: int) -> dict:
    n = m.activity_kinds(2.0)
    return {"hit": n >= t, "value": n, "threshold": f"≥{t} 类（每周≥2天）"}


def _active_contributor(m) -> dict:
    """是否具备“主动贡献”证据：接活 / 发起 / 帮助 任一 ≥4。"""
    task = m.coop("task") or 0
    initiate = m.coop("initiate") or 0
    help_ = m.coop("help") or 0
    return {"hit": max(task, initiate, help_) >= 4,
            "task": m.coop("task"), "initiate": m.coop("initiate"),
            "help": m.coop("help"), "threshold": "任一 ≥4"}


def _passive_only(m) -> dict:
    """只有被动受邀，没有主动接活/发起/帮助 —— 用于与“羊”区分。"""
    task = m.coop("task") or 0
    initiate = m.coop("initiate") or 0
    help_ = m.coop("help") or 0
    join = m.coop("join_invited") or 0
    return {"hit": join >= 4 and max(task, initiate, help_) <= 2,
            "task": m.coop("task"), "initiate": m.coop("initiate"),
            "help": m.coop("help"), "join_invited": m.coop("join_invited")}


PERSON_RULES: tuple[Rule, ...] = (
    # ------------------------------------------------------------ 动物/形象
    Rule(
        rule_id="PS-NIUMA-01", candidate_kind="species", candidate_id="niuma",
        candidate_name="牛马",
        explanation="你有较长的连续专注时段，能持续投入，也愿意把分配到的任务稳定做完。",
        groups=(
            EvidenceGroup("focus_duration", "连续专注时长", True, ("M32",),
                          lambda m: _ge(m, "M32", 4)),
            EvidenceGroup("sustained_activity", "持续性活动频率", False, ("M21",),
                          lambda m: {"hit": max(
                              [d for d in (m.act("study"), m.act("cleaning")) if d is not None] or [0]) >= 3.5,
                              "study_days": m.act("study"),
                              "cleaning_days": m.act("cleaning"),
                              "threshold": "≥3.5 天/周"}),
            EvidenceGroup("task_completion", "稳定完成任务", False, ("M33",),
                          lambda m: {"hit": max(
                              [v for v in (m.coop("task"), m.coop("followup"))
                               if v is not None] or [0]) >= 4,
                              "task": m.coop("task"),
                              "followup": m.coop("followup"),
                              "threshold": "≥4"}),
        ),
        required_groups=("focus_duration",),
        notes="至少两个不同证据维度；不能只凭学习时间长。"
              "角色特征：持续投入、连续专注、稳定完成任务",
    ),
    Rule(
        rule_id="PS-WOL-01", candidate_kind="species", candidate_id="wolf",
        candidate_name="狼",
        explanation="你在宿舍共同事务里承担协调与组织角色。",
        groups=(
            EvidenceGroup("coordinate", "协作-协调分工", True, ("M33",),
                          lambda m: _coop_ge(m, "coordinate", 4)),
            EvidenceGroup("initiate", "协作-发起活动", True, ("M33",),
                          lambda m: _coop_ge(m, "initiate", 4)),
            EvidenceGroup("followup", "协作-跟进事务", False, ("M33",),
                          lambda m: _coop_ge(m, "followup", 4)),
        ),
        required_groups=("coordinate",),
        notes="必须有协调/组织直接证据",
    ),
    Rule(
        rule_id="PS-SNA-01", candidate_kind="species", candidate_id="snake",
        candidate_name="蛇",
        explanation="环境一变，你会调整地点、时间或方式，而不是硬扛原计划。",
        groups=(
            EvidenceGroup("adaptation", "环境变化后的调整", True, ("M30",),
                          lambda m: _ge(m, "M30", 4)),
            EvidenceGroup("area_flex", "活动空间分布", False, ("M22",),
                          lambda m: _areas_n(m, 3)),
        ),
        required_groups=("adaptation",),
        notes="不能只凭旧字段或一般活动切换",
    ),
    Rule(
        rule_id="PS-SPI-01", candidate_kind="species", candidate_id="spider",
        candidate_name="蜘蛛",
        explanation="你的桌面是一张线网：插排、线材与设备彼此相连。",
        groups=(
            EvidenceGroup("cabling", "线材与插排布局", True, ("M37",),
                          lambda m: _choice_in(m, "M37", {"many_cables", "changing"})),
            EvidenceGroup("device_scale", "设备规模", False, ("M02",),
                          lambda m: _device_count(m, 3)),
        ),
        required_groups=("cabling",),
        notes="必须有连接布局直接证据",
    ),
    Rule(
        rule_id="PS-RAT-01", candidate_kind="species", candidate_id="rat",
        candidate_name="鼠",
        explanation="小件物品散落在多个区域，位置随用随变。",
        groups=(
            EvidenceGroup("scatter", "小件分散存放", True, ("M34",),
                          lambda m: _choice_in(m, "M34", {"scattered", "moving"})),
            EvidenceGroup("pending_items", "待处理物品数量", False, ("M26",),
                          lambda m: _ge(m, "M26", 2)),
        ),
        required_groups=("scatter",),
        notes="不得由物品数量多直接推断",
    ),
    Rule(
        rule_id="PS-HAM-01", candidate_kind="species", candidate_id="hamster",
        candidate_name="仓鼠",
        explanation="你把“以后可能用得上”的东西留下来，攒成一小堆。",
        groups=(
            EvidenceGroup("keep", "物品保留倾向", True, ("M35",),
                          lambda m: _ge(m, "M35", 4)),
            EvidenceGroup("pending_items", "待处理物品", False, ("M26",),
                          lambda m: _ge(m, "M26", 1)),
        ),
        required_groups=("keep",),
        notes="与鼠区分：积累保留而非分散存放",
    ),
    Rule(
        rule_id="PS-RAB-01", candidate_kind="species", candidate_id="rabbit",
        candidate_name="兔子",
        explanation="你的活动切换很快，一件事很难长时间占住你。",
        groups=(
            EvidenceGroup("switch", "活动切换频率", True, ("M29",),
                          lambda m: _ge(m, "M29", 4)),
            EvidenceGroup("short_focus", "连续专注时长", False, ("M32",),
                          lambda m: _le(m, "M32", 2)),
        ),
        required_groups=("switch",),
        exclusions=(
            EvidenceGroup("parallel_dominant", "并行活动更强", False, ("M31",),
                          lambda m: _ge(m, "M31", 4)),
        ),
        notes="与猴子区分：切换而非并行",
    ),
    Rule(
        rule_id="PS-MON-01", candidate_kind="species", candidate_id="monkey",
        candidate_name="猴子",
        explanation="你经常在同一时段并行做两件以上的事。",
        groups=(
            EvidenceGroup("parallel", "多活动并行", True, ("M31",),
                          lambda m: _ge(m, "M31", 4)),
            EvidenceGroup("variety", "活动种类覆盖", False, ("M21",),
                          lambda m: _activity_kinds(m, 6)),
        ),
        required_groups=("parallel",),
        notes="必须有并行活动直接证据",
    ),
    Rule(
        rule_id="PS-PEN-01", candidate_kind="species", candidate_id="penguin",
        candidate_name="企鹅",
        explanation="室友的共同活动里常能看到你，而且你会实际接活、把集体节奏推下去。",
        groups=(
            EvidenceGroup("group_activity", "共同活动频率", True, ("M27",),
                          lambda m: _ge(m, "M27", 4)),
            EvidenceGroup("coop_sync", "主动协作同步", False, ("M33",),
                          lambda m: {"hit": max(
                              [v for v in (m.coop("task"), m.coop("initiate"))
                               if v is not None] or [0]) >= 4,
                              "task": m.coop("task"),
                              "initiate": m.coop("initiate"),
                              "threshold": "承担任务或主动发起 ≥4"}),
        ),
        required_groups=("group_activity", "coop_sync"),
        exclusions=(
            EvidenceGroup("passive_only", "只有被动受邀", False, ("M33",),
                          lambda m: _passive_only(m)),
        ),
        notes="需群体共同参与 + 主动协作同步证据；与“羊”的区别是主动接活而非仅受邀",
    ),
    Rule(
        rule_id="PS-SHE-01", candidate_kind="species", candidate_id="sheep",
        candidate_name="羊",
        explanation="你更多是被邀请后参与，很少主动发起或协调。",
        groups=(
            EvidenceGroup("invited", "受邀后参与", True, ("M33",),
                          lambda m: _coop_ge(m, "join_invited", 4)),
            EvidenceGroup("group_activity", "共同活动频率", False, ("M27",),
                          lambda m: _ge(m, "M27", 3)),
        ),
        required_groups=("invited",),
        exclusions=(
            EvidenceGroup("organizer", "具备组织证据", False, ("M33",),
                          lambda m: _coop_ge(m, "coordinate", 4)),
            EvidenceGroup("active_contributor", "具备主动贡献证据", False, ("M33",),
                          lambda m: _active_contributor(m)),        ),
        notes="仅参与，不等于组织协调；有主动接活/帮助/发起证据时归入企鹅、狗或狼",
    ),
    Rule(
        rule_id="PS-DOG-01", candidate_kind="species", candidate_id="dog",
        candidate_name="狗",
        explanation="室友需要帮忙时，你通常是先动起来的那个。",
        groups=(
            EvidenceGroup("help", "主动帮助室友", True, ("M33",),
                          lambda m: _coop_ge(m, "help", 4)),
            EvidenceGroup("interaction", "互动频率", False, ("M27",),
                          lambda m: _ge(m, "M27", 3)),
        ),
        required_groups=("help",),
        exclusions=(
            EvidenceGroup("help_is_not_requested", "仅被动响应而非主动帮助", False, ("M33",),
                          lambda m: {"hit": (m.coop("help") or 0) < 4,
                                     "help": m.coop("help")}),
        ),
        notes="需要主动回应或帮助的独立证据；与“企鹅”的区别是帮助行为，不是接活/发起",
    ),
    Rule(
        rule_id="PS-BEA-01", candidate_kind="species", candidate_id="bear",
        candidate_name="熊",
        explanation="宿舍里你的休息区就是主战场，独自待着也能把时间填满。",
        groups=(
            EvidenceGroup("rest", "独自休息活动", True, ("M21",),
                          lambda m: _act_days(m, "rest_alone", 4)),
            EvidenceGroup("area_bed", "主要活动区域", False, ("M22",),
                          lambda m: _has_area(m, "bed")),
        ),
        required_groups=("rest",),
        notes="不以懒惰、低活动或用电量判断",
    ),
    Rule(
        rule_id="PS-TOR-01", candidate_kind="species", candidate_id="tortoise",
        candidate_name="乌龟", mode="manual_only",
        explanation="规律作息需要更稳定的节律证据，本版问卷暂不足以自动判断。",
        groups=(),
        required_groups=(),
        notes="本版问卷未充分测量规律性，暂时只候选/手动",
    ),
    Rule(
        rule_id="PS-BAT-01", candidate_kind="species", candidate_id="bat",
        candidate_name="蝙蝠",
        explanation="夜里宿舍的用电曲线，有很长一段是你撑起来的。",
        groups=(
            EvidenceGroup("night", "夜间用电行为", True, ("M08", "M09", "M11"),
                          _night_max),
            EvidenceGroup("sleep_late", "入睡时间", False, ("M39",),
                          lambda m: _ge(m, "M39", 5)),
        ),
        required_groups=("night",),
        notes="夜间证据组只计一次；不得仅凭晚睡多重计分",
    ),
    Rule(
        rule_id="PS-PIG-01", candidate_kind="species", candidate_id="pig",
        candidate_name="猪",
        explanation="烧水、加热食物这类“厨房”动作在你的宿舍日常里出现得多。",
        groups=(
            EvidenceGroup("heating", "加热行为频率", True, ("M06",),
                          lambda m: _ge(m, "M06", 4)),
            EvidenceGroup("heating_activity", "加热相关活动", False, ("M21",),
                          lambda m: _act_days(m, "heating", 3.5)),
        ),
        required_groups=("heating",),
        notes="不能由高用电量推断",
    ),
    Rule(
        rule_id="PS-DUC-01", candidate_kind="species", candidate_id="duck",
        candidate_name="鸭子",
        explanation="洗漱整理与卫浴区域，构成你固定的生活动线。",
        groups=(
            EvidenceGroup("wash_activity", "洗漱整理活动", True, ("M21",),
                          lambda m: _act_days(m, "wash", 3.5)),
            EvidenceGroup("wash_area", "卫浴区域活动", False, ("M22",),
                          lambda m: _has_area(m, "bathroom")),
        ),
        required_groups=("wash_activity",),
        notes="需要活动和区域两类证据",
    ),
    Rule(
        rule_id="PS-FRO-01", candidate_kind="species", candidate_id="frog",
        candidate_name="青蛙",
        explanation="你在宿舍里跨区域跳转，很少只固定在一个角落。",
        groups=(
            EvidenceGroup("area_span", "活动区域数量", True, ("M22",),
                          lambda m: _areas_n(m, 4)),
            EvidenceGroup("switch", "活动切换频率", False, ("M29",),
                          lambda m: _ge(m, "M29", 3)),
        ),
        required_groups=("area_span",),
        notes="仅作空间转换隐喻",
    ),
    Rule(
        rule_id="PS-CAT-01", candidate_kind="species", candidate_id="cat",
        candidate_name="猫",
        explanation="你有一套自己的活动节奏，独处时也自在。",
        groups=(
            EvidenceGroup("solo", "独自活动频率", True, ("M28",),
                          lambda m: _ge(m, "M28", 4)),
            EvidenceGroup("personal_area", "个人区域使用", False, ("M22",),
                          lambda m: {"hit": bool(m.areas() & {"bed", "desk"}),
                                      "value": sorted(m.areas() & {"bed", "desk"})}),
        ),
        required_groups=("solo",),
        notes="不推断社交性格",
    ),
    Rule(
        rule_id="PS-ROA-01", candidate_kind="species", candidate_id="cockroach",
        candidate_name="蟑螂",
        explanation="宿舍里几乎没有你不去的地方，也没有你完全不做的活动。",
        groups=(
            EvidenceGroup("activity_variety", "活动类型覆盖", True, ("M21",),
                          lambda m: _activity_kinds(m, 6)),
            EvidenceGroup("area_variety", "活动区域覆盖", False, ("M22",),
                          lambda m: _areas_n(m, 3)),
        ),
        required_groups=("activity_variety",),
        notes="不以“脏乱”或卫生情况作为触发条件",
    ),
    Rule(
        rule_id="PS-NL-01", candidate_kind="species", candidate_id="nailong",
        candidate_name="奶龙", mode="manual_only",
        explanation="彩蛋角色，仅手动选择。",
        groups=(), required_groups=(), notes="无自动触发条件，仅手动选择",
    ),
    Rule(
        rule_id="PS-NF-01", candidate_kind="species", candidate_id="naifrog",
        candidate_name="奶蛙", mode="manual_only",
        explanation="彩蛋角色，仅手动选择。",
        groups=(), required_groups=(), notes="无自动触发条件，仅手动选择",
    ),

    # ------------------------------------------------------------ 身份角色
    Rule(
        rule_id="ID-VAM-01", candidate_kind="identity", candidate_id="vampire",
        candidate_name="古堡吸血鬼", mode="candidate_only",
        explanation="夜间活动是你的主场；但夜间证据与“蝙蝠”共享，默认不会双重自动匹配。",
        groups=(
            EvidenceGroup("night", "夜间用电行为", True, ("M08", "M09", "M11"),
                          _night_max),
            EvidenceGroup("sleep_late", "入睡时间", False, ("M39",),
                          lambda m: _ge(m, "M39", 5)),
        ),
        required_groups=("night",),
        notes="与蝙蝠共享夜间证据，默认不自动双重匹配",
    ),
    Rule(
        rule_id="ID-MAG-01", candidate_kind="identity", candidate_id="mage_apprentice",
        candidate_name="魔法学徒", mode="manual_only",
        explanation="学习行为太普遍，不自动判定。",
        groups=(), required_groups=(), notes="学习行为太普遍，不自动判定；允许手动选择",
    ),
    Rule(
        rule_id="ID-CUL-01", candidate_kind="identity", candidate_id="cultivator",
        candidate_name="修仙者", mode="manual_only",
        explanation="学习行为太普遍，不自动判定。",
        groups=(), required_groups=(), notes="学习行为太普遍，不自动判定；允许手动选择",
    ),
    Rule(
        rule_id="ID-LAN-01", candidate_kind="identity", candidate_id="land_god",
        candidate_name="土地公", mode="candidate_only",
        explanation="你在公共事务上有持续投入，但这类分工常与其他身份重叠。",
        groups=(
            EvidenceGroup("public_duty", "公共事务参与", True, ("M23",),
                          lambda m: _ge(m, "M23", 4)),
            EvidenceGroup("followup", "事务跟进", False, ("M33",),
                          lambda m: _coop_ge(m, "followup", 4)),
        ),
        required_groups=("public_duty", "followup"),
        notes="只有 M33 直接支持相应分工/组织行为才可列候选，证据无法区分时手动选择",
    ),
    Rule(
        rule_id="ID-GUA-01", candidate_kind="identity", candidate_id="royal_guard",
        candidate_name="御前侍卫", mode="candidate_only",
        explanation="具体任务落地时你常在，公共事务参与度也高。",
        groups=(
            EvidenceGroup("task", "承担具体任务", True, ("M33",),
                          lambda m: _coop_ge(m, "task", 4)),
            EvidenceGroup("public_duty", "公共事务参与", False, ("M23",),
                          lambda m: _ge(m, "M23", 4)),
        ),
        required_groups=("task", "public_duty"),
        notes="只有 M33 直接支持相应分工/组织行为才可列候选，证据无法区分时手动选择",
    ),
    Rule(
        rule_id="ID-SEC-01", candidate_kind="identity", candidate_id="sect_master",
        candidate_name="掌门", mode="candidate_only",
        explanation="你既发起共同活动，也负责把分工协调下去。",
        groups=(
            EvidenceGroup("initiate", "发起共同活动", True, ("M33",),
                          lambda m: _coop_ge(m, "initiate", 4)),
            EvidenceGroup("coordinate", "协调分工", False, ("M33",),
                          lambda m: _coop_ge(m, "coordinate", 4)),
        ),
        required_groups=("initiate", "coordinate"),
        notes="只有 M33 直接支持相应分工/组织行为才可列候选，证据无法区分时手动选择",
    ),
    Rule(
        rule_id="ID-TRI-01", candidate_kind="identity", candidate_id="tribulation_fail",
        candidate_name="渡劫失败者", mode="manual_only",
        explanation="不复用“任务受阻/计划改变”作为自动触发条件。",
        groups=(), required_groups=(),
        notes="不能由任务受阻、改变计划或低完成度自动触发；仅手动选择",
    ),
    Rule(
        rule_id="ID-EMP-01", candidate_kind="identity", candidate_id="empty_nester",
        candidate_name="空巢老人", mode="manual_only",
        explanation="涉及年龄与家庭身份，本项目不采集相关推断信息。",
        groups=(), required_groups=(), notes="涉及年龄/家庭身份，不允许自动匹配",
    ),
    Rule(
        rule_id="ID-LEF-01", candidate_kind="identity", candidate_id="left_behind_child",
        candidate_name="留守儿童", mode="manual_only",
        explanation="涉及年龄与家庭身份，本项目不采集相关推断信息。",
        groups=(), required_groups=(), notes="涉及年龄/家庭身份，不允许自动匹配",
    ),
    Rule(
        rule_id="ID-RET-01", candidate_kind="identity", candidate_id="early_retiree",
        candidate_name="提前退休人员", mode="manual_only",
        explanation="不推断年龄或职业。",
        groups=(), required_groups=(), notes="不得推断年龄或职业；仅手动创意身份",
    ),
    Rule(
        rule_id="ID-SLA-01", candidate_kind="identity", candidate_id="slacker_immortal",
        candidate_name="摆烂仙人", mode="manual_only",
        explanation="不以低活动量作为判断依据。",
        groups=(), required_groups=(), notes="不得由低活动、独处或低参与触发；仅手动选择",
    ),
    Rule(
        rule_id="ID-GOO-01", candidate_kind="identity", candidate_id="goof_off_master",
        candidate_name="摸鱼大师", mode="candidate_only",
        explanation="任务与休闲之间的切换在你身上很频繁。",
        groups=(
            EvidenceGroup("switch", "任务/休闲切换", True, ("M29",),
                          lambda m: _ge(m, "M29", 4)),
            EvidenceGroup("leisure", "休闲活动", False, ("M21",),
                          lambda m: {"hit": max(
                              [d for d in (m.act("pc_game"), m.act("non_pc_fun"))
                               if d is not None] or [0]) >= 3.5,
                              "pc_game_days": m.act("pc_game"),
                              "non_pc_days": m.act("non_pc_fun"),
                              "threshold": "≥3.5 天/周"}),
        ),
        required_groups=("switch",),
        notes="可由任务与休闲活动切换形成候选，但不能只凭活动少",
    ),
    Rule(
        rule_id="ID-CON-01", candidate_kind="identity", candidate_id="cold_palace_consort",
        candidate_name="冷宫妃子", mode="manual_only",
        explanation="不由独处或宿舍人数推断。",
        groups=(), required_groups=(),
        notes="不由独处、宿舍人数或资源情况自动推断；仅手动选择",
    ),
    Rule(
        rule_id="ID-REL-01", candidate_kind="identity", candidate_id="royal_relative",
        candidate_name="皇亲国戚", mode="manual_only",
        explanation="不由资源情况推断。",
        groups=(), required_groups=(),
        notes="不由独处、宿舍人数或资源情况自动推断；仅手动选择",
    ),
    Rule(
        rule_id="ID-SIN-01", candidate_kind="identity", candidate_id="wandering_singer",
        candidate_name="流浪歌手", mode="candidate_only",
        explanation="宿舍里确实发生过唱歌、乐器或录音这类音乐活动。",
        groups=(
            EvidenceGroup("music", "音乐活动", True,
                          ("M21",),
                          lambda m: {"hit": any(
                              (m.act(r) or 0) >= 2 for r in
                              ("singing", "instrument", "recording")),
                              "singing_days": m.act("singing"),
                              "instrument_days": m.act("instrument"),
                              "recording_days": m.act("recording"),
                              "threshold": "任一 ≥2 天/周"}),
        ),
        required_groups=("music",),
        notes="M21 唱歌、乐器演奏、录音/音乐制作分别提供证据；有相关活动才列候选",
    ),
    Rule(
        rule_id="ID-MONK-01", candidate_kind="identity", candidate_id="sweeping_monk",
        candidate_name="扫地僧",
        explanation="公共事务与清洁维护你都长期在做，但很少主动说起。",
        groups=(
            EvidenceGroup("public_duty", "公共事务参与", True, ("M23",),
                          lambda m: _ge(m, "M23", 4)),
            EvidenceGroup("cleaning", "整理/清洁频率", False, ("M25",),
                          lambda m: _ge(m, "M25", 4)),
        ),
        required_groups=("public_duty", "cleaning"),
        notes="M23 与 M25 等清洁维护证据；不能只凭个人桌面整洁",
    ),
    Rule(
        rule_id="ID-OPE-01", candidate_kind="identity", candidate_id="opera_star",
        candidate_name="戏园名角", mode="manual_only",
        explanation="去留未定，本版仅作可选手动身份。",
        groups=(), required_groups=(),
        notes="本版先列为可选手动身份，不参与自动匹配",
    ),
)
