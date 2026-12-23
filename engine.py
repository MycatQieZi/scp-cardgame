"""SCP 卡牌对战 —— 核心规则引擎

设计三原则：
1. 项目等级 != 战力。object_class 只影响「维持成本」，不是强度。
2. 强即危险。压力（hazard）会反噬自己，顶爆收容容量即触发 K 级情景。
3. 信息不对称。对手场上的异常背面朝下，必须消耗 D 级人员才能翻牌。

在此之上，每种异常拥有**自己的收容协议**（cards.json 的 containment 字段驱动）：
雕像需要有人一直盯着、爬虫会适应一切反制手段、老人在墙体间穿行、
2317 的封印在倒数、2935 必然降临……卡牌强度由协议实况决定，而非固定数值。

本模块不含任何 I/O，便于 AI 与批量模拟复用。
"""

from __future__ import annotations

import itertools
import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

DATA_PATH = Path(__file__).parent / "data" / "cards.json"

SCOPE_VALUES = {"dark": 1, "vlam": 2, "keneq": 3, "ekhi": 4, "amida": 5}
INTENSITY_VALUES = {"notice": 1, "caution": 2, "warning": 3, "danger": 4, "critical": 5}

EFFECT_NAMES = {
    "erode": "侵蚀",
    "heal": "修复",
    "stabilize": "稳定",
    "discard": "精神侵蚀",
    "reveal": "揭示",
    "neutralize": "反制",
}

CARD_TYPE_NAMES = {
    "anomaly": "异常",
    "thaumiel": "Thaumiel",
    "counter": "反制",
    "personnel": "人员",
}

CONTAINMENT_NAMES = {
    "sentry": "目视看守",
    "adaptive": "适应增殖",
    "phase": "相位游荡",
    "seals": "封印倒数",
    "doom": "必然降临",
    "cognition": "不可描述",
    "refine": "物质转化",
    "reset": "末日预案",
    "contagion": "瘟疫医师",
    "outbreak": "疫情扩散",
    "replicate": "仿制增殖",
    "ward": "神庇",
    "banish": "无限空间",
    "hack": "网络渗透",
    "panic": "恐慌扩散",
    "possession": "附身",
    "compel": "强制命令",
    "desperation": "绝境",
    "stimulant": "兴奋剂",
    "instant": "一次性",
    "strangeness": "逃逸奇异性",
    "narrative": "叙事覆写",
    "intake": "无眠班次",
    "eye": "共生看护",
    "descent": "不断向下",
}

# ---- 全局平衡参数（调平衡时只改这里）----
START_INTEGRITY = 20
MAX_INTEGRITY = 20
MIN_INTEGRITY_CAP = 12    # 腐蚀下限：容量上限最多被啃到这么多
INTEGRITY_REGEN = 2       # 每回合回复量：必须低于典型输出，否则会僵局
AP_PER_TURN = 5           # 每回合行动点，用于支付部署费用与协议动作
MAX_FIELD = 3             # 收容位：场上异常数量上限
MAX_SENTRIES = 3          # 看护人员栏上限（D 级哨位，不占收容位）
START_HAND = 5
DRAW_PER_TURN = 2
DECK_SIZE = 30
TURN_LIMIT = 60           # 回合上限：超过则收容失败，判负（防止无限对峙）

_uid_counter = itertools.count(1)


# ======================================================================
# 卡牌定义
# ======================================================================


@dataclass(frozen=True)
class Card:
    id: str
    name: str
    cn_name: str
    object_class: str
    card_type: str
    cost: int
    upkeep: int
    scope: str
    intensity: str
    effect: str
    hazard: int
    tags: tuple[str, ...]
    flavor: str
    counters: tuple[str, ...] = ()
    mechanic: str = ""                       # 该卡专属机制的玩家可见说明
    proto: dict = field(default_factory=dict, hash=False)  # 收容协议数值

    @property
    def containment(self) -> str:
        return self.proto.get("type", "")

    def p(self, key: str, default=0):
        """读协议参数。"""
        return self.proto.get(key, default)

    @property
    def scope_val(self) -> int:
        return SCOPE_VALUES[self.scope]

    @property
    def intensity_val(self) -> int:
        return INTENSITY_VALUES[self.intensity]

    @property
    def is_anomaly(self) -> bool:
        return self.card_type == "anomaly"

    @property
    def is_counter(self) -> bool:
        return self.card_type == "counter"

    @property
    def is_thaumiel(self) -> bool:
        return self.card_type == "thaumiel"

    @property
    def is_personnel(self) -> bool:
        return self.card_type == "personnel"


def load_cards() -> dict[str, Card]:
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    cards = {}
    for c in raw["cards"]:
        cards[c["id"]] = Card(
            id=c["id"],
            name=c["name"],
            cn_name=c["cn_name"],
            object_class=c["object_class"],
            card_type=c["card_type"],
            cost=c["cost"],
            upkeep=c["upkeep"],
            scope=c["scope"],
            intensity=c["intensity"],
            effect=c["effect"]["type"],
            hazard=c["hazard"],
            tags=tuple(c["tags"]),
            flavor=c["flavor"],
            counters=tuple(c.get("counters", ())),
            mechanic=c.get("mechanic", ""),
            proto=dict(c.get("containment") or {}),
        )
    return cards


def effect_name(card: Card) -> str:
    """通用效果动词的中文名。"""
    return EFFECT_NAMES.get(card.effect, card.effect)


def protocol_name(card: Card) -> str:
    """该卡收容协议的中文名（无协议返回空）。"""
    return CONTAINMENT_NAMES.get(card.containment, "")


def _generic_lines(card: Card) -> list[str]:
    """通用效果结算的说明（由引擎数值生成，保证与实现一致）。"""
    n = card.intensity_val
    # 这些协议自己接管了回合结算（见 end_turn 的 continue），不再显示通用行
    if card.containment in ("sentry", "seals", "doom"):
        return []
    if card.effect == "erode":
        return [f"回合结束时：对对手造成 {n} 点收容损伤。"]
    if card.effect == "heal":
        return [f"回合结束时：回复自己 {n} 点收容容量（上限 {MAX_INTEGRITY}）。"]
    if card.effect == "stabilize":
        return [f"回合结束时：回复自己 {max(1, n // 2)} 点收容容量。"]
    if card.effect == "discard":
        return [f"回合结束时：使对手随机弃掉 {card.p('discard_extra', 1)} 张手牌。"]
    if card.effect == "reveal":
        if card.is_personnel:
            return []
        return ["回合结束时：随机翻开对手场上一张背面朝下的异常（不触发反噬）。"]
    if card.effect == "neutralize":
        cs = "、".join(card.counters) if card.counters else "（未指定）"
        return [
            f"打出时：压制对手场上一张带【{cs}】标签的异常并将其移出场上；"
            "本牌进入弃牌堆。"
        ]
    return []


