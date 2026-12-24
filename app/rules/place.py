"""地点图鉴规则（交接包第 7 章）。

地点按宿舍层匹配：至少一个核心直接证据 + 一个独立辅助证据。
同一证据组不能重复计分；“澡堂/水帘洞”共享证据，只并列候选不重复打分。
"""

from __future__ import annotations

from .engine import EvidenceGroup, Rule

MIN2 = 2  # “不以一人晚睡触发”等规则的最小成员数


def _ratio(r: tuple[float | None, int], threshold: float, label: str = "") -> dict:
    value, n = r
    return {"hit": value is not None and value >= threshold,
            "value": None if value is None else round(value, 3),
            "n_valid": n, "threshold": f"比例 ≥{threshold}",
            "note": label}


def _pub(m, fid: str) -> dict:
    v = m.pc(fid)
    return {"hit": v is not None, "value": v}


def _pub_in(m, fid: str, codes: set[str]) -> dict:
    v = m.pc(fid)
    return {"hit": v in codes, "value": v, "allowed": sorted(codes)}


def _pub_multi_n(m, fid: str, t: int) -> dict:
    codes = m.p_multi(fid)
    return {"hit": len(codes) >= t, "value": sorted(codes), "threshold": f"≥{t} 项"}


def _pub_multi_has(m, fid: str, code: str) -> dict:
    codes = m.p_multi(fid)
    return {"hit": code in codes, "value": sorted(codes), "required": code}


def _device_n(m, t: int) -> dict:
    codes = {c for c in m.p_multi("P11") if c != "none"}
    return {"hit": len(codes) >= t, "value": sorted(codes), "threshold": f"≥{t} 类"}


def _status_any(m, codes: set[str]) -> dict:
    from ..features import matrix_cells
    hits = []
    for row, cell in matrix_cells(m.public.get("P12")).items():
        if not cell.get("na") and cell.get("code") in codes:
            hits.append(row)
    return {"hit": bool(hits), "rows": hits, "allowed": sorted(codes)}


def _pub_dev_has(m, code: str) -> dict:
    codes = m.p_multi("P11")
    return {"hit": code in codes, "value": sorted(codes), "required": code}


def _member_night_high(x) -> bool | None:
    vals = [x.o(f) for f in ("M08", "M09", "M11")]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return max(vals) >= 4


def _member_broken_device(x) -> bool | None:
    ans = x.answers.get("M03")
    if ans is None or not isinstance(ans.value, dict):
        return None
    rows = ans.value.get("rows") or {}
    if not rows:
        return None
    return any((not c.get("na")) and c.get("code") == "broken" for c in rows.values())


def _member_computer_heavy(x) -> bool | None:
    owned = x.devices() & {"desktop", "laptop"}
    if not owned:
        return None
    usages = [x.device_usage(c) for c in owned if x.device_usage(c) is not None]
    if not usages:
        return None
    return max(usages) >= 4


def _quiet_activity(m) -> dict:
    study = _ratio(m.ratio_act("study", 3), 0.5)
    rest = _ratio(m.ratio_act("rest_alone", 3), 0.5)
    return {"hit": bool(study["hit"] or rest["hit"]),
            "study_ratio": study["value"], "rest_ratio": rest["value"],
            "threshold": "学习或独自休息 比例 ≥0.5"}


def _ratio_le(r: tuple[float | None, int], threshold: float, label: str = "") -> dict:
    value, n = r
    return {"hit": value is not None and value <= threshold,
            "value": None if value is None else round(value, 3),
            "n_valid": n, "threshold": f"比例 ≤{threshold}",
            "note": label}


