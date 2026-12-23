"""SCP 卡牌对战 —— AI 对手

策略分三层，从保守到激进，用于测试平衡性：
- 保守型：优先控压力，重视看护与封印维护
- 均衡型：攻守兼顾
- 激进型：只要能铺就铺，容易把自己顶爆

AI 必须理解「专属收容协议」，否则会被自己的异常吃掉：
- 反制牌打不中适应型 / 不可描述 / 潜行中的异常，别浪费；
- 目视看守型异常一旦失守，伤害与压力逐回合滚雪球，优先补哨位；
- 封印型（2317）在倒计时归零前加固，或干脆别部署；
- 必然降临型（2935）是自杀式时钟，激进型才碰。
"""

from __future__ import annotations

import random
from typing import Optional

from engine import (
    MAX_FIELD,
    MAX_SENTRIES,
    Card,
    FieldCard,
    Game,
    GameError,
)


class AIPlayer:
    def __init__(self, style: str = "balanced", seed: Optional[int] = None):
        self.style = style
        self.rng = random.Random(seed)

    # ---------- 对外入口 ----------

    def take_turn(self, game: Game, idx: int) -> None:
        game.start_turn()
        if game.winner is not None:
            return

        self._emergency_care(game, idx)

        safety = 0
        while game.winner is None and safety < 25:
            safety += 1
            if not self._act_once(game, idx):
                break

        if game.winner is None:
            game.end_turn()

    # ---------- 危机处理 ----------

    def _emergency_care(self, game: Game, idx: int) -> None:
        """先处理会滚雪球的东西：补看护、加固封印、拆掉失控的卡。"""
        p = game.players[idx]

        # 1) 看护缺口：哨位型异常失守时立刻补 D 级
        for _ in range(MAX_SENTRIES + 1):
            if game.winner is not None:
                return
            posts = game.legal_watch_targets(idx)
            if not posts:
                break
            hand_i = self._find_personnel(game, idx)
            if hand_i is None:
                break
            worst = min(posts, key=lambda i: self._breach_risk(p.board[i]))
            try:
                game.assign_sentinel(idx, hand_i, worst)
            except GameError:
                break

        # 2) 封印快没了就加固（激进型不在乎，等着同归于尽）
        if self.style != "aggressive":
            for bi in game.legal_reseal_targets(idx):
                fc = p.board[bi]
                if fc.seals <= game.players[idx].ap // max(1, fc.card.p("reseal_cost", 2)):
                    try:
                        game.reseal(idx, bi)
                    except GameError:
                        pass

        # 3) 压力真的会顶爆才拆卡
        self._relieve_pressure(game, idx)

    def _breach_risk(self, fc: FieldCard) -> int:
        """失守代价：失效等级越高、基础伤害越大越紧急（越小越紧急）。"""
        return -(fc.breach * 10 + fc.card.p("breach_base", fc.card.intensity_val))

    def _find_personnel(self, game: Game, idx: int) -> Optional[int]:
        p = game.players[idx]
        for i, c in enumerate(p.hand):
            if c.is_personnel and c.cost <= p.ap:
                return i
        return None

    def _relieve_pressure(self, game: Game, idx: int) -> None:
        p = game.players[idx]
        headroom = {"aggressive": 0, "balanced": 1, "conservative": 2}[self.style]
        guard = 0
        while p.board and p.pressure > p.integrity - headroom and guard < 6:
            guard += 1
            worst = min(range(len(p.board)), key=lambda i: self._keep_value(p.board[i]))
            try:
                game.decommission(idx, worst)
            except GameError:
                break

    def _keep_value(self, fc: FieldCard) -> float:
        """保留价值：收益 ÷ 实况压力。越低越该拆。"""
        c = fc.card
        power = fc.effective_power * (1 + 0.3 * (c.scope_val - 1))
        if c.effect in ("heal", "stabilize"):
            power *= 1.2
        if c.containment == "sentry" and not fc.is_watched:
            power *= 0.2          # 失守的看守型：先拆掉止损
        if c.containment in ("seals", "doom") and fc.seals <= 2 or (
            c.containment == "doom" and fc.timer <= 2
        ):
            power *= 0.3          # 快到期的炸弹，能拆就拆
        pressure_cost = max(1, fc.effective_hazard * 2 + c.upkeep)
        return power / pressure_cost

    # ---------- 单步决策 ----------

    def _act_once(self, game: Game, idx: int) -> bool:
        p = game.players[idx]
        opp = game.opponent(idx)

        # 1) 反制牌：只打在「真的打得中」的目标上
        counter_idx = self._pick_counter(game, idx)
        if counter_idx is not None:
            hand_i, tgt = counter_idx
            try:
                game.play_card(idx, hand_i, target=tgt)
                return True
            except GameError:
                pass

        # 2) 部署异常
        deploy_idx = self._pick_deploy(game, idx)
        if deploy_idx is not None:
            try:
                game.play_card(idx, deploy_idx)
                return True
            except GameError:
                pass

        # 3) 还有 D 级且对手有背面卡 → 揭示（保守型只在容量充裕时）
        hand_i = self._find_personnel(game, idx)
        reveal = game.legal_reveal_targets(idx)
        if hand_i is not None and reveal and self._want_reveal(game, idx):
            tgt = self._pick_reveal_target(game, idx)
            try:
                game.play_card(idx, hand_i, target=tgt)
                return True
            except GameError:
                pass

        return False

    # ---------- 策略细节 ----------

    def _want_reveal(self, game: Game, idx: int) -> bool:
        p = game.players[idx]
        if self.style == "aggressive":
            return True
        if self.style == "conservative":
            return p.integrity >= 14
        return p.integrity >= 10

    def _pick_reveal_target(self, game: Game, idx: int) -> int:
        targets = game.legal_reveal_targets(idx)
        opp = game.opponent(idx)
        scored = []
        for i in targets:
            fc = opp.board[i]
            c = fc.card
            s = c.hazard
            if c.containment == "sentry" and c.p("wrath"):
                s -= 6      # 096：看了会被反杀，尽量别当第一个倒霉蛋
            if c.hazard >= 3:
                s -= 3      # 揭示反噬
            scored.append((s, i))
        scored.sort(reverse=self.style != "conservative")
        return scored[0][1]

    def _pick_counter(self, game: Game, idx: int) -> Optional[tuple[int, int]]:
        p = game.players[idx]
        opp = game.opponent(idx)
        if not opp.board:
            return None
        for hi, c in enumerate(p.hand):
            if not c.is_counter:
                continue
            if game.counter_cost(idx, c) > p.ap:
                continue
            targets = game.legal_counter_targets(idx, c)
            # 排除「只能交学费」的适应型目标：除非它已经失控
            usable = [
                i
                for i in targets
                if not opp.board[i].immune_to_counter
                or (
                    opp.board[i].card.containment == "adaptive"
                    and opp.board[i].effective_hazard >= 6
                    and self.style == "aggressive"
                )
            ]
            if not usable:
                continue
            usable.sort(
                key=lambda i: (
                    -opp.board[i].effective_power,
                    -opp.board[i].effective_hazard,
                )
            )
            return hi, usable[0]
        return None

    def _pick_deploy(self, game: Game, idx: int) -> Optional[int]:
        p = game.players[idx]
        budget = self._pressure_budget(game, idx)
        has_support = any(fc.card.effect in ("heal", "stabilize") for fc in p.board)
        can_field = len(p.board) < MAX_FIELD

        # 我手里有没有 D 级 / eyes，能不能撑住看守型异常
        personnel_in_hand = sum(1 for c in p.hand if c.is_personnel)
        eyes_on_board = sum(1 for fc in p.board if "eyes" in fc.card.tags)

        best: Optional[tuple[float, int]] = None
        for i, c in enumerate(p.hand):
            if not (c.is_anomaly or c.is_thaumiel):
                continue
            if c.cost > p.ap:
                continue
            instant = bool(c.proto.get("instant"))
            if not instant and not can_field:
                continue
            if has_support and c.effect in ("heal", "stabilize"):
                continue
            if c.hazard > budget and not instant:
                continue
            score = self._score_card(c, personnel_in_hand + eyes_on_board, game, idx)
            if best is None or score > best[0]:
                best = (score, i)
        return best[1] if best else None

    def _pressure_budget(self, game: Game, idx: int) -> int:
        p = game.players[idx]
        headroom = {"conservative": 2, "balanced": 1, "aggressive": 0}[self.style]
        return max(0, p.integrity - p.pressure - headroom)

    def _score_card(self, c: Card, care_capacity: int, game: Game, idx: int) -> float:
        """部署评分。协议让每张卡的「性价比」完全不同。"""
        power = c.intensity_val * (1 + 0.3 * (c.scope_val - 1))
        cost = c.cost * 0.4 + c.upkeep * 0.8 + c.hazard * 0.9

        k = c.containment
        if k == "sentry":
            # 有看护能力才值得部署，否则是定时炸弹
            if care_capacity > 0:
                power *= 1.15
                cost -= 1
            else:
                power *= 0.3
                cost += 4
        elif k == "adaptive":
            power *= 1.1              # 打不死，长期资产
            cost += 1.5               # 但压力会涨
        elif k == "phase":
            power *= 0.9
            cost -= 1.0               # 打不到 + 腐蚀上限，很值
        elif k == "seals":
            # 只在手上有足够 AP 持续加固，或激进型打算同归于尽时部署
            p = game.players[idx]
            if self.style == "aggressive":
                power *= 1.4
            elif p.ap >= c.p("reseal_cost", 2) and care_capacity >= 0:
                power *= 1.1
            else:
                power *= 0.4
            cost += 2
        elif k == "doom":
            # 双向毁灭：只有确信能压死对方才值得
            opp = game.opponent(idx)
            me = game.players[idx]
            if self.style == "aggressive" and opp.integrity <= c.p("doom_damage", 12):
                power *= 2.0
            elif me.integrity <= c.p("doom_damage", 12):
                power *= 0.5
                cost += 3
            else:
                power *= 0.6
                cost += 2
        elif k == "cognition":
            power *= 1.2              # 免疫揭示与反制
            cost += c.p("self_damage", 0) * 1.2
        elif k == "refine":
            p = game.players[idx]
            power *= 0.7 if len(p.hand) < 2 else 1.2
        elif k == "reset":
            p = game.players[idx]
            power *= 1.8 if p.integrity <= p.integrity_cap - 6 else 0.4
        elif k == "contagion":
            sick = sum(
                1
                for q in game.players
                for o in q.board
                if c.p("contagion_tag", "infectious") in o.card.tags
            )
            power *= 1 + 0.5 * sick
        elif k == "outbreak":
            power *= 1.1
            cost += 1.0               # 压力会滚
        elif k == "replicate":
            power *= 1.3
        elif k == "banish":
            power *= 1.2
            cost -= 1.0
        elif k == "ward":
            power *= 1.4 if c.effect in ("heal", "stabilize") else 0.8
            cost += c.p("self_damage", 0)
        elif k == "hack":
            power *= 1.2
        elif k == "panic":
            power *= 1.2 if game.opponent(idx).sentries or game.opponent(idx).board else 0.9
        elif k == "possession":
            power *= 1.3 if game.opponent(idx).sentries else 0.6
        elif k == "compel":
            power *= 1.1
        elif k == "stimulant":
            power *= 1.2
            cost += c.p("self_damage", 1)
        elif k == "instant":
            p = game.players[idx]
            power *= 2.0 if p.integrity <= p.integrity_cap - 5 else 0.8
            cost -= 1.0

        elif k == "intake":
            cost += c.p("crash_min", 1) * 1.5      # 咖啡因的账单一定到
        elif k == "descent":
            cost += c.p("depth_damage", 2) * 0.6   # 深渊收路费
        elif k == "eye":
            power *= 1.4 if any(
                o.card.containment == "sentry" and not o.is_watched
                for o in game.players[idx].board
            ) else 0.8

        if self.style == "aggressive":
            cost *= 0.5
        elif self.style == "conservative":
            cost *= 1.5
        return power - cost