def effect_text(card: Card) -> str:
    """卡面机制说明。协议部分由 cards.json 的数值参数程序化生成，
    绝不会出现「说明与实现脱节」。"""
    lines: list[str] = []
    k = card.containment
    n = card.intensity_val
    if k == "sentry":
        lines.append(
            f"【目视看守】必须维持 {card.p('need', 1)} 名看护者"
            "（D 级哨位，或场上带【眼 eyes】标签的异常自动盯防）。"
        )
        lines.append(
            "看护到位：完全压制——不造成伤害，压力记 0（维持成本仍需支付）。"
        )
        lines.append(
            f"看护被抽调 / 致盲 / 失去意识：收容失效——它扑向对手的设施，"
            f"每回合造成 {card.p('breach_base', n)} + 失效等级 点损伤，"
            f"失效等级每回合 +{card.p('breach_step', 1)} 并全额计入你的压力。"
            "重新指派看护可清空失效等级。"
        )
        if card.p("wrath"):
            lines.append(
                f"禁忌：对手派 D 级人员窥见其真容时，"
                f"会立刻遭到 {card.p('wrath')} 点报复性损伤。"
            )
    elif k == "adaptive":
        lines.append(
            "【适应增殖】任何反制手段对它都无效——反制牌打上去只会让它「学会」："
            f"压力与伤害各 +{card.p('adapt_gain', 1)}，且反制牌照常消耗。"
        )
        lines.append(
            f"主动废除时它不会死亡，而是带着适应回到你的手牌"
            f"（压力 +{card.p('adapt_gain', 1)}）：只能共存，不能根除。"
        )
    elif k == "phase":
        lines.append(
            "【相位游荡】它在墙体之间穿行，显形与潜行逐回合交替。"
            "潜行回合：无法被反制牌指定、不造成伤害，"
            "但会拖走对手 1 名看护哨位（消失在腐蚀污渍里）。"
        )
        if card.p("corrode"):
            lines.append(
                f"显形回合：除正常效果外，永久腐蚀对手设施，"
                f"使其收容容量上限 -{card.p('corrode')}"
                f"（下限 {MIN_INTEGRITY_CAP}）。"
            )
    elif k == "seals":
        lines.append(
            f"【封印倒数】部署时共 {card.p('seals', 5)} 道封印，"
            "每回合自行剥落 1 道；"
            f"每回合可支付 {card.p('reseal_cost', 2)} 行动点加固 1 道。"
        )
        lines.append(
            f"封印归零：门后的东西现世——对手设施受 {card.p('final_enemy', 12)} 点、"
            f"你的设施受 {card.p('final_self', 6)} 点损伤，随后本牌离场。"
            "它是一件必然到期的武器。"
        )
    elif k == "doom":
        lines.append(
            f"【必然降临】倒计时 {card.p('doom_turns', 6)} 回合，无法被阻止——"
            "它不是手段，是结局。"
        )
        lines.append(
            f"倒计时归零：双方设施各受 {card.p('doom_damage', 12)} 点毁灭损伤，"
            "本牌离场。只有 K 级预案（SCP-2000）能在它之后站起来。"
        )
    elif k == "cognition":
        lines.append(
            "【不可描述】无法被 D 级人员揭示，也无法被反制牌指定——"
            "你无法描述一个记不住的东西。"
        )
        if card.p("self_damage"):
            lines.append(
                f"认知负担：每回合结束时你的收容容量 -{card.p('self_damage')}。"
            )
    elif k == "refine":
        lines.append(
            f"【物质转化】部署时把最多 {card.p('refine', 2)} 张手牌送入转换机，"
            "每张随机替换为另一份档案（费用与机制完全随机——可能是救命牌，也可能是灾难）。"
        )
    elif k == "reset":
        lines.append(
            f"【末日预案】部署时启动一次：你的收容容量恢复至上限，"
            "并清空己方全部失效 / 适应层数。"
        )
        if card.p("collapse"):
            lines.append(
                f"预案只有一次：本牌离场时设施失去庇护，自身容量 -{card.p('collapse')}。"
            )
    elif k == "contagion":
        lines.append(
            f"【瘟疫医师】它把场上每个带【{card.p('contagion_tag', 'infectious')}】"
            f"标签的异常都当作待治疗者：每个此类异常令其伤害 +{card.p('contagion_bonus', 2)}。"
            "疫情越重，它越忙。"
        )
    elif k == "outbreak":
        lines.append(
            f"【疫情扩散】每 {card.p('spread_every', 2)} 回合，扩散层数 +1："
            "伤害与压力同步增长，永不停歇。"
            "反制它只会制造新的免疫株——除非在早期。"
        )
    elif k == "replicate":
        lines.append(
            "【仿制增殖】每回合结束，若你的收容位有空，"
            "它会复制场上任意一份档案作为自己的仿制品"
            "（压力减半，不会再次被复制）。"
        )
    elif k == "ward":
        lines.append(
            "【神庇】每回合可替己方挡下 1 次反制（反制牌照常消耗但无效）。"
        )
        if card.p("self_damage"):
            lines.append(
                f"代价：祂每回合索取 {card.p('self_damage')} 点收容容量。"
            )
    elif k == "banish":
        lines.append(
            "【无限空间】每回合结束吸走对手 1 张手牌并永久移出本局"
            "（它们只是「还没走出来」），并回复你 1 点容量。"
        )
    elif k == "hack":
        lines.append(
            f"【网络渗透】对手使用反制牌时需额外支付 {card.p('tax', 1)} 行动点。"
        )
        lines.append("每回合结束窃取对手 1 张手牌的信息（公开其内容）。")
    elif k == "panic":
        lines.append(
            f"【恐慌扩散】对手每回合流失 {card.p('sentinel_drain', 1)} 名看护哨位，"
            "其精神侵蚀效果翻倍。"
        )
        lines.append("它不针对任何人——它让所有人开始针对彼此。")
    elif k == "possession":
        lines.append(
            "【附身】每回合结束说服对手 1 名看护哨位叛变，"
            "转为你自己的看护（优先补上你最危急的看守缺口）。"
        )
    elif k == "compel":
        lines.append(
            "【强制命令】对手若本回合没有打出任何牌，"
            "回合结束时额外弃掉 1 张手牌（「你还没把面包分给我」）。"
        )
    elif k == "desperation":
        lines.append(
            f"【绝境】当你自身容量 ≤ {card.p('trigger_integrity', 8)} 时，"
            f"它的伤害 +{card.p('bonus', 2)}——故事在绝境里最响亮。"
        )
    elif k == "stimulant":
        lines.append(
            f"【兴奋剂】每回合你额外获得 {card.p('ap_bonus', 1)} 行动点"
            f"（心脏在替加班），代价是每回合自身容量 -{card.p('self_damage', 1)}。"
        )
    elif k == "instant":
        lines.append("【一次性】部署后立即生效并进入弃牌堆，不占用收容位。")
    elif k == "strangeness":
        lines.append(
            "【逃逸奇异性】它是一个自我传播的想法：场上每有 1 个带"
            f"【{'、'.join(card.p('spreads_via', ['cognitive', 'memetic']))}】"
            f"标签的异常（无论敌我），它的伤害 +{card.p('spread_damage', 1)}。"
            "想法不需要突破收容——它只需要听众。"
        )
    elif k == "narrative":
        lines.append(
            f"【叙事覆写】它对「平淡的剧情」失去耐心：每经过 2 回合，"
            f"造成的伤害 +{card.p('per_turn', 1)}（拖得越久，它写得越起劲）。"
        )
    elif k == "intake":
        lines.append(
            f"【无眠班次】每回合正常回复，但耐受层数 +1："
            f"每回合固定结算 {card.p('crash_min', 1)} 点心悸自伤，"
            f"且连续供应超过 {card.p('crash_every', 3)} 回合后，"
            "每多 1 回合自伤再 +1。咖啡因不生产精力，它只是预支。"
        )
    elif k == "descent":
        lines.append(
            f"【不断向下】每回合下行 1 层并回复；每下满 {card.p('every', 3)} 层，"
            f"深渊收一次路费（自身容量 -{card.p('depth_damage', 2)}，层数清零重来）。"
            "它稳定，因为下面永远还有下一层。"
        )
    elif k == "eye":
        lines.append(
            f"【共生看护】它从不眨眼：看护栏上限 +{card.p('slot_bonus', 1)}，"
            "并提供 1 个自动盯防位（【眼】）。"
        )
        if card.p("self_damage"):
            lines.append(
                f"替看守分担的回合它也很累：每回合自身容量 -{card.p('self_damage')}；"
                "没有失守目标时它很乖，不收费。"
            )

    lines.extend(_generic_lines(card))
    if card.is_personnel:
        lines.append(
            f"D 级人员的三种用法：①【揭示】翻开对手一张背面异常"
            f"（若其压力 ≥ 3，试验者承受等量反噬）；"
            f"②【看护】指派为己方【目视看守】型异常的哨位"
            f"（占用看护栏，基础上限 {MAX_SENTRIES} 人，可被【共生看护】扩编，不占收容位）；"
            f"③【调离】废除哨位以腾出人力。"
        )
    if card.counters and not card.is_counter:
        cs = "、".join(card.counters)
        lines.append(f"可被以下反制手段压制：【{cs}】")
    return "\n".join(lines) if lines else "（无描述）"