PLACE_RULES: tuple[Rule, ...] = (
    Rule(
        rule_id="PL-HUANGONG-01", candidate_kind="place", candidate_id="palace",
        candidate_name="皇宫",
        explanation="宿舍有共同约定，公共空间承担多种功能，秩序是被维护出来的。",
        groups=(
            EvidenceGroup("agreement", "共同节能约定", True, ("P13",),
                          lambda m: _pub_in(m, "P13", {"yes_enforced"})),
            EvidenceGroup("shared_function", "公共空间功能", False, ("P14",),
                          lambda m: _pub_multi_n(m, "P14", 2)),
            EvidenceGroup("zoning", "空间布局", False, ("P18",),
                          lambda m: _pub_in(m, "P18", {"zoning", "multi_zone"})),
        ),
        required_groups=("agreement", "shared_function"),
        notes="P13 及 P14/P18 等至少两类证据",
    ),
    Rule(
        rule_id="PL-WANGFU-01", candidate_kind="place", candidate_id="prince_manor",
        candidate_name="王府",
        explanation="公共设备配置丰富，且有备用资源，公共空间被明确分区使用。",
        groups=(
            EvidenceGroup("device_rich", "公共设备配置", True, ("P11",),
                          lambda m: _device_n(m, 4)),
            EvidenceGroup("spare", "设备状态-备用/闲置", False, ("P12",),
                          lambda m: _status_any(m, {"standby", "idle"})),
            EvidenceGroup("zoning", "空间布局", False, ("P18",),
                          lambda m: _pub_in(m, "P18", {"zoning", "multi_zone"})),
        ),
        required_groups=("device_rich", "spare"),
        exclusions=(
            EvidenceGroup("palace_pattern", "更符合皇宫模式", False, ("P13", "P18"),
                          lambda m: {"hit": m.pc("P13") == "yes_enforced"
                                     and m.pc("P18") in {"zoning", "multi_zone"},
                                     "p13": m.pc("P13"), "p18": m.pc("P18")}),
        ),
        notes="与皇宫区分；不得只凭公共设备多",
    ),
    Rule(
        rule_id="PL-DAGUANYUAN-01", candidate_kind="place", candidate_id="grand_garden",
        candidate_name="大观园",
        explanation="一间宿舍被用出多个功能区，成员活动区域也彼此分散。",
        groups=(
            EvidenceGroup("functions", "功能多样性", True, ("P14",),
                          lambda m: _pub_multi_n(m, "P14", 4)),
            EvidenceGroup("layout", "空间布局", False, ("P18",),
                          lambda m: _pub_in(m, "P18", {"multi_zone", "mixed"})),
            EvidenceGroup("member_areas", "成员区域分布", False, ("M22",),
                          lambda m: _ratio(m.ratio_area_count(4), 0.5)),
        ),
        required_groups=("functions", "layout", "member_areas"),
        notes="P14、P18 及成员区域分布共同支持",
    ),
    Rule(
        rule_id="PL-YUSHANFANG-01", candidate_kind="place", candidate_id="imperial_kitchen",
        candidate_name="御膳房",
        explanation="烧水、加热食物的动作在这间宿舍反复发生，且有相应加热设备。",
        groups=(
            EvidenceGroup("heating_behavior", "加热行为", True, ("M06",),
                          lambda m: _ratio(m.ratio_at_least("M06", 3), 0.5)),
            EvidenceGroup("heating_facility", "加热设施", False, ("P11",),
                          lambda m: {"hit": bool(m.p_multi("P11") & {"water", "heater"}),
                                      "value": sorted(m.p_multi("P11") & {"water", "heater"})}),
        ),
        required_groups=("heating_behavior", "heating_facility"),
        notes="M06/M21 相关活动；只保留该餐饮地点",
    ),
    Rule(
        rule_id="PL-SIMIAO-01", candidate_kind="place", candidate_id="temple",
        candidate_name="寺庙",
        explanation="公共区域通常安静，成员也确实在这里学习或独自休息。",
        groups=(
            EvidenceGroup("quiet", "安静程度", True, ("P17",),
                          lambda m: _pub_in(m, "P17", {"quiet"})),
            EvidenceGroup("quiet_activity", "安静活动", False, ("M21",),
                          lambda m: _quiet_activity(m)),
        ),
        required_groups=("quiet", "quiet_activity"),
        notes="不能只凭学习频率",
    ),
    Rule(
        rule_id="PL-SHUILIAN-01", candidate_kind="place", candidate_id="water_curtain",
        candidate_name="水帘洞",
        explanation="独立卫浴与高频洗漱活动，让这里天然带“水”的场景感。",
        groups=(
            EvidenceGroup("bathroom", "独立卫浴设施", True, ("P05",),
                          lambda m: _pub_in(m, "P05", {"yes"})),
            EvidenceGroup("wash_activity", "洗漱活动", False, ("M21",),
                          lambda m: _ratio(m.ratio_act("wash", 2), 0.5)),
        ),
        required_groups=("bathroom", "wash_activity"),
        notes="P05 与 M21 洗漱活动；与澡堂同证据组不重复",
    ),
    Rule(
        rule_id="PL-ZAOTANG-01", candidate_kind="place", candidate_id="bathhouse",
        candidate_name="澡堂", mode="candidate_only",
        explanation="同一组卫浴证据的另一种叙事表达，与水帘洞并列候选。",
        groups=(
            EvidenceGroup("bathroom", "独立卫浴设施", True, ("P05",),
                          lambda m: _pub_in(m, "P05", {"yes"})),
            EvidenceGroup("wash_activity", "洗漱活动", False, ("M21",),
                          lambda m: _ratio(m.ratio_act("wash", 2), 0.5)),
        ),
        required_groups=("bathroom", "wash_activity"),
        notes="与水帘洞只能择优或并列候选，不重复计分",
    ),
    Rule(
        rule_id="PL-PANSIDONG-01", candidate_kind="place", candidate_id="spider_cave",
        candidate_name="盘丝洞",
        explanation="插排、线材和设备连线在这间宿舍结成了一张网。",
        groups=(
            EvidenceGroup("cabling", "线材布局", True, ("M37",),
                          lambda m: _ratio(
                              m.ratio(lambda x: None if x.c("M37") is None
                                      else x.c("M37") in {"many_cables", "changing"}), 0.5)),
            EvidenceGroup("device_wiring", "公共设备连接", False, ("P11",),
                          lambda m: {"hit": bool(m.p_multi("P11") & {"computer", "router"})
                                     and len(m.p_multi("P11")) >= 3,
                                     "value": sorted(m.p_multi("P11"))}),
        ),
        required_groups=("cabling", "device_wiring"),
        notes="P11 与 M37 形成独立证据",
    ),
    Rule(
        rule_id="PL-SHANZHAI-01", candidate_kind="place", candidate_id="mountain_stronghold",
        candidate_name="山寨",
        explanation="宿舍共同事务有明确分工，多人长期承担协作角色。",
        groups=(
            EvidenceGroup("coordination", "协作分工", True, ("M33",),
                          lambda m: _ratio(m.ratio_coop("coordinate", 4), 0.5)),
            EvidenceGroup("public_duty", "公共事务参与", False, ("M23",),
                          lambda m: _ratio(m.ratio_at_least("M23", 4), 0.5)),
        ),
        required_groups=("coordination", "public_duty"),
        notes="M33 多项协作证据",
    ),
    Rule(
        rule_id="PL-XIANMEN-01", candidate_kind="place", candidate_id="immortal_gate",
        candidate_name="仙门",
        explanation="学习是这里的主线，而且公共空间里确实有共同学习的位置。",
        groups=(
            EvidenceGroup("study", "学习活动", True, ("M21",),
                          lambda m: _ratio(m.ratio_act("study", 3), 0.6)),
            EvidenceGroup("shared_space", "公共学习空间", False, ("P14",),
                          lambda m: _pub_multi_has(m, "P14", "study")),
            EvidenceGroup("joint", "共同参与", False, ("M27",),
                          lambda m: _ratio(m.ratio_at_least("M27", 3), 0.4)),
        ),
        required_groups=("study", "shared_space", "joint"),
        notes="学习普遍，需公共空间与共同参与证据；否则手动",
    ),
    Rule(
        rule_id="PL-GUBAO-01", candidate_kind="place", candidate_id="castle",
        candidate_name="古堡",
        explanation="夜间活动是这间宿舍的集体特征，而不是某一个人的习惯。",
        groups=(
            EvidenceGroup("night_ratio", "成员夜间行为比例", True, ("M08", "M09", "M11"),
                          lambda m: _ratio(m.ratio(_member_night_high), 0.5),
                          min_members=MIN2),
            EvidenceGroup("sleep_ratio", "入睡时间比例", False, ("M39",),
                          lambda m: _ratio(m.ratio_at_least("M39", 5), 0.5)),
        ),
        required_groups=("night_ratio", "sleep_ratio"),
        notes="成员夜间行为比例达到预设门槛；不以一人晚睡触发",
    ),
    Rule(
        rule_id="PL-MOFAXUEYUAN-01", candidate_kind="place", candidate_id="magic_academy",
        candidate_name="魔法学院", mode="candidate_only",
        explanation="学习与探索活动都很密集，但学习行为普遍，需人工确认。",
        groups=(
            EvidenceGroup("study", "学习活动", True, ("M21",),
                          lambda m: _ratio(m.ratio_act("study", 3), 0.6)),
            EvidenceGroup("variety", "活动种类", False, ("M21",),
                          lambda m: _ratio(m.ratio(lambda x: x.activity_kinds(2.0) >= 5), 0.5)),
        ),
        required_groups=("study",),
        notes="学习普遍，不单凭学习频率自动匹配",
    ),
    Rule(
        rule_id="PL-GOUXIONGLING-01", candidate_kind="place", candidate_id="bear_ridge",
        candidate_name="狗熊岭", optional=True,
        explanation="休息是多人共同的主线活动，公共空间也承担休息功能。",
        groups=(
            EvidenceGroup("rest_ratio", "休息活动比例", True, ("M21",),
                          lambda m: _ratio(m.ratio_act("rest_alone", 3), 0.5)),
            EvidenceGroup("rest_function", "公共空间休息功能", False, ("P14",),
                          lambda m: _pub_multi_has(m, "P14", "rest")),
        ),
        required_groups=("rest_ratio", "rest_function"),
        notes="可选；需要多成员活动分布支持",
    ),
    Rule(
        rule_id="PL-QINGQINGCAOYUAN-01", candidate_kind="place", candidate_id="green_grassland",
        candidate_name="青青草原", optional=True,
        explanation="共同活动频密，宿舍更像一块大家共享的草地。",
        groups=(
            EvidenceGroup("social_ratio", "共同活动比例", True, ("M27",),
                          lambda m: _ratio(m.ratio_at_least("M27", 4), 0.6)),
            EvidenceGroup("fun_function", "公共空间娱乐功能", False, ("P14",),
                          lambda m: _pub_multi_has(m, "P14", "fun")),
        ),
        required_groups=("social_ratio", "fun_function"),
        notes="可选；需多人共同活动证据",
    ),
    Rule(
        rule_id="PL-WANGBA-01", candidate_kind="place", candidate_id="internet_cafe",
        candidate_name="网吧",
        explanation="电脑设备是这里的主力负载，多人高频使用。",
        groups=(
            EvidenceGroup("computer_use", "电脑使用频率", True, ("M02", "M38"),
                          lambda m: _ratio(m.ratio(_member_computer_heavy), 0.5)),
            EvidenceGroup("computer_facility", "电脑设备存在", False, ("P11", "M02"),
                          lambda m: {"hit": "computer" in m.p_multi("P11")
                                     or bool(m.members and any(
                                         x.devices() & {"desktop", "laptop"} for x in m.members)),
                                     "p11": sorted(m.p_multi("P11"))}),
        ),
        required_groups=("computer_use", "computer_facility"),
        notes="M38 电脑使用频率及设备存在证据",
    ),
    Rule(
        rule_id="PL-DIANJINGFANG-01", candidate_kind="place", candidate_id="esports_room",
        candidate_name="电竞房",
        explanation="电脑游戏是这间宿舍的高频共同娱乐，且确有游戏设备。",
        groups=(
            EvidenceGroup("pc_game", "电脑游戏活动", True, ("M21",),
                          lambda m: _ratio(m.ratio_act("pc_game", 3.5), 0.5)),
            EvidenceGroup("gaming_device", "游戏设备", False, ("M02", "P11"),
                          lambda m: {"hit": _ratio(m.ratio(lambda x: "gaming" in x.devices()), 0.3)["hit"],
                                     "gaming_ratio": _ratio(
                                         m.ratio(lambda x: "gaming" in x.devices()), 0.3)["value"],
                                     "p11": sorted(m.p_multi("P11"))}),
        ),
        required_groups=("pc_game", "gaming_device"),
        notes="M21 电脑游戏与 M38 设备使用共同支持",
    ),
    Rule(
        rule_id="PL-DIANWANCHENG-01", candidate_kind="place", candidate_id="arcade",
        candidate_name="电玩城",
        explanation="非电脑类的娱乐活动在这间宿舍有实际发生，且娱乐是公共功能之一。",
        groups=(
            EvidenceGroup("non_pc_fun", "非电脑娱乐", True, ("M21",),
                          lambda m: _ratio(m.ratio_act("non_pc_fun", 2), 0.5)),
            EvidenceGroup("fun_function", "公共空间娱乐功能", False, ("P14",),
                          lambda m: _pub_multi_has(m, "P14", "fun")),
        ),
        required_groups=("non_pc_fun", "fun_function"),
        exclusions=(
            EvidenceGroup("esports_dominant", "与电竞房混同", False, ("M21",),
                          lambda m: {"hit": (
                              (_ratio(m.ratio_act("pc_game", 3.5), 0.5)["value"] or 0)
                              > (_ratio(m.ratio_act("non_pc_fun", 2), 0.5)["value"] or 0)),
                              "pc_game": _ratio(m.ratio_act("pc_game", 3.5), 0.5)["value"],
                              "non_pc": _ratio(m.ratio_act("non_pc_fun", 2), 0.5)["value"]}),
        ),
        notes="需补充/识别非电脑娱乐活动，不能与电竞房混同",
    ),
    Rule(
        rule_id="PL-KTV-01", candidate_kind="place", candidate_id="ktv",
        candidate_name="KTV",
        explanation="唱歌在这间宿舍确实发生过，而且娱乐空间是公共功能之一。",
        groups=(
            EvidenceGroup("singing", "唱歌活动", True, ("M21",),
                          lambda m: {"hit": any((x.act("singing") or 0) >= 1 for x in m.members),
                                     "singers": [x.anon_code for x in m.members
                                                 if (x.act("singing") or 0) >= 1]}),
            EvidenceGroup("fun_function", "公共空间娱乐功能", False, ("P14",),
                          lambda m: _pub_multi_has(m, "P14", "fun")),
        ),
        required_groups=("singing", "fun_function"),
        notes="M21 唱歌活动在宿舍成员中有实际发生",
    ),
    Rule(
        rule_id="PL-BIANLIDIAN-01", candidate_kind="place", candidate_id="convenience_store",
        candidate_name="便利店", mode="candidate_only",
        explanation="生活物资补充频率高，公共空间也承担储物功能。",
        groups=(
            EvidenceGroup("restock", "物资补充频率", True, ("M36",),
                          lambda m: _ratio(m.ratio_at_least("M36", 3), 0.5)),
            EvidenceGroup("storage", "公共储物功能", False, ("P14",),
                          lambda m: _pub_multi_has(m, "P14", "storage")),
        ),
        required_groups=("restock", "storage"),
        notes="M36 购物补充频率，仅作辅助，不由频繁购物单独触发",
    ),
    Rule(
        rule_id="PL-SAIBOHUISHOUZHAN-01", candidate_kind="place", candidate_id="cyber_recycle",
        candidate_name="赛博回收站",
        explanation="闲置或待修的设备与待处理物品在这间宿舍同时存在。",
        groups=(
            EvidenceGroup("idle_devices", "闲置/损坏设备", True, ("P12", "M03"),
                          lambda m: {"hit": _status_any(m, {"idle", "broken"})["hit"]
                                     or _ratio(m.ratio(_member_broken_device), 0.4)["hit"],
                                     "p12_rows": _status_any(m, {"idle", "broken"})["rows"],
                                     "m03_broken_ratio": _ratio(
                                         m.ratio(_member_broken_device), 0.4)["value"]}),
            EvidenceGroup("pending_items", "待处理物品", False, ("M26",),
                          lambda m: _ratio(m.ratio_at_least("M26", 2), 0.4)),
        ),
        required_groups=("idle_devices", "pending_items"),
        notes="P12/M03 状态与 M26 待处理物品的直接证据",
    ),
    Rule(
        rule_id="PL-ZHUJUAN-01", candidate_kind="place", candidate_id="pigsty",
        candidate_name="猪圈",
        explanation="长期明显杂乱且经常垃圾堆积，需人工确认后才作为结果。",
        groups=(
            EvidenceGroup("messy", "长期杂乱", True, ("P15",),
                          lambda m: _pub_in(m, "P15", {"messy"})),
            EvidenceGroup("garbage_pile", "垃圾堆积", True, ("P16",),
                          lambda m: _pub_in(m, "P16", {"pile"})),
        ),
        required_groups=("messy", "garbage_pile"),
        requires_human_confirm=True,
        notes="需 P15 长期明显杂乱与 P16 经常垃圾堆积同时满足，并人工确认；不由外卖多、物品多触发",
    ),
    Rule(
        rule_id="PL-LAJIDUI-01", candidate_kind="place", candidate_id="garbage_pile",
        candidate_name="垃圾堆",
        explanation="垃圾长期积存，需要人工二次确认。",
        groups=(
            EvidenceGroup("pile", "垃圾堆积", True, ("P16",),
                          lambda m: _pub_in(m, "P16", {"pile"})),
            EvidenceGroup("second_confirm", "二次确认-收纳状态", False, ("P15",),
                          lambda m: _pub_in(m, "P15", {"messy", "many"})),
        ),
        required_groups=("pile", "second_confirm"),
        requires_human_confirm=True,
        notes="必须 P16 直接选择经常垃圾堆积并二次确认",
    ),
    # ---------------------------------------------------------------- 2026-12 恢复的地点
    Rule(
        rule_id="PL-LENGGONG-01", candidate_kind="place", candidate_id="cold_palace",
        candidate_name="冷宫",
        explanation="这间宿舍的共同活动很少，空间安静，成员各自忙自己的事。",
        groups=(
            EvidenceGroup("joint_activity_low", "共同活动比例低", True, ("M27",),
                          lambda m: _ratio_le(m.ratio_at_least("M27", 3), 0.34,
                                              "有共同活动的成员不足三分之一"),
                          min_members=MIN2),
            EvidenceGroup("quiet", "公共区域安静", False, ("P17",),
                          lambda m: _pub_in(m, "P17", {"quiet", "some"})),
            EvidenceGroup("solo_activity", "成员独自活动", False, ("M28",),
                          lambda m: _ratio(m.ratio_at_least("M28", 4), 0.5)),
        ),
        required_groups=("joint_activity_low", "quiet"),
        notes="只描述宿舍氛围，不推断任何人的年龄、家庭或身份；成员数<2 不判定",
    ),
    Rule(
        rule_id="PL-DIXIAWANG-01", candidate_kind="place", candidate_id="underground_kingdom",
        candidate_name="地下王国", mode="manual_only",
        explanation="本版问卷没有测量地下或私密空间的使用方式，暂时只作为手动创意地点。",
        groups=(),
        required_groups=(),
        notes="本版问卷未测量地下/私密空间，仅手动选择；不参与自动匹配",
    ),
)
