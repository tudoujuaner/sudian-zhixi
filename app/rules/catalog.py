"""图鉴候选池（交接包 6.1 / 第 7 章）。

严格按规格：
* 人物候选池只包含规格列出的 21 个动物/形象 + 16 个身份 + 1 个可选手动身份（戏园名角）。
* 狐狸、小妖怪、山精不加回；掌门弟子、科研修士不纳入；
  仙界临时工等已删除项不出现。
* 地点池排除：客栈、旅店、居民大院、棋牌室、面馆、茶馆、纸箱王国、外卖包装山。
* 改名：赛博废品回收站 -> 赛博回收站；充电线盘丝洞 -> 盘丝洞。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Species:
    id: str
    name: str
    auto: str = "auto"  # auto | candidate_only | manual_only


SPECIES: tuple[Species, ...] = (
    Species("pig", "猪"),
    Species("cockroach", "蟑螂"),
    Species("tortoise", "乌龟", "candidate_only"),
    Species("penguin", "企鹅"),
    Species("rat", "鼠"),
    Species("bat", "蝙蝠"),
    Species("bear", "熊"),
    Species("wolf", "狼"),
    Species("rabbit", "兔子"),
    Species("duck", "鸭子"),
    Species("spider", "蜘蛛"),
    # 2026-12 用户要求：原「牛」正式更名为「牛马」，候选特征保持不变
    Species("niuma", "牛马"),
    Species("frog", "青蛙"),
    Species("cat", "猫"),
    Species("hamster", "仓鼠"),
    Species("snake", "蛇"),
    Species("monkey", "猴子"),
    Species("sheep", "羊"),
    Species("dog", "狗"),
    Species("nailong", "奶龙", "manual_only"),
    Species("naifrog", "奶蛙", "manual_only"),
)

IDENTITIES: tuple[Species, ...] = (
    Species("vampire", "古堡吸血鬼", "candidate_only"),
    Species("mage_apprentice", "魔法学徒", "manual_only"),
    Species("land_god", "土地公"),
    Species("cultivator", "修仙者", "manual_only"),
    Species("tribulation_fail", "渡劫失败者", "manual_only"),
    Species("empty_nester", "空巢老人", "manual_only"),
    Species("early_retiree", "提前退休人员", "manual_only"),
    Species("slacker_immortal", "摆烂仙人", "manual_only"),
    Species("goof_off_master", "摸鱼大师", "candidate_only"),
    Species("left_behind_child", "留守儿童", "manual_only"),
    Species("cold_palace_consort", "冷宫妃子", "manual_only"),
    Species("wandering_singer", "流浪歌手", "candidate_only"),
    Species("sweeping_monk", "扫地僧"),
    Species("royal_guard", "御前侍卫"),
    Species("sect_master", "掌门"),
    Species("royal_relative", "皇亲国戚", "manual_only"),
)

# 早期名单出现但去留未定：仅手动，不参与自动匹配
MANUAL_IDENTITIES: tuple[Species, ...] = (
    Species("opera_star", "戏园名角", "manual_only"),
)


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    optional: bool = False
    requires_human_confirm: bool = False
    note: str = ""


PLACES: tuple[Place, ...] = (
    Place("palace", "皇宫"),
    Place("prince_manor", "王府"),
    Place("grand_garden", "大观园"),
    Place("imperial_kitchen", "御膳房"),
    Place("temple", "寺庙"),
    Place("water_curtain", "水帘洞"),
    Place("bathhouse", "澡堂"),
    Place("spider_cave", "盘丝洞"),
    Place("mountain_stronghold", "山寨"),
    Place("immortal_gate", "仙门"),
    Place("castle", "古堡"),
    Place("magic_academy", "魔法学院"),
    Place("bear_ridge", "狗熊岭", optional=True),
    Place("green_grassland", "青青草原", optional=True),
    Place("internet_cafe", "网吧"),
    Place("esports_room", "电竞房"),
    Place("arcade", "电玩城"),
    Place("ktv", "KTV"),
    Place("convenience_store", "便利店"),
    Place("cyber_recycle", "赛博回收站"),
    Place("pigsty", "猪圈", requires_human_confirm=True),
    Place("garbage_pile", "垃圾堆", requires_human_confirm=True),
    # 2026-12 用户要求恢复的两个地点；地下王国本版仅允许手动选择
    Place("cold_palace", "冷宫"),
    Place("underground_kingdom", "地下王国", optional=True,
          note="本版问卷未测量地下/私密空间使用，暂时只允许手动选择"),
)

# 明确排除，任何位置都不得出现
EXCLUDED_PLACES: tuple[str, ...] = (
    "客栈", "旅店", "居民大院", "棋牌室", "面馆", "茶馆", "纸箱王国", "外卖包装山",
)
RENAMED_PLACES: dict[str, str] = {
    "赛博废品回收站": "赛博回收站",
    "充电线盘丝洞": "盘丝洞",
}
FORBIDDEN_SPECIES: tuple[str, ...] = ("狐狸", "小妖怪", "山精", "掌门弟子", "科研修士")
DELETED_IDENTITIES: tuple[str, ...] = (
    "仙界临时工", "仙界编外人员", "反内卷联盟", "人间清醒",
    "大内总管", "说书人", "退隐盟主", "驿站信使",
)


def species_by_id(cid: str) -> Species | None:
    for s in SPECIES:
        if s.id == cid:
            return s
    return None


def identity_by_id(cid: str) -> Species | None:
    for s in (*IDENTITIES, *MANUAL_IDENTITIES):
        if s.id == cid:
            return s
    return None


def place_by_id(cid: str) -> Place | None:
    for p in PLACES:
        if p.id == cid:
            return p
    return None


ALL_MANUAL_CHOICES: tuple[tuple[str, Species], ...] = tuple(
    [("species", s) for s in SPECIES] + [("identity", s) for s in (*IDENTITIES, *MANUAL_IDENTITIES)]
)