# ======================================================================
# 运行时状态
# ======================================================================


@dataclass
class FieldCard:
    """场上的一个异常。face_down 表示「对对手隐藏」。"""

    card: Card
    face_down: bool = True
    owner: int = 0
    # ---- 协议运行时状态 ----
    uid: int = field(default_factory=lambda: next(_uid_counter))
    watchers: int = 0     # 玩家指派的 D 级哨位数
    eyes: int = 0         # 友方【眼】标签异常提供的自动看护数（结算时刷新）
    breach: int = 0       # 失效等级（sentry）
    adapt: int = 0        # 适应 / 扩散层数（adaptive / outbreak）
    seals: int = -1       # 剩余封印（seals）
    timer: int = -1       # 倒计时（doom）
    submerged: bool = False  # phase：正在墙体里
    p_bonus: int = 0      # 条件性伤害加成（contagion / desperation 等）
    shielded: bool = False   # ward：本回合已被神庇挡过一次（标记用）
    mirrored: bool = False   # 1048 的仿制品，不参与再复制
    _eye_saving: bool = False  # eye：本回合确实替 D 级看了东西

    def __post_init__(self):
        c = self.card
        k = c.containment
        if k == "seals":
            self.seals = c.p("seals", 5)
        elif k == "doom":
            self.timer = c.p("doom_turns", 6)
        elif k == "phase":
            self.submerged = bool(c.p("start_phase", 1))
        self.adapt = int(c.p("start_adapt", 0))

    # ---- 派生实况 ----
    @property
    def watch_total(self) -> int:
        return self.watchers + self.eyes

    @property
    def is_watched(self) -> bool:
        if self.card.containment != "sentry":
            return True
        return self.watch_total >= self.card.p("need", 1)

    @property
    def phase_hidden(self) -> bool:
        """正在穿墙：打不到它，也不造成伤害。"""
        return self.card.containment == "phase" and self.submerged

    @property
    def immune_to_counter(self) -> bool:
        """反制牌对它无效（但反制牌仍会被消耗）。"""
        k = self.card.containment
        if k in ("adaptive", "cognition", "doom"):
            return True
        if self.phase_hidden:
            return True
        return False

    @property
    def immune_to_reveal(self) -> bool:
        return self.card.containment == "cognition"

    @property
    def effective_hazard(self) -> int:
        """压力按收容实况折算：压制到位 = 0；失效 / 失控则逐回合加压。"""
        if self.card.containment == "sentry" and self.is_watched:
            return 0
        h = self.card.hazard + self.breach + self.adapt
        if self.mirrored:
            h = (h + 1) // 2
        return h

    @property
    def effective_power(self) -> int:
        """结算伤害用的强度。"""
        p = self.card.intensity_val + self.adapt + self.p_bonus
        if self.phase_hidden:
            return 0
        if self.mirrored:
            p = max(1, p - 1)
        return p

    @property
    def status(self) -> str:
        """给 UI / 日志的一行收容实况。"""
        c = self.card
        k = c.containment
        if k == "sentry":
            need = c.p("need", 1)
            if self.is_watched:
                return f"已压制（看护 {self.watch_total}/{need}）"
            return f"收容失效 Lv.{self.breach}（看护 {self.watch_total}/{need}）"
        if k == "adaptive":
            return f"适应层数 {self.adapt}"
        if k == "phase":
            return "潜行于墙体（无法被指定）" if self.submerged else "显形中"
        if k == "seals":
            return f"剩余封印 {self.seals}/{c.p('seals', 5)}"
        if k == "doom":
            return f"倒计时 {self.timer} 回合"
        if k == "cognition":
            return "不可描述（免疫揭示与反制）"
        if k == "outbreak":
            return f"扩散层数 {self.adapt}"
        if k == "contagion":
            return f"正在治疗 {self.p_bonus // max(1, c.p('contagion_bonus', 2))} 个患者"
        if k == "ward":
            return "本回合已挡下一次反制" if self.shielded else "庇护可用"
        if k == "banish":
            return "有人还没走出来"
        if k == "intake":
            return f"耐受层数 {self.adapt}（连续加班 {self.adapt + 1} 天）"
        if k == "descent":
            return f"已下行 {self.adapt} 层"
        if k == "eye":
            return "正在替看守盯梢" if self._eye_saving else "待命（没有需要代看的目标）"
        if k in ("panic", "possession", "hack", "compel", "stimulant", "refine", "reset", "replicate", "desperation"):
            return ""
        return ""

    def __str__(self) -> str:
        if self.face_down:
            return "■ 未知异常"
        base = f"{self.card.name}（{self.card.cn_name}）"
        st = self.status
        return f"{base} [{st}]" if st else base


@dataclass
class Sentinel:
    """看护哨位：一名被指派盯防特定异常的 D 级人员。"""

    card: Card
    uid: int = field(default_factory=lambda: next(_uid_counter))
    watching_uid: int = 0

    def __str__(self) -> str:
        return f"{self.card.cn_name}（哨位）"


