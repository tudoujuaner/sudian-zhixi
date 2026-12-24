"""宿电智析 正式问卷 V2.0 —— 单一事实来源。

题干、选项、必填、矩阵、跳题与编码严格对应《DSH 完整实施交接包 V2.0》第 2 章。
任何修改都必须同步更新 SURVEY_VERSION，并保留旧版本结构。
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field

from .model import (
    NA_DECLINE,
    NA_DONT_KNOW,
    NA_NOT_APPLICABLE,
    Answer,
    Field,
    MatrixRow,
    Option,
    STATUS_NULL,
    ValidationError,
    field_visible,
    required_missing,
    validate_field,
)

SURVEY_VERSION = "2.0"

SECTION_A = "A 填报方式与匿名关联"
SECTION_P = "P 宿舍公共信息"
SECTION_M = "M 成员个人信息"


def _freq5(labels: tuple[str, ...] = ("从不", "很少", "有时", "经常", "几乎总是"),
           with_na: bool = False) -> tuple[Option, ...]:
    opts = tuple(Option(str(i + 1), label, ordinal=i + 1) for i, label in enumerate(labels))
    if with_na:
        opts += (Option("na", "不适用", NA_NOT_APPLICABLE),)
    return opts


def _single(fid: str, prompt: str, options: tuple[Option, ...], required: bool = True,
            conditions: dict | None = None, hint: str | None = None) -> Field:
    return Field(id=fid, module=fid[0], section=SECTION_A if fid[0] == "A" else (
        SECTION_P if fid[0] == "P" else SECTION_M),
        prompt=prompt, kind="single", required=required, options=options,
        conditions=conditions, hint=hint)


# --------------------------------------------------------------------------
# 共用选项集
# --------------------------------------------------------------------------

YES_NO_DK = (Option("yes", "有"), Option("no", "没有"), Option("dk", "不清楚", NA_DONT_KNOW))

M21_LEVELS = (
    Option("0", "每周0天", ordinal=0, weekly_days=0),
    Option("1", "每周1天", ordinal=1, weekly_days=1),
    Option("2", "每周2天", ordinal=2, weekly_days=2),
    Option("34", "每周3–4天", ordinal=3, weekly_days=3.5),
    Option("56", "每周5–6天", ordinal=4, weekly_days=5.5),
    Option("7", "每天或几乎每天", ordinal=5, weekly_days=7),
    Option("na", "不适用", NA_NOT_APPLICABLE),
)

M21_ROWS = (
    MatrixRow("study", "学习/阅读"),
    MatrixRow("pc_game", "电脑游戏"),
    MatrixRow("non_pc_fun", "非电脑娱乐"),
    MatrixRow("listen_music", "听歌"),
    MatrixRow("singing", "唱歌"),
    MatrixRow("instrument", "乐器演奏"),
    MatrixRow("recording", "录音/音乐制作"),
    MatrixRow("wash", "洗漱整理"),
    MatrixRow("cleaning", "清洁整理"),
    MatrixRow("heating", "烧水/加热"),
    MatrixRow("social", "与室友聊天或共同娱乐"),
    MatrixRow("rest_alone", "独自休息"),
    MatrixRow("exercise", "运动"),
)

M33_ROWS = (
    MatrixRow("initiate", "主动发起共同活动"),
    MatrixRow("coordinate", "协调分工"),
    MatrixRow("task", "承担具体任务"),
    MatrixRow("help", "主动帮助室友"),
    MatrixRow("followup", "跟进共同事务是否完成"),
    MatrixRow("join_invited", "受邀后参与"),
)

P11_DEVICES = (
    Option("ac", "空调"),
    Option("fridge", "冰箱"),
    Option("water", "饮水机/热水设备"),
    Option("router", "路由器"),
    Option("lamp", "台灯/落地灯"),
    Option("fan", "风扇"),
    Option("computer", "电脑/显示器"),
    Option("printer", "打印机"),
    Option("humidifier", "加湿器"),
    Option("dehumidifier", "除湿机"),
    Option("heater", "电热设备"),
    Option("other", "其他"),
    Option("none", "无公共设备"),
)

M02_DEVICES = (
    Option("laptop", "笔记本电脑"),
    Option("desktop", "台式电脑/显示器"),
    Option("tablet", "平板"),
    Option("phone", "手机"),
    Option("lamp", "台灯"),
    Option("fan", "风扇"),
    Option("hairdryer", "吹风机"),
    Option("kettle", "电热水壶/加热杯"),
    Option("curler", "卷发棒/直发器"),
    Option("humidifier", "加湿器"),
    Option("dehumidifier", "除湿机"),
    Option("speaker", "音箱"),
    Option("gaming", "游戏设备"),
    Option("other", "其他"),
    Option("none", "无"),
)


# --------------------------------------------------------------------------
# A 模块：填报方式与匿名关联
# --------------------------------------------------------------------------

FIELDS_A: list[Field] = [
    _single("A01", "你希望以哪种方式填写？", (
        Option("single", "单人填写"),
        Option("multi", "多人协同填写"),
    )),
    _single("A02", "你是否同意以匿名方式提交本问卷？", (
        Option("agree", "同意"),
        Option("refuse", "不同意（不同意则结束）"),
    )),
    _single("A03", "你现在的操作是？（仅多人模式）", (
        Option("create", "创建新宿舍问卷"),
        Option("join", "加入已有宿舍问卷"),
    ), required=True, conditions={"field": "A01", "op": "eq", "value": "multi"}),
    Field(id="A04", module="A", section=SECTION_A,
          prompt="请输入宿舍填写码（加入时显示）", kind="text", required=True,
          min_value=6, max_value=8,
          conditions={"field": "A03", "op": "eq", "value": "join"},
          hint="6–8位随机码；不可使用姓名、学号或门牌号"),
    Field(id="A05", module="A", section=SECTION_A,
          prompt="创建者设置宿舍匿名名称", kind="text", required=True,
          conditions={"field": "A03", "op": "eq", "value": "create"},
          hint="系统随机生成，可自行改为非身份化代号", text_max_len=24),
    Field(id="A06", module="A", section=SECTION_A,
          prompt="成员匿名编号", kind="system", required=False,
          hint="系统自动生成，如 M-01；不让成员自定义真实身份"),
]


# --------------------------------------------------------------------------
# P 模块：宿舍公共信息
# --------------------------------------------------------------------------

FIELDS_P: list[Field] = [
    Field(id="P01", module="P", section=SECTION_P,
          prompt="宿舍名义床位/人数是多少？", kind="integer", required=True,
          min_value=1, max_value=20,
          options=(Option("dk", "不清楚", NA_DONT_KNOW),)),
    Field(id="P02", module="P", section=SECTION_P,
          prompt="最近30天通常实际居住在宿舍的人数是多少？", kind="integer",
          required=True, min_value=0, max_value=20,
          hint="允许与 P01 不同"),
    Field(id="P03", module="P", section=SECTION_P,
          prompt="最近30天，你们宿舍通常有多少天有人居住？", kind="integer",
          required=True, min_value=1, max_value=30,
          options=(Option("dk", "不清楚", NA_DONT_KNOW),), unit="天"),
    _single("P04", "宿舍面积大约是多少？", (
        Option("lt10", "小于10㎡"),
        Option("10to15", "10–15㎡"),
        Option("16to20", "16–20㎡"),
        Option("21to25", "21–25㎡"),
        Option("gt25", "大于25㎡"),
        Option("dk", "不清楚", NA_DONT_KNOW),
    ), required=False),
    _single("P05", "宿舍是否有独立卫浴？", YES_NO_DK),
    _single("P06", "宿舍空调类型是？", (
        Option("wall", "壁挂式"),
        Option("cabinet", "柜式"),
        Option("central", "中央空调/集中供冷"),
        Option("other", "其他"),
        Option("none", "没有"),
        Option("dk", "不清楚", NA_DONT_KNOW),
    )),
    _single("P07", "你们是否知道空调额定功率？", (
        Option("exact", "知道具体数值"),
        Option("range", "知道大致范围"),
        Option("no", "不知道", NA_DONT_KNOW),
        Option("no_ac", "宿舍没有空调"),
    )),
    Field(id="P08", module="P", section=SECTION_P,
          prompt="最近一个完整统计周期，宿舍总用电量是多少？", kind="number",
          required=False, min_value=0, max_value=100000, unit="kWh",
          allows_skip=True,
          options=(Option("dk", "不知道", NA_DONT_KNOW),
                   Option("decline", "不愿回答", NA_DECLINE)),
          hint="自愿填写，可跳过",
          privacy_note="电量完全自愿填写；不填不影响其他部分。"),
    Field(id="P09", module="P", section=SECTION_P,
          prompt="P08数据来自哪里？", kind="single", required=True,
          conditions={"field": "P08", "op": "answered"},
          options=(Option("meter", "电表读数"),
                   Option("bill", "学校/物业账单"),
                   Option("payment", "缴费页面显示"),
                   Option("estimate", "估算"),
                   Option("other", "其他"),
                   Option("na", "不适用", NA_NOT_APPLICABLE))),
    Field(id="P10", module="P", section=SECTION_P,
          prompt="P08对应多少天？", kind="integer", required=True,
          conditions={"field": "P08", "op": "answered"},
          min_value=1, max_value=365, unit="天",
          options=(Option("dk", "不清楚", NA_DONT_KNOW),
                   Option("na", "不适用", NA_NOT_APPLICABLE))),
    Field(id="P11", module="P", section=SECTION_P,
          prompt="宿舍公共区域有哪些设备？", kind="multi", required=True,
          options=P11_DEVICES, quantity=True,
          hint="多选；每项可填写数量或标注不清楚"),
    Field(id="P12", module="P", section=SECTION_P,
          prompt="上述公共设备目前的状态如何？", kind="matrix", required=True,
          rows_from="P11", rows_exclude=("none",),
          levels=(Option("in_use", "正常使用", ordinal=4),
                  Option("standby", "备用但可用", ordinal=3),
                  Option("idle", "长期闲置", ordinal=2),
                  Option("broken", "损坏待处理", ordinal=1),
                  Option("dk", "不清楚", NA_DONT_KNOW))),
    _single("P13", "宿舍是否有共同的节能约定？", (
        Option("yes_enforced", "有且基本执行", ordinal=3),
        Option("yes_unstable", "有但执行不稳定", ordinal=2),
        Option("no", "没有", ordinal=1),
        Option("dk", "不清楚", NA_DONT_KNOW),
    )),
    Field(id="P14", module="P", section=SECTION_P,
          prompt="宿舍公共空间主要承担哪些功能？", kind="multi", required=True,
          options=(Option("rest", "休息"), Option("study", "学习"),
                   Option("storage", "储物"), Option("fun", "娱乐"),
                   Option("wash", "洗漱"), Option("dining", "餐饮准备"),
                   Option("dry", "衣物晾晒"), Option("other", "其他"))),
    _single("P15", "宿舍公共区域的物品与收纳状态更接近哪种？", (
        Option("tidy", "物品有固定位置且较整齐", ordinal=4),
        Option("some", "有一定收纳但偶尔杂乱", ordinal=3),
        Option("many", "物品较多且经常堆放", ordinal=2),
        Option("messy", "长期存在明显杂乱", ordinal=1),
        Option("dk", "不方便判断", NA_DECLINE),
    )),
    _single("P16", "宿舍垃圾通常如何处理？", (
        Option("daily", "当天或及时清理", ordinal=4),
        Option("batch", "积累一段时间后集中处理", ordinal=3),
        Option("pile", "经常出现垃圾堆积", ordinal=1),
        Option("varies", "不固定", ordinal=2),
        Option("dk", "不方便回答", NA_DECLINE),
    )),
    _single("P17", "宿舍公共区域通常安静程度如何？", (
        Option("quiet", "通常比较安静", ordinal=4),
        Option("some", "偶尔有交谈或活动声", ordinal=3),
        Option("loud", "经常有较明显活动声", ordinal=2),
        Option("varies", "不同时段差异较大", ordinal=2),
        Option("dk", "不清楚", NA_DONT_KNOW),
    )),
    _single("P18", "宿舍公共空间布局更接近哪种？", (
        Option("single_use", "功能基本单一", ordinal=1),
        Option("zoning", "休息与学习有分区", ordinal=3),
        Option("multi_zone", "有多个明确功能区", ordinal=4),
        Option("mixed", "功能混用、经常调整", ordinal=2),
        Option("dk", "不清楚", NA_DONT_KNOW),
    )),
    _single("P19", "宿舍空调平均每天运行多久？", (
        Option("none", "不使用", ordinal=0),
        Option("lt2", "少于2小时", ordinal=1),
        Option("2to4", "2–4小时", ordinal=2),
        Option("4to6", "4–6小时", ordinal=3),
        Option("6to8", "6–8小时", ordinal=4),
        Option("gt8", "8小时以上", ordinal=5),
        Option("season", "季节差异大", ordinal=None),
        Option("dk", "不清楚", NA_DONT_KNOW),
    )),
    _single("P20", "宿舍自然采光情况如何？", (
        Option("good", "白天通常充足", ordinal=4),
        Option("mid", "一般", ordinal=3),
        Option("weak", "较弱", ordinal=2),
        Option("artificial", "主要依赖人工照明", ordinal=1),
        Option("dk", "不清楚", NA_DONT_KNOW),
    )),
    Field(id="P21", module="P", section=SECTION_P,
          prompt="公共设备实际使用频率如何？", kind="matrix", required=True,
          rows_from="P11", rows_exclude=("none",),
          levels=(Option("daily", "几乎每天", ordinal=4),
                  Option("several_week", "每周数次", ordinal=3),
                  Option("weekly", "每周约一次", ordinal=2),
                  Option("rare", "很少", ordinal=1),
                  Option("never", "从不", ordinal=0),
                  Option("dk", "不清楚", NA_DONT_KNOW),
                  Option("na", "不适用", NA_NOT_APPLICABLE))),
    _single("P22", "最近30天宿舍缴费或充值电费多少次？", (
        Option("0", "0次", ordinal=0),
        Option("1", "1次", ordinal=1),
        Option("2", "2次", ordinal=2),
        Option("3", "3次", ordinal=3),
        Option("4plus", "4次及以上", ordinal=4),
        Option("dk", "不清楚", NA_DONT_KNOW),
        Option("decline", "不愿回答", NA_DECLINE),
    ), required=False, hint="仅作辅助描述，不换算为用电量"),
]


# --------------------------------------------------------------------------
# M 模块：成员个人信息
# --------------------------------------------------------------------------

def _m(fid: str, prompt: str, options: tuple[Option, ...], required: bool = True) -> Field:
    return _single(fid, prompt, options, required=required)


FIELDS_M: list[Field] = [
    Field(id="M01", module="M", section=SECTION_M,
          prompt="最近30天，你实际在这间宿舍居住多少天？", kind="integer",
          required=True, min_value=0, max_value=30, unit="天"),
    Field(id="M02", module="M", section=SECTION_M,
          prompt="你个人拥有或经常带到宿舍使用的设备有哪些？", kind="multi",
          required=True, options=M02_DEVICES, quantity=True),
    Field(id="M03", module="M", section=SECTION_M,
          prompt="你所选个人设备目前状态如何？", kind="matrix", required=True,
          rows_from="M02", rows_exclude=("none",),
          levels=(Option("often", "经常使用", ordinal=4),
                  Option("sometimes", "偶尔使用", ordinal=3),
                  Option("spare", "备用", ordinal=2),
                  Option("idle", "闲置", ordinal=1),
                  Option("broken", "损坏待处理", ordinal=0))),
    _m("M04", "最近30天，你同时开启两种及以上个人设备的频率？",
       _freq5() + (Option("na", "不适用", NA_NOT_APPLICABLE),)),
    _m("M05", "最近30天，你使用大功率个人设备的频率？",
       _freq5() + (Option("na", "不适用", NA_NOT_APPLICABLE),)),
    _m("M06", "最近30天，你在宿舍烧水、加热食物或使用加热设备的频率？",
       _freq5() + (Option("na", "不适用", NA_NOT_APPLICABLE),)),
    _m("M07", "最近30天，你为个人设备充电的频率？", _freq5()),
    _m("M08", "最近30天，23:00以后仍使用用电设备的频率？", _freq5()),
    _m("M09", "熄灯后，你继续使用手机、电脑或其他设备娱乐的频率？", _freq5()),
    _m("M10", "22:00以后使用大功率设备的频率？",
       _freq5() + (Option("na", "不适用", NA_NOT_APPLICABLE),)),
    _m("M11", "夜间睡觉期间，个人设备仍持续运行或亮屏/亮灯的频率？", _freq5()),
    _m("M12", "个人设备长时间处于待机或后台运行状态的频率？", _freq5()),
    _m("M13", "短暂离开座位或宿舍时，你不关闭正在使用设备的频率？", _freq5()),
    _m("M14", "充电完成后，你及时拔除充电器的频率？", _freq5()),
    _m("M15", "离开宿舍或离开较长时间时，忘记关闭灯或设备的频率？", _freq5()),
    _m("M16", "离开宿舍超过1小时前，你主动关闭不需要运行的设备的频率？", _freq5()),
    _m("M17", "白天有自然光时，你优先利用自然光而不是开启灯具的频率？", _freq5()),
    _m("M18", "使用空调时，你同时使用风扇辅助循环、适当调整设定等节能方式的频率？",
       _freq5() + (Option("na", "不适用", NA_NOT_APPLICABLE),)),
    _m("M19", "如果发现自己的用电习惯可以调整，你愿意改变的程度？", (
        Option("1", "完全不愿意", ordinal=1),
        Option("2", "不太愿意", ordinal=2),
        Option("3", "视情况", ordinal=3),
        Option("4", "比较愿意", ordinal=4),
        Option("5", "非常愿意", ordinal=5),
    )),
    _m("M20", "你关注宿舍电费或主动提醒室友注意用电的频率？", _freq5()),
    Field(id="M21", module="M", section=SECTION_M,
          prompt="最近30天，你进行以下活动的频率？", kind="matrix", required=True,
          rows=M21_ROWS, levels=M21_LEVELS,
          hint="按每周天数分档，不使用 1–5 频率量表"),
    Field(id="M22", module="M", section=SECTION_M,
          prompt="你通常会在哪些区域进行日常活动？", kind="multi", required=True,
          options=(Option("bed", "床铺"), Option("desk", "书桌"),
                   Option("shared_desk", "公共桌面"),
                   Option("shared_area", "宿舍公共区域"),
                   Option("bathroom", "卫浴区域"),
                   Option("balcony", "阳台/晾晒区"),
                   Option("outside", "宿舍外"), Option("other", "其他"))),
    _m("M23", "你参与宿舍公共事务（清洁、整理、采购、协调等）的频率？", _freq5()),
    _m("M24", "你的个人物品通常处于哪种状态？", (
        Option("fixed", "大多有固定位置", ordinal=4),
        Option("partial", "部分固定、部分临时放置", ordinal=3),
        Option("scattered", "经常分散在多个位置", ordinal=2),
        Option("many", "物品较多且难以归类", ordinal=1),
        Option("dk", "不方便判断", NA_DECLINE),
    )),
    _m("M25", "你主动整理个人物品或桌面区域的频率？", _freq5()),
    _m("M26", "目前你有多少暂时不用、等待整理/维修/丢弃的物品？", (
        Option("none", "没有", ordinal=0),
        Option("1to3", "1–3件", ordinal=1),
        Option("4to7", "4–7件", ordinal=2),
        Option("8plus", "8件及以上", ordinal=3),
        Option("unknown", "不清楚/不愿回答", NA_DECLINE),
    )),
    _m("M27", "你参与室友共同活动的频率？", _freq5()),
    _m("M28", "你独自进行学习、娱乐或休息活动的频率？", _freq5()),
    _m("M29", "你通常多久会从一项活动切换到另一项活动？", (
        Option("rare", "很少切换", ordinal=1),
        Option("2h", "约每2小时或更久", ordinal=2),
        Option("1h", "约每小时", ordinal=3),
        Option("30m", "约每30分钟", ordinal=4),
        Option("often", "经常在短时间内切换", ordinal=5),
        Option("varies", "不固定", ordinal=None),
    )),
    _m("M30", "当原定活动受到环境变化影响时，你调整地点、时间或方法的频率？",
       _freq5() + (Option("na", "不适用", NA_NOT_APPLICABLE),)),
    _m("M31", "你是否经常在同一时段并行进行两种及以上活动？", _freq5()),
    _m("M32", "你通常连续专注于同一项活动多长时间？", (
        Option("lt15", "少于15分钟", ordinal=1),
        Option("15to30", "15–30分钟", ordinal=2),
        Option("31to60", "31–60分钟", ordinal=3),
        Option("1to2h", "1–2小时", ordinal=4),
        Option("gt2h", "2小时以上", ordinal=5),
        Option("na", "不固定/不适用", NA_NOT_APPLICABLE),
    )),
    Field(id="M33", module="M", section=SECTION_M,
          prompt="以下协作行为与你的实际情况符合程度如何？", kind="matrix",
          required=True, rows=M33_ROWS,
          levels=_freq5() + (Option("na", "不适用", NA_NOT_APPLICABLE),)),
    _m("M34", "你的小件物品（文具、线材、配件等）通常如何存放？", (
        Option("fixed", "集中在固定位置", ordinal=4),
        Option("few_areas", "分成少数几个固定区域", ordinal=3),
        Option("scattered", "分散在多个区域", ordinal=2),
        Option("moving", "经常临时放置且位置变化", ordinal=1),
        Option("na", "不适用", NA_NOT_APPLICABLE),
    )),
    _m("M35", "你会保留暂时用不到、以后可能需要的物品吗？", (
        Option("1", "几乎不保留", ordinal=1),
        Option("2", "少量保留", ordinal=2),
        Option("3", "有时保留", ordinal=3),
        Option("4", "经常保留", ordinal=4),
        Option("5", "大量积累且较少清理", ordinal=5),
    )),
    _m("M36", "你最近30天购买或补充生活物资的频率？", (
        Option("never", "从未", ordinal=0),
        Option("monthly1", "每月1次左右", ordinal=1),
        Option("monthly23", "每月2–3次", ordinal=2),
        Option("weekly1", "每周1次左右", ordinal=3),
        Option("weekly_many", "每周多次", ordinal=4),
        Option("decline", "不愿回答", NA_DECLINE),
    )),
    _m("M37", "你的桌面、插排、线材和常用设备通常如何布局？", (
        Option("neat", "固定且整齐", ordinal=3),
        Option("mostly", "大体固定但偶尔调整", ordinal=2),
        Option("many_cables", "线材设备较多、经常重新连接", ordinal=1),
        Option("changing", "布局经常变化", ordinal=1),
        Option("na", "不适用", NA_NOT_APPLICABLE),
    )),
    Field(id="M38", module="M", section=SECTION_M,
          prompt="你实际使用各类个人设备的频率？", kind="matrix", required=True,
          rows_from="M02", rows_exclude=("none",),
          levels=(Option("daily", "每天", ordinal=5),
                  Option("several_week", "每周数次", ordinal=4),
                  Option("weekly", "每周约一次", ordinal=3),
                  Option("monthly", "每月数次", ordinal=2),
                  Option("rare", "几乎不用", ordinal=1),
                  Option("na", "不适用", NA_NOT_APPLICABLE))),
    _m("M39", "你通常几点入睡？", (
        Option("before21", "21:00前", ordinal=1),
        Option("21to22", "21:00–22:00", ordinal=2),
        Option("22to23", "22:00–23:00", ordinal=3),
        Option("23to24", "23:00–24:00", ordinal=4),
        Option("00to01", "00:00–01:00", ordinal=5),
        Option("after01", "01:00后", ordinal=6),
        Option("irregular", "不固定/不愿回答"),
    )),
    Field(id="M40", module="M", section=SECTION_M,
          prompt="你还有什么希望补充说明的情况？", kind="text", required=False,
          text_max_len=600,
          hint="请不要填写姓名、学号、手机号、门牌号或他人隐私",
          privacy_note="自由文本不参与匹配与聚类。"),
]


# --------------------------------------------------------------------------
# 问卷对象
# --------------------------------------------------------------------------

@dataclass
class Survey:
    version: str
    title: str
    intro: str
    fields: list[Field] = dc_field(default_factory=list)

    def __post_init__(self) -> None:
        self.by_id = {f.id: f for f in self.fields}

    # -- 分组 --
    @property
    def fields_a(self) -> list[Field]:
        return [f for f in self.fields if f.id.startswith("A")]

    @property
    def fields_p(self) -> list[Field]:
        return [f for f in self.fields if f.id.startswith("P")]

    @property
    def fields_m(self) -> list[Field]:
        return [f for f in self.fields if f.id.startswith("M")]

    def field(self, fid: str) -> Field:
        try:
            return self.by_id[fid]
        except KeyError:
            raise ValidationError(f"未知字段 {fid}", fid, "unknown_field")

    # -- 动态矩阵行 --
    def matrix_rows(self, field: Field, answers: dict[str, Answer]) -> list[MatrixRow]:
        if field.rows_from:
            src = answers.get(field.rows_from)
            codes: list[str] = []
            if src is not None and isinstance(src.value, dict):
                codes = list(src.value.get("choices") or [])
            src_field = self.field(field.rows_from)
            rows = [MatrixRow(c, src_field.option(c).label)
                    for c in codes
                    if c not in field.rows_exclude and src_field.option(c)]
            return rows
        return list(field.rows)

    def validate_answer(self, fid: str, payload, answers: dict[str, Answer]) -> Answer:
        field = self.field(fid)
        if not field_visible(field, answers, self.by_id):
            raise ValidationError(f"{fid} 在当前跳题路径下不可回答", fid, "not_visible")
        if field.kind == "matrix":
            rows = self.matrix_rows(field, answers)
            expected = {r.code for r in rows}
            provided = set((payload or {}).get("rows", {}).keys()) if isinstance(payload, dict) else set()
            missing = expected - provided
            if field.required and missing:
                raise ValidationError(
                    f"{fid} 还有 {len(missing)} 个设备/项目未选择状态", fid, "matrix_incomplete")
            unknown = provided - expected
            if unknown:
                raise ValidationError(
                    f"{fid} 包含不适用于当前选择的行：{','.join(sorted(unknown))}", fid, "unknown_row")
            return validate_field(field, payload, rows)
        return validate_field(field, payload)

    def missing_required(self, answers: dict[str, Answer],
                         modules: tuple[str, ...] = ("A", "M")) -> list[str]:
        """成员提交时只校验 A/M 模块；P 模块属于宿舍层（第 2.2 节）。"""
        scope = [f for f in self.fields if f.module in modules]
        return required_missing(scope, answers, self.by_id)

    # -- 展示用定义（前端渲染） --
    def as_dict(self) -> dict:
        def opt_dict(o: Option) -> dict:
            return {"code": o.code, "label": o.label, "na": o.na,
                    "ordinal": o.ordinal, "weekly_days": o.weekly_days}

        out_fields = []
        for f in self.fields:
            out_fields.append({
                "id": f.id,
                "module": f.module,
                "section": f.section,
                "prompt": f.prompt,
                "kind": f.kind,
                "required": f.required,
                "options": [opt_dict(o) for o in f.options],
                "levels": [opt_dict(o) for o in f.levels],
                "rows": [{"code": r.code, "label": r.label} for r in f.rows],
                "rows_from": f.rows_from,
                "rows_exclude": list(f.rows_exclude),
                "min_value": f.min_value,
                "max_value": f.max_value,
                "unit": f.unit,
                "conditions": f.conditions,
                "allows_skip": f.allows_skip,
                "hint": f.hint,
                "privacy_note": f.privacy_note,
                "quantity": f.quantity,
                "text_max_len": f.text_max_len,
            })
        return {
            "version": self.version,
            "title": self.title,
            "intro": self.intro,
            "fields": out_fields,
            "sections": [SECTION_A, SECTION_P, SECTION_M],
        }


SURVEY = Survey(
    version=SURVEY_VERSION,
    title="宿电智析 · 宿舍用电行为问卷 V2.0",
    intro=(
        "本问卷用于课程研究与宿舍用电行为分析；不收集姓名、学号、手机号和具体门牌号；"
        "宿舍总电量自愿填写；个人答案不向室友逐条展示。"
        "除特别注明外，所有频率题均指“最近30天”。"
    ),
    fields=[*FIELDS_A, *FIELDS_P, *FIELDS_M],
)

# 供其他模块引用的常量
PUBLIC_FIELDS = [f.id for f in SURVEY.fields_p]
PERSONAL_FIELDS = [f.id for f in SURVEY.fields_m]
FREQ_FIELDS = ["M04", "M05", "M06", "M07", "M08", "M09", "M10", "M11", "M12",
               "M13", "M14", "M15", "M16", "M17", "M18", "M19", "M20", "M23",
               "M25", "M27", "M28", "M30", "M31"]