@dataclass
class PlayerState:
    index: int
    name: str
    integrity: int = START_INTEGRITY
    integrity_cap: int = MAX_INTEGRITY   # 会被 SCP-106 腐蚀
    ap: int = AP_PER_TURN
    deck: list[Card] = field(default_factory=list)
    hand: list[Card] = field(default_factory=list)
    board: list[FieldCard] = field(default_factory=list)
    sentries: list[Sentinel] = field(default_factory=list)
    discard: list[Card] = field(default_factory=list)
    revealed_ids: set[str] = field(default_factory=set)
    played_this_turn: bool = False
    banished: list[Card] = field(default_factory=list)  # 被移出本局的档案

    @property
    def pressure(self) -> int:
        """收容压力 = 场上各异常按收容实况折算的压力之和。"""
        return sum(fc.effective_hazard for fc in self.board)

    @property
    def upkeep_total(self) -> int:
        return sum(fc.card.upkeep for fc in self.board)

    def anomaly(self, uid: int) -> Optional[FieldCard]:
        for fc in self.board:
            if fc.uid == uid:
                return fc
        return None

    def eyes_pool(self) -> int:
        """场上带【眼】标签、且正在显形的异常提供的自动看护位。"""
        return sum(
            1 for fc in self.board if "eyes" in fc.card.tags and not fc.phase_hidden
        )

    def sentry_cap(self) -> int:
        """看护栏上限：基础 3 名，带【共生看护】协议的异常可扩编。"""
        return MAX_SENTRIES + sum(
            fc.card.p("slot_bonus", 1)
            for fc in self.board
            if fc.card.containment == "eye"
        )

    def sentries_for(self, uid: int) -> list[Sentinel]:
        return [s for s in self.sentries if s.watching_uid == uid]

    def draw(self, n: int = 1) -> list[Card]:
        drawn = []
        for _ in range(n):
            if not self.deck:
                # 牌库空了：把弃牌堆洗回去，模拟基金会的档案复用
                if self.discard:
                    self.deck = self.discard[:]
                    self.discard.clear()
                    random.shuffle(self.deck)
                else:
                    break
            drawn.append(self.deck.pop())
        self.hand.extend(drawn)
        return drawn


class GameError(Exception):
    pass


@dataclass
class LogEntry:
    turn: int
    actor: str
    text: str


# ======================================================================
# 对局
# ======================================================================


class Game:
    def __init__(self, seed: Optional[int] = None, verbose: bool = False):
        self.cards = load_cards()
        self.rng = random.Random(seed)
        self.verbose = verbose
        self.players = [
            PlayerState(index=0, name="基金会"),
            PlayerState(index=1, name="异常"),
        ]
        self.turn = 0
        self.current = 0
        self.log: list[LogEntry] = []
        self.winner: Optional[int] = None
        self.end_reason: str = ""
        self._build_decks()
        self._mulligan()

    # ---------- 初始化 ----------

    def _build_decks(self) -> None:
        """牌库构筑：关键卡有保底数量，其余按权重随机。

        之前的纯加权抽样会让 D 级人员几乎摸不到（33 张池子里只有 1 种 D 级，
        加权后前 30 张期望 0.6 张），看护 / 揭示机制根本无从谈起，所以改成保底制。
        """
        pool = list(self.cards.values())
        by_id = {c.id: c for c in pool}
        # 每种卡最多带 2 份
        max_copies = 2
        minimum: dict[str, int] = {
            "d-class": 5,                              # 没有 D 级就没有看护与揭示
            "mtf": 2,
            "amnestic": 2,
        }
        weights = {"anomaly": 3, "counter": 2, "thaumiel": 2, "personnel": 2}
        for p in self.players:
            deck: list[Card] = []
            for cid, want in minimum.items():
                card = by_id.get(cid)
                if card:
                    deck.extend([card] * want)
            weighted: list[Card] = []
            for c in pool:
                already = sum(1 for x in deck if x.id == c.id)
                copies = min(max_copies, weights.get(c.card_type, 1))
                for _ in range(max(0, copies - already)):
                    weighted.append(c)
            self.rng.shuffle(weighted)
            while len(deck) < DECK_SIZE and weighted:
                deck.append(weighted.pop())
            p.deck = deck
            self.rng.shuffle(p.deck)

    def _mulligan(self) -> None:
        for p in self.players:
            drawn = p.draw(START_HAND)
            names = "、".join(c.cn_name for c in drawn)
            self.log.append(
                LogEntry(0, p.name, f"起手抽了 {len(drawn)} 张：{names}")
            )

    # ---------- 查询 ----------

    def opponent(self, idx: int) -> PlayerState:
        return self.players[1 - idx]

    def me(self) -> PlayerState:
        return self.players[self.current]

    def view_of(self, viewer: int) -> PlayerState:
        return self.players[viewer]

    def log_msg(self, text: str) -> None:
        who = self.players[self.current].name
        self.log.append(LogEntry(self.turn, who, text))
        if self.verbose:
            print(f"  [{who}] {text}")

    def _sync(self) -> None:
        """刷新所有派生缓存：自动看护分配、条件伤害加成。"""
        for p in self.players:
            pool = p.eyes_pool()
            # 眼豆优先盯防最危急的哨位型异常
            need_watch = sorted(
                (
                    fc
                    for fc in p.board
                    if fc.card.containment == "sentry" and not fc.is_watched
                ),
                key=lambda fc: (-fc.breach, -fc.card.hazard),
            )
            for fc in p.board:
                if fc.card.containment == "sentry" and fc.is_watched:
                    fc.breach = 0
                fc.eyes = 0
            for fc in need_watch:
                if pool <= 0:
                    break
                gap = fc.card.p("need", 1) - fc.watchers
                give = min(gap, pool)
                fc.eyes = give
                pool -= give
            # 条件加成
            for fc in p.board:
                c = fc.card
                fc.p_bonus = 0
                if c.containment == "contagion":
                    tag = c.p("contagion_tag", "infectious")
                    patients = sum(
                        1
                        for q in self.players
                        for o in q.board
                        if tag in o.card.tags and o.uid != fc.uid
                    )
                    fc.p_bonus = patients * c.p("contagion_bonus", 2)
                elif c.containment == "desperation" and p.integrity <= c.p(
                    "trigger_integrity", 8
                ):
                    fc.p_bonus = c.p("bonus", 2)
                elif c.containment == "panic":
                    fc.p_bonus = c.p("bonus", 0)
                elif c.containment == "strangeness":
                    # 一个想法通过「有思想的异常」传播：场上带认知类标签的卡越多越危险
                    spread = sum(
                        1
                        for q in self.players
                        for o in q.board
                        if o.uid != fc.uid
                        and set(c.p("spreads_via", ["cognitive", "memetic"]))
                        & set(o.card.tags)
                    )
                    fc.p_bonus = spread * c.p("spread_damage", 1)
                elif c.containment == "narrative":
                    # 故事越往后写，作者越无聊：伤害随回合数递增
                    fc.p_bonus = (self.turn // 2) * c.p("per_turn", 1)

    # ---------- 合法动作枚举 ----------

    def legal_reveal_targets(self, idx: int) -> list[int]:
        """D 级人员可翻的对手背面卡索引。"""
        opp = self.opponent(idx)
        return [
            i
            for i, fc in enumerate(opp.board)
            if fc.face_down and not fc.immune_to_reveal
        ]

    def legal_watch_targets(self, idx: int) -> list[int]:
        """可指派 D 级哨位的己方异常索引。"""
        p = self.players[idx]
        if len(p.sentries) >= p.sentry_cap():
            return []
        return [
            i
            for i, fc in enumerate(p.board)
            if fc.card.containment == "sentry"
            and fc.watch_total < fc.card.p("need", 1)
        ]

    def legal_counter_targets(self, idx: int, card: Card) -> list[int]:
        """反制牌可指定的对手异常索引（含标签克制与协议免疫判定）。"""
        opp = self.opponent(idx)
        out = []
        for i, fc in enumerate(opp.board):
            if fc.immune_to_counter:
                # 适应型异常仍然「可被尝试」——但要付出学费
                if fc.card.containment == "adaptive":
                    out.append(i)
                continue
            if not self._counter_matches(card, fc.card):
                continue
            out.append(i)
        return out

    def counter_cost(self, idx: int, card: Card) -> int:
        """对手使用反制牌的实际 AP 花费（SCP-079 的渗透税）。"""
        opp = self.opponent(idx)
        tax = sum(
            fc.card.p("tax", 1)
            for fc in opp.board
            if fc.card.containment == "hack"
        )
        return card.cost + tax

    def legal_plays(self, idx: int) -> list[int]:
        """返回可打出（部署 / 使用 / 指派）的手牌索引。"""
        p = self.players[idx]
        out = []
        for i, c in enumerate(p.hand):
            if c.is_counter:
                if self.counter_cost(idx, c) > p.ap:
                    continue
                if not self.legal_counter_targets(idx, c) and c.containment != "adaptive":
                    # 只能用来交学费的目标也算可打（AI 自己会避免）
                    continue
                out.append(i)
            elif c.is_personnel:
                if c.cost > p.ap:
                    continue
                if self.legal_reveal_targets(idx) or self.legal_watch_targets(idx):
                    out.append(i)
            else:  # anomaly / thaumiel
                if c.cost > p.ap:
                    continue
                if not c.proto.get("instant") and len(p.board) >= MAX_FIELD:
                    continue
                if c.effect in ("heal", "stabilize") and any(
                    fc.card.effect in ("heal", "stabilize") for fc in p.board
                ):
                    continue
                out.append(i)
        return out

    def legal_reseal_targets(self, idx: int) -> list[int]:
        """可加固封印的己方异常索引。"""
        p = self.players[idx]
        out = []
        for i, fc in enumerate(p.board):
            c = fc.card
            if c.containment != "seals":
                continue
            if p.ap < c.p("reseal_cost", 2):
                continue
            if fc.seals >= c.p("seals", 5):
                continue
            out.append(i)
        return out

    def legal_sentinel_posts(self, idx: int) -> list[int]:
        """可被调离的哨位索引。"""
        return list(range(len(self.players[idx].sentries)))

    # ---------- 动作执行 ----------

    def play_card(self, idx: int, hand_index: int, target: Optional[int] = None) -> None:
        if self.winner is not None:
            raise GameError("对局已结束")
        if idx != self.current:
            raise GameError("不是你的回合")
        p = self.players[idx]
        if not (0 <= hand_index < len(p.hand)):
            raise GameError("无效的手牌索引")

        card = p.hand[hand_index]

        if card.is_anomaly or card.is_thaumiel:
            if card.cost > p.ap:
                raise GameError(f"行动点不足：需要 {card.cost}，当前 {p.ap}")
            instant = bool(card.proto.get("instant"))
            if not instant and len(p.board) >= MAX_FIELD:
                raise GameError(f"收容位已满（上限 {MAX_FIELD}）")
            if card.effect in ("heal", "stabilize"):
                if any(fc.card.effect in ("heal", "stabilize") for fc in p.board):
                    raise GameError(
                        "同类异常收容互相干扰：场上已有回复类异常，无法再部署第二张"
                    )
            p.hand.pop(hand_index)
            p.ap -= card.cost
            p.played_this_turn = True
            if instant:
                p.discard.append(card)
                self.log_msg(f"启用了 {card.name}（{card.cn_name}），一次性消耗")
                self._on_deploy(idx, FieldCard(card=card, face_down=False, owner=idx))
            else:
                fc = FieldCard(card=card, face_down=True, owner=idx)
                p.board.append(fc)
                self.log_msg(
                    f"部署了 {card.name}（{card.cn_name}），消耗 {card.cost} 行动点"
                    + (f"｜{fc.status}" if fc.status else "")
                )
                self._sync()
                self._on_deploy(idx, fc)

        elif card.is_counter:
            opp = self.opponent(idx)
            cost = self.counter_cost(idx, card)
            if cost > p.ap:
                extra = cost - card.cost
                raise GameError(
                    f"行动点不足：需要 {card.cost}"
                    + (f"（对手的网络渗透额外收取 {extra}）" if extra else "")
                    + f"，当前 {p.ap}"
                )
            targets = self.legal_counter_targets(idx, card)
            if target is None or target not in targets:
                if not opp.board:
                    raise GameError("对手场上没有异常，反制牌无目标")
                raise GameError(
                    f"{card.name} 无法指定该目标（标签不克制，或它已免疫当前收容状态）"
                )
            p.hand.pop(hand_index)
            p.ap -= cost
            p.discard.append(card)
            p.played_this_turn = True
            self._apply_counter(idx, card, opp, target)

        else:  # personnel —— D 级人员
            if card.cost > p.ap:
                raise GameError(f"行动点不足：需要 {card.cost}，当前 {p.ap}")
            mode = card.proto.get("mode", "reveal")
            revealable = self.legal_reveal_targets(idx)
            watchable = self.legal_watch_targets(idx)
            if target is None:
                if revealable:
                    raise GameError("必须指定一个背面朝下的对手异常")
                if watchable:
                    raise GameError("必须指定一个需要看护的己方异常")
                raise GameError("当前没有合法的 D 级任务目标")
            # 先校验目标再消耗手牌（避免报错吞牌）
            if target < 0:
                bi = -target - 1
                if bi not in watchable:
                    raise GameError("该异常不需要更多看护，或看护人员栏已满")
            else:
                if target not in revealable:
                    raise GameError("必须指定一个可揭示的背面异常（不可描述的目标被拒绝）")
            p.hand.pop(hand_index)
            p.ap -= card.cost
            p.played_this_turn = True
            if target < 0:
                # 负数索引 = 指派为己方哨位（-1 对应 board[0]）
                bi = -target - 1
                fc = p.board[bi]
                p.sentries.append(Sentinel(card=card, watching_uid=fc.uid))
                fc.watchers += 1
                self.log_msg(
                    f"指派 {card.cn_name} 盯防 {fc.card.cn_name}"
                    f"（看护 {fc.watch_total}/{fc.card.p('need', 1)}）"
                )
                self._sync()
            else:
                opp = self.opponent(idx)
                p.discard.append(card)
                fc = opp.board[target]
                fc.face_down = False
                p.revealed_ids.add(fc.card.id)
                self.log_msg(f"派出 {card.cn_name} 试验，揭示了对手的 {fc.card.name}")
                self._sync()
                self._trigger_hazard_penalty(idx, fc)

    def assign_sentinel(self, idx: int, hand_index: int, board_index: int) -> None:
        """把 D 级人员指派为己方异常的看护哨位（不占收容位）。"""
        self.play_card(idx, hand_index, target=-board_index - 1)

    def reseal(self, idx: int, board_index: int) -> None:
        """支付行动点加固一道封印（SCP-2317）。"""
        if self.winner is not None:
            raise GameError("对局已结束")
        if idx != self.current:
            raise GameError("不是你的回合")
        p = self.players[idx]
        if board_index not in self.legal_reseal_targets(idx):
            raise GameError("无法加固：封印已满 / 行动点不足 / 目标不是封印型异常")
        fc = p.board[board_index]
        p.ap -= fc.card.p("reseal_cost", 2)
        fc.seals += 1
        self.log_msg(
            f"加固了 {fc.card.cn_name} 的封印：剩余 {fc.seals}"
            f"（消耗 {fc.card.p('reseal_cost', 2)} 行动点）"
        )

    def decommission(self, idx: int, board_index: int) -> None:
        """主动废除自己的一个异常：支付一半维持成本，立刻卸掉它的压力。

        这是压力机制的核心决策点——你可以在被顶爆前主动拆掉自己的战力。
        某些协议有特殊离场行为（SCP-682 回手牌、SCP-2000 失去庇护）。
        """
        if self.winner is not None:
            raise GameError("对局已结束")
        if idx != self.current:
            raise GameError("不是你的回合")
        p = self.players[idx]
        sentinel_index = board_index - len(p.board)
        if board_index >= len(p.board):
            # 调离看护哨位
            if not (0 <= sentinel_index < len(p.sentries)):
                raise GameError("无效的场上索引")
            s = p.sentries.pop(sentinel_index)
            fc = p.anomaly(s.watching_uid)
            if fc:
                fc.watchers = max(0, fc.watchers - 1)
            p.discard.append(s.card)
            self.log_msg(f"调离了 {s.card.cn_name}（看守哨位）")
            self._sync()
            return

        fc = p.board[board_index]
        refund = max(1, fc.card.upkeep // 2)
        p.integrity -= refund
        p.board.pop(board_index)
        self._retire(idx, fc, "废除")
        self.log_msg(
            f"废除了自己的 {fc.card.name}，支付 {refund} 容量，压力降至 {p.pressure}"
        )
        self._sync()
        if p.integrity <= 0:
            self._end_game(1 - idx, f"{p.name} 收容容量归零")

    # ---------- 协议钩子 ----------

    def _counter_matches(self, counter: Card, target: Card) -> bool:
        """反制牌是否克制目标：反制牌的 counters 与目标 tags 有交集。"""
        return bool(set(counter.counters) & set(target.tags))

    def _apply_counter(self, idx: int, card: Card, opp: PlayerState, target: int) -> None:
        p = self.players[idx]
        fc = opp.board[target]
        # 1) 适应型：反制失败，反而强化目标
        if fc.card.containment == "adaptive":
            fc.adapt += fc.card.p("adapt_gain", 1)
            self.log_msg(
                f"{card.name} 对 {fc.card.name} 无效——它适应了这种手段，"
                f"压力与伤害升至 {fc.effective_hazard}/{fc.effective_power}"
            )
            self._sync()
            return
        # 2) 神庇：己方其他卡替它挡下
        ward = next(
            (w for w in opp.board if w.card.containment == "ward" and not w.shielded),
            None,
        )
        if ward:
            ward.shielded = True
            self.log_msg(
                f"{ward.card.name} 替 {fc.card.name} 挡下了 {card.name}"
            )
            self._sync()
            return
        if fc.immune_to_counter:
            self.log_msg(f"{card.name} 无法对 {fc.card.name} 生效（协议免疫）")
            self._sync()
            return
        # 3) 正常压制
        opp.board.pop(target)
        if "unkillable" in fc.card.tags:
            # 难以毁灭：被压制只是暂时退出，回到持有者手牌
            opp.hand.append(fc.card)
            self.log_msg(
                f"使用 {card.name} 压制了 {fc.card.name}，"
                f"但它拒绝死亡——回到了对手手牌"
            )
        else:
            opp.discard.append(fc.card)
            self.log_msg(f"使用 {card.name} 压制了对手的 {fc.card.name}")
        self._on_leave(idx, fc)
        self._sync()

    def _retire(self, idx: int, fc: FieldCard, reason: str) -> None:
        """异常离开场上时的协议结算（主动废除路径）。"""
        p = self.players[idx]
        c = fc.card
        if c.containment == "adaptive":
            c2 = self._adapted_copy(c, fc.adapt + c.p("adapt_gain", 1))
            p.hand.append(c2)
            self.log_msg(f"{c.name} 没有死——它带着适应回到了你的手牌")
            return
        if c.containment == "reset" and c.p("collapse"):
            p.integrity -= c.p("collapse")
            self.log_msg(f"{c.name} 的预案失去效力，设施容量 -{c.p('collapse')}")
        p.discard.append(c)
        # 被看管的哨位一并撤走
        self._release_sentries(fc)

    def _on_leave(self, attacker_idx: int, fc: FieldCard) -> None:
        """异常被对手压制离场时的协议结算。"""
        owner = self.players[fc.owner]
        c = fc.card
        if c.containment == "reset" and c.p("collapse"):
            owner.integrity -= c.p("collapse")
            self.log_msg(
                f"{owner.name} 的 {c.name} 预案失去效力，容量 -{c.p('collapse')}"
            )
        self._release_sentries(fc)

    def _release_sentries(self, fc: FieldCard) -> None:
        owner = self.players[fc.owner]
        gone = [s for s in owner.sentries if s.watching_uid == fc.uid]
        for s in gone:
            owner.sentries.remove(s)
            owner.discard.append(s.card)
        if gone:
            self.log_msg(
                f"{fc.card.cn_name} 离场，{len(gone)} 名看守人员被撤走"
            )

    def _adapted_copy(self, card: Card, adapt: int) -> Card:
        """生成「更适应」的卡副本（数值已固化，不再是同一张卡）。"""
        return Card(
            id=card.id,
            name=card.name,
            cn_name=card.cn_name,
            object_class=card.object_class,
            card_type=card.card_type,
            cost=card.cost,
            upkeep=card.upkeep,
            scope=card.scope,
            intensity=card.intensity,
            effect=card.effect,
            hazard=card.hazard + adapt,
            tags=card.tags,
            flavor=card.flavor,
            counters=card.counters,
            mechanic=card.mechanic,
            proto=dict(card.proto),
        )

    def _on_deploy(self, idx: int, fc: FieldCard) -> None:
        """部署时的一次性协议效果。"""
        p = self.players[idx]
        c = fc.card
        k = c.containment
        if k == "refine" and p.hand:
            n = min(c.p("refine", 2), len(p.hand))
            pool = list(self.cards.values())
            for _ in range(n):
                if not p.hand:
                    break
                i = self.rng.randrange(len(p.hand))
                old = p.hand.pop(i)
                new = self.rng.choice(pool)
                p.hand.append(new)
                self.log_msg(
                    f"{c.cn_name} 把 {old.cn_name} 转化成了 {new.cn_name}"
                    f"（费用 {new.cost}，压力 {new.hazard}）"
                )
        elif k == "reset":
            before = p.integrity
            p.integrity = p.integrity_cap
            for o in p.board:
                o.breach = 0
                o.adapt = 0
            self.log_msg(
                f"{c.cn_name} 启动末日预案：容量 {before} → {p.integrity}，"
                "全部失效 / 适应层数已清除"
            )
        elif k == "instant":
            # SCP-500：净化所有失控状态并回复
            for o in p.board:
                if o.breach or o.adapt:
                    self.log_msg(
                        f"{c.cn_name} 清除了 {o.card.cn_name} 的失控层数"
                    )
                o.breach = 0
                o.adapt = 0
            p.integrity = min(p.integrity_cap, p.integrity + c.intensity_val)
            self.log_msg(
                f"{c.cn_name} 生效：容量回复至 {p.integrity}（+{c.intensity_val}）"
            )
        self._sync()

    def _trigger_hazard_penalty(self, idx: int, fc: FieldCard) -> None:
        """揭示高压力异常 / 触犯禁忌时，试验者承受反噬。"""
        p = self.players[idx]
        c = fc.card
        if c.containment == "sentry" and c.p("wrath"):
            dmg = c.p("wrath")
            p.integrity -= dmg
            self.log_msg(
                f"{c.name} 被看见了不该被看见的东西：{dmg} 点报复性损伤"
                f"（{p.name} 剩 {p.integrity}）"
            )
            if p.integrity <= 0:
                self._end_game(1 - idx, f"{p.name} 收容容量归零")
            return
        if fc.effective_hazard >= 3:
            dmg = fc.effective_hazard
            p.integrity -= dmg
            self.log_msg(f"{c.name} 的反噬造成 {dmg} 点收容损伤")
            if p.integrity <= 0:
                self._end_game(1 - idx, f"{p.name} 收容容量归零")

    def _drain_sentries(self, victim: PlayerState, n: int, reason: str) -> None:
        """失去看护人员（被拖走 / 感染 / 叛变）。"""
        for _ in range(n):
            if not victim.sentries:
                return
            s = victim.sentries.pop(0)
            fc = victim.anomaly(s.watching_uid)
            if fc:
                fc.watchers = max(0, fc.watchers - 1)
            victim.discard.append(s.card)
            self.log_msg(f"{victim.name} 失去看守 {s.card.cn_name}：{reason}")
        self._sync()

    # ---------- 回合结算 ----------

    def _end_game(self, winner: int, reason: str) -> None:
        if self.winner is None:
            self.winner = winner
            self.end_reason = reason
            self.log.append(LogEntry(self.turn, "记录", f"对局结束：{reason}"))
            if self.verbose:
                print(f"  [记录] 对局结束：{reason}")

    def start_turn(self) -> None:
        if self.winner is not None:
            return
        self.turn += 1
        p = self.me()
        p.played_this_turn = False
        for fc in p.board:
            fc.shielded = False   # 神庇每回合重置
            fc._eye_saving = False
        p.ap = AP_PER_TURN + sum(
            fc.card.p("ap_bonus", 0)
            for fc in p.board
            if fc.card.containment == "stimulant"
        )
        p.integrity = min(p.integrity_cap, p.integrity + INTEGRITY_REGEN)
        drawn = p.draw(DRAW_PER_TURN)
        if drawn:
            names = "、".join(c.cn_name for c in drawn)
            self.log_msg(
                f"抽了 {len(drawn)} 张（{names}），手牌 {len(p.hand)}，"
                f"牌库余 {len(p.deck)}"
            )
        self._sync()

        upkeep = p.upkeep_total
        if upkeep:
            p.integrity -= upkeep
            self.log_msg(f"支付维持成本 {upkeep}，剩余容量 {p.integrity}")
        if p.integrity <= 0:
            self._end_game(1 - self.current, f"{p.name} 收容容量归零")

    def end_turn(self) -> None:
        """结算协议 tick 与效果，然后换手。"""
        if self.winner is not None:
            return
        idx = self.current
        p = self.me()
        opp = self.opponent(idx)
        self._sync()

        dmg_out = 0      # 对手受到的伤害
        dmg_self = 0     # 自己受到的伤害
        heal = 0
        corrode = 0
        log_extra: list[str] = []

        for fc in list(p.board):
            if fc not in p.board:
                continue  # 可能已在结算中被移除
            c = fc.card
            k = c.containment

            # ---- 协议 tick ----
            if k == "sentry":
                if not fc.is_watched:
                    fc.breach += c.p("breach_step", 1)
                    dmg_out += c.p("breach_base", c.intensity_val) + fc.breach
                    log_extra.append(
                        f"{c.cn_name} 无人看管（失效 Lv.{fc.breach}）"
                    )
                continue  # 被压制时不产生任何效果
            if k == "outbreak":
                if self.turn % max(1, c.p("spread_every", 2)) == 0:
                    fc.adapt += 1
                    log_extra.append(f"{c.cn_name} 扩散至层数 {fc.adapt}")
            elif k == "phase":
                if fc.submerged:
                    self._drain_sentries(opp, 1, "消失在腐蚀污渍里")
                fc.submerged = not fc.submerged
                log_extra.append(
                    f"{c.cn_name} {'钻回墙体' if fc.submerged else '从污水中现身'}"
                )
            elif k == "seals":
                fc.seals -= 1
                if fc.seals <= 0:
                    dmg_out += c.p("final_enemy", 12)
                    dmg_self += c.p("final_self", 6)
                    log_extra.append(f"{c.cn_name} 的最后一道封印剥落了")
                    p.board.remove(fc)
                    opp.discard.append(c)
                    self._release_sentries(fc)
                else:
                    log_extra.append(f"{c.cn_name} 剩余封印 {fc.seals}")
                continue
            elif k == "doom":
                fc.timer -= 1
                if fc.timer <= 0:
                    dmg_out += c.p("doom_damage", 12)
                    dmg_self += c.p("doom_damage", 12)
                    log_extra.append(f"{c.cn_name}：必然降临，已经发生")
                    p.board.remove(fc)
                    p.discard.append(c)
                else:
                    log_extra.append(f"{c.cn_name} 倒计时 {fc.timer}")
                continue
            elif k == "cognition":
                if c.p("self_damage"):
                    dmg_self += c.p("self_damage")
            elif k == "ward":
                if c.p("self_damage"):
                    dmg_self += c.p("self_damage")
            elif k == "stimulant":
                dmg_self += c.p("self_damage", 1)
            elif k == "replicate":
                if len(p.board) < MAX_FIELD:
                    srcs = [
                        o
                        for q in self.players
                        for o in q.board
                        if not o.mirrored and o.card.is_anomaly
                    ]
                    if srcs:
                        src = self.rng.choice(srcs).card
                        cp = FieldCard(card=src, face_down=True, owner=idx, mirrored=True)
                        p.board.append(cp)
                        log_extra.append(
                            f"{c.cn_name} 仿制了 {src.cn_name}（压力 {cp.effective_hazard}）"
                        )
            elif k == "banish":
                if opp.hand:
                    i = self.rng.randrange(len(opp.hand))
                    lost = opp.hand.pop(i)
                    opp.banished.append(lost)
                    heal += 1
                    log_extra.append(f"{c.cn_name}：对手的 {lost.cn_name} 没能走出来")
            elif k == "panic":
                self._drain_sentries(opp, c.p("sentinel_drain", 1), "在恐慌中擅自离岗")
            elif k == "intake":
                # 294：回复照给，但账单一定到
                power = fc.effective_power
                fc.adapt += 1
                heal += power
                dmg_self += c.p("crash_min", 1) + max(0, fc.adapt - c.p("crash_every", 3))
                log_extra.append(
                    f"{c.cn_name}：连续第 {fc.adapt} 天无眠，"
                    f"回复 {power} 点，心悸结算 {c.p('crash_min', 1)}+ 点"
                )
                continue
            elif k == "descent":
                # 087：每下一层都更稳定，也更难回头
                power = fc.effective_power
                fc.adapt += 1
                heal += max(1, power // 2)
                if fc.adapt >= c.p("every", 3):
                    fc.adapt = 0
                    dmg_self += c.p("depth_damage", 2)
                    log_extra.append(f"{c.cn_name}：又下一层，回来的人少了一些")
                continue
            elif k == "eye":
                # 131：它的眼睛替你的看守分担，但需要有人被它看着
                saving = any(
                    fc2.card.containment == "sentry" and not fc2.is_watched
                    for fc2 in p.board
                )
                fc._eye_saving = saving
                if saving and c.p("self_damage"):
                    dmg_self += c.p("self_damage")
            elif k == "possession":
                if opp.sentries:
                    s = opp.sentries.pop(0)
                    opp.discard.append(s.card)
                    posts = self.legal_watch_targets(idx)
                    if posts:
                        fc2 = min(
                            (p.board[i] for i in posts),
                            key=lambda o: (o.breach, -o.effective_hazard),
                        )
                        s.watching_uid = fc2.uid
                        fc2.watchers += 1
                        p.sentries.append(s)
                        log_extra.append(
                            f"{c.cn_name} 说服看守 {s.card.cn_name} 叛变，"
                            f"转而盯防 {fc2.card.cn_name}"
                        )
                    else:
                        log_extra.append(
                            f"{c.cn_name} 说服看守 {s.card.cn_name} 叛变（无处指派，随面具而去）"
                        )
                    self._sync()

            # ---- 通用效果结算 ----
            if fc.phase_hidden:
                continue
            power = fc.effective_power
            if c.effect == "erode":
                dmg_out += power
            elif c.effect == "heal":
                heal += power
            elif c.effect == "stabilize":
                heal += max(1, power // 2)
            elif c.effect == "discard":
                extra = 1 if c.containment == "panic" else 0
                for _ in range(c.p("discard_extra", 1) + extra):
                    if opp.hand:
                        lost = opp.hand.pop(self.rng.randrange(len(opp.hand)))
                        opp.discard.append(lost)
                        log_extra.append(f"{c.cn_name} 迫使对手弃掉 {lost.cn_name}")
            elif c.effect == "reveal":
                hidden = [
                    o
                    for o in opp.board
                    if o.face_down and not o.immune_to_reveal
                ]
                if hidden:
                    pick = self.rng.choice(hidden)
                    pick.face_down = False
                    p.revealed_ids.add(pick.card.id)
                    log_extra.append(f"{c.cn_name} 揭示了对手的 {pick.card.name}")
            elif c.effect == "hack" or k == "hack":
                if opp.hand:
                    peek = self.rng.choice(opp.hand)
                    p.revealed_ids.add(peek.id)
                    log_extra.append(f"{c.cn_name} 截获对手手牌：{peek.cn_name}")
            if k == "phase" and not fc.submerged and c.p("corrode"):
                corrode += c.p("corrode")

        # 426 强制命令：对手整回合空手 → 额外弃牌
        for fc in p.board:
            if fc.card.containment == "compel" and not opp.played_this_turn:
                if opp.hand:
                    lost = opp.hand.pop(self.rng.randrange(len(opp.hand)))
                    opp.discard.append(lost)
                    log_extra.append(
                        f"{fc.card.cn_name} 不满于对手的沉默，又拿走 {lost.cn_name}"
                    )

        self._sync()
        for line in log_extra:
            self.log_msg(line)

        if heal:
            before = p.integrity
            p.integrity = min(p.integrity_cap, p.integrity + heal)
            if p.integrity > before:
                self.log_msg(f"异常效果回复 {p.integrity - before} 点容量")
        if corrode:
            opp.integrity_cap = max(MIN_INTEGRITY_CAP, opp.integrity_cap - corrode)
            opp.integrity = min(opp.integrity, opp.integrity_cap)
            self.log_msg(
                f"腐蚀：对手设施容量上限降至 {opp.integrity_cap}"
            )
        if dmg_out:
            opp.integrity -= dmg_out
            self.log_msg(f"你的异常造成 {dmg_out} 点收容损伤（对手剩 {opp.integrity}）")
        if dmg_self:
            p.integrity -= dmg_self
            self.log_msg(f"收容反噬使你损失 {dmg_self} 点容量（剩 {p.integrity}）")

        # 胜负判定
        if p.integrity <= 0 and opp.integrity <= 0:
            self._end_game(1 - idx, "双方设施同时崩溃，收容失败")
            return
        if p.integrity <= 0:
            self._end_game(1 - idx, f"{p.name} 收容容量归零")
            return
        if opp.integrity <= 0:
            self._end_game(idx, f"{opp.name} 收容容量归零")
            return
        # 压力检查：整个回合内都有机会拆卡自救，这才是真正的决策点
        if p.pressure > p.integrity:
            self._end_game(
                1 - idx,
                f"{p.name} 的收容压力（{p.pressure}）超过容量（{p.integrity}），"
                f"触发 K 级情景",
            )
            return
        if self.turn >= TURN_LIMIT:
            self._end_game(1 - self.current, f"达到回合上限（{TURN_LIMIT}），收容失败")
            return

        self.current = 1 - self.current

    # ---------- 渲染 ----------

    def render(self, viewer: int) -> str:
        """从 viewer 视角渲染对局状态。"""
        lines = []
        lines.append(f"═══ 回合 {self.turn} · {self.players[self.current].name} 行动 ═══")
        opp = self.opponent(viewer)
        me = self.players[viewer]

        def board_str(p: PlayerState, hide: bool) -> str:
            rows = []
            if not p.board and not p.sentries:
                rows.append("  （空）")
            for i, fc in enumerate(p.board):
                if hide and fc.face_down:
                    rows.append(f"  [{i}] ■ 未知异常")
                else:
                    c = fc.card
                    tag = f" | {fc.status}" if fc.status else ""
                    rows.append(
                        f"  [{i}] {c.name} {c.cn_name} | {c.object_class} | "
                        f"压力{fc.effective_hazard} 维持{c.upkeep} 伤害{fc.effective_power}"
                        f"{tag}"
                    )
            if p.sentries and not hide:
                for j, s in enumerate(p.sentries):
                    tgt = p.anomaly(s.watching_uid)
                    who = tgt.card.cn_name if tgt else "待指派"
                    rows.append(
                        f"  [{len(p.board) + j}] D级哨位 → 看管 {who}"
                    )
            return "\n".join(rows) if rows else "  （空）"

        lines.append(
            f"对手 {opp.name}：容量 {opp.integrity}/{opp.integrity_cap} "
            f"压力 {opp.pressure} 手牌 {len(opp.hand)}"
        )
        lines.append(board_str(opp, hide=True))
        lines.append("")
        lines.append(
            f"你 {me.name}：容量 {me.integrity}/{me.integrity_cap} "
            f"压力 {me.pressure} 行动点 {me.ap} 牌库 {len(me.deck)} "
            f"看守 {len(me.sentries)}/{me.sentry_cap()}"
        )
        lines.append(board_str(me, hide=False))
        lines.append("")
        lines.append("手牌：")
        for i, c in enumerate(me.hand):
            lines.append(
                f"  ({i}) {c.name} {c.cn_name} | 费用{c.cost} 维持{c.upkeep} "
                f"| 压力{c.hazard} | {c.object_class} | {effect_name(c)}"
            )
            for ln in effect_text(c).split("\n"):
                lines.append(f"      {ln}")
        return "\n".join(lines)
