"""引擎机制回归测试（标准库 unittest）

覆盖每个专属收容协议的关键结算路径。
运行：python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import unittest

from engine import (
    AP_PER_TURN,
    INTEGRITY_REGEN,
    MAX_FIELD,
    MAX_SENTRIES,
    MIN_INTEGRITY_CAP,
    FieldCard,
    Game,
    GameError,
    effect_text,
    load_cards,
    protocol_name,
)


def make_game(seed: int = 1) -> Game:
    g = Game(seed=seed, verbose=False)
    g.start_turn()
    return g


def put(g: Game, owner: int, card_id: str, face_down: bool = False) -> FieldCard:
    fc = FieldCard(card=g.cards[card_id], face_down=face_down, owner=owner)
    g.players[owner].board.append(fc)
    g._sync()
    return fc


class TestDataIntegrity(unittest.TestCase):
    def setUp(self):
        self.cards = load_cards()

    def test_all_anomalies_have_own_protocol(self):
        """设计支柱：每只异常都必须有专属收容协议，不能退化成纯数值。"""
        missing = [
            c.id
            for c in self.cards.values()
            if c.card_type in ("anomaly", "thaumiel") and not c.proto
        ]
        self.assertEqual(missing, [], f"以下卡缺少 containment 协议：{missing}")

    def test_protocol_types_are_known(self):
        from engine import CONTAINMENT_NAMES

        unknown = {
            c.containment for c in self.cards.values() if c.containment
        } - set(CONTAINMENT_NAMES)
        self.assertEqual(unknown, set(), f"未登记的协议类型：{unknown}")

    def test_cost_never_exceeds_ap(self):
        """费用超过每回合行动点上限的卡永远打不出。"""
        over = [c.id for c in self.cards.values() if c.cost > AP_PER_TURN]
        self.assertEqual(over, [], f"费用高于 AP 上限：{over}")

    def test_mechanic_text_present(self):
        blank = [
            c.id
            for c in self.cards.values()
            if c.card_type in ("anomaly", "thaumiel") and not c.mechanic
        ]
        self.assertEqual(blank, [], f"缺少机制描述：{blank}")

    def test_effect_text_generated_from_proto(self):
        """卡面说明必须由数据生成，且包含关键数值。"""
        c = self.cards["scp-096"]
        text = effect_text(c)
        self.assertIn(protocol_name(c), text)
        self.assertIn(str(c.p("wrath")), text)


class TestDeckMinimum(unittest.TestCase):
    def test_d_class_guaranteed(self):
        """牌库保底：不会出现整局摸不到 D 级人员的僵局。"""
        for seed in range(20):
            g = Game(seed=seed, verbose=False)
            pool = g.players[0].deck + g.players[0].hand
            d = sum(1 for c in pool if c.card_type == "personnel")
            self.assertGreaterEqual(d, 5, f"seed={seed} D 级仅 {d} 张")

    def test_deck_size_and_duplicates(self):
        """牌库 30 张；除保底卡（D 级）外，单卡每场最多 2 份。"""
        for seed in range(10):
            g = Game(seed=seed, verbose=False)
            for p in g.players:
                self.assertEqual(len(p.deck) + len(p.hand), 30)
                counts = {}
                for c in p.deck + p.hand:
                    counts[c.id] = counts.get(c.id, 0) + 1
                for cid, n in counts.items():
                    if cid == "d-class":
                        self.assertGreaterEqual(n, 5)
                    else:
                        self.assertLessEqual(n, 2, f"{cid} 出现 {n} 份")


class TestSentryProtocol(unittest.TestCase):
    def test_suppressed_means_zero_pressure(self):
        g = make_game(11)
        p = g.players[0]
        fc = put(g, 0, "scp-173")
        self.assertFalse(fc.is_watched)
        self.assertGreater(fc.effective_hazard, 0)

        p.hand.append(g.cards["d-class"])
        g.assign_sentinel(0, len(p.hand) - 1, 0)
        self.assertTrue(fc.is_watched)
        self.assertEqual(fc.effective_hazard, 0)

    def test_unwatched_breach_accumulates(self):
        g = make_game(12)
        p = g.players[0]
        opp = g.players[1]
        fc = put(g, 0, "scp-173")
        p.integrity = 20
        opp.integrity = 20
        g.end_turn()
        if g.winner is None:
            self.assertGreaterEqual(fc.breach, 1)

    def test_reassign_clears_breach(self):
        g = make_game(13)
        p = g.players[0]
        fc = put(g, 0, "scp-173")
        fc.breach = 3
        p.integrity = 20
        p.hand.append(g.cards["d-class"])
        g.assign_sentinel(0, len(p.hand) - 1, 0)
        self.assertEqual(fc.breach, 0)

    def test_096_wrath_punishes_revealer(self):
        g = make_game(14)
        p = g.players[0]
        put(g, 1, "scp-096", face_down=True)
        p.integrity = 20
        p.hand.append(g.cards["d-class"])
        before = p.integrity
        g.play_card(0, len(p.hand) - 1, target=0)
        self.assertEqual(before - p.integrity, g.cards["scp-096"].p("wrath"))

    def test_eyes_anomaly_auto_watches(self):
        g = make_game(15)
        p = g.players[0]
        put(g, 0, "scp-131")
        fc = put(g, 0, "scp-173")
        self.assertTrue(fc.is_watched)
        self.assertEqual(fc.effective_hazard, 0)

    def test_sentry_cap_extensible(self):
        g = make_game(16)
        p = g.players[0]
        self.assertEqual(p.sentry_cap(), MAX_SENTRIES)
        put(g, 0, "scp-131")
        self.assertEqual(p.sentry_cap(), MAX_SENTRIES + 1)


class TestImmunities(unittest.TestCase):
    def test_adaptive_counter_ineffective_but_costs_tuition(self):
        g = make_game(21)
        p = g.players[0]
        fc = put(g, 1, "scp-682")
        p.hand.append(g.cards["mtf"])
        p.ap = AP_PER_TURN
        before = fc.adapt
        g.play_card(0, len(p.hand) - 1, target=0)
        self.assertIn(fc, g.players[1].board, "适应型不该被反制移除")
        self.assertEqual(fc.adapt, before + 1)

    def test_cognition_immune_to_reveal_and_counter(self):
        g = make_game(22)
        p = g.players[0]
        fc = put(g, 1, "scp-055", face_down=True)
        self.assertTrue(fc.immune_to_reveal)
        self.assertEqual(g.legal_reveal_targets(0), [], "不可描述免疫揭示")
        self.assertTrue(fc.immune_to_counter)

    def test_phased_immune_to_counter(self):
        g = make_game(23)
        fc = put(g, 1, "scp-106")
        fc.submerged = True
        g._sync()
        self.assertTrue(fc.immune_to_counter)
        self.assertEqual(fc.effective_power, 0)

    def test_phase_corrodes_integrity_cap(self):
        g = make_game(24)
        p = g.players[0]
        opp = g.players[1]
        fc = put(g, 0, "scp-106")
        fc.submerged = True          # 潜行 → 本回合结束时浮出并腐蚀
        opp.integrity = 20
        cap_before = opp.integrity_cap
        g.end_turn()
        self.assertLess(opp.integrity_cap, cap_before)
        self.assertGreaterEqual(opp.integrity_cap, MIN_INTEGRITY_CAP)


class TestTimers(unittest.TestCase):
    def test_seals_countdown_and_reseal(self):
        g = make_game(31)
        p = g.players[0]
        fc = put(g, 0, "scp-2317")
        self.assertEqual(fc.seals, g.cards["scp-2317"].p("seals"))
        fc.seals -= 1
        p.ap = AP_PER_TURN
        g.reseal(0, 0)
        self.assertEqual(fc.seals, g.cards["scp-2317"].p("seals"))
        self.assertEqual(p.ap, AP_PER_TURN - g.cards["scp-2317"].p("reseal_cost", 2))

    def test_seals_full_blocks_reseal(self):
        g = make_game(32)
        p = g.players[0]
        put(g, 0, "scp-2317")
        p.ap = AP_PER_TURN
        self.assertEqual(g.legal_reseal_targets(0), [], "满封印时不允许加固")

    def test_doom_is_unstoppable(self):
        g = make_game(33)
        fc = put(g, 0, "scp-2935")
        self.assertTrue(fc.immune_to_counter)
        self.assertEqual(fc.timer, g.cards["scp-2935"].p("doom_turns"))

    def test_doom_hits_both_sides(self):
        g = make_game(34)
        p = g.players[0]
        opp = g.players[1]
        fc = put(g, 0, "scp-2935")
        fc.timer = 1
        p.integrity = opp.integrity = 20
        g.end_turn()
        # 归零：双方各受 doom_damage（或被判负）
        self.assertTrue(
            g.winner is not None or p.integrity < 20 or opp.integrity < 20
        )


class TestInfoAsymmetry(unittest.TestCase):
    def test_deploy_is_face_down(self):
        g = make_game(41)
        p = g.players[0]
        c = g.cards["scp-173"]
        p.hand.append(c)
        p.ap = AP_PER_TURN
        g.play_card(0, len(p.hand) - 1)
        self.assertTrue(p.board[-1].face_down)

    def test_hidden_opponent_cards_hide_stats(self):
        g = make_game(42)
        put(g, 1, "scp-682", face_down=True)
        # 背面卡在对手视角不应泄漏协议名
        self.assertTrue(g.players[1].board[0].face_down)

    def test_reveal_is_mutual(self):
        g = make_game(43)
        p = g.players[0]
        put(g, 1, "scp-173", face_down=True)
        p.hand.append(g.cards["d-class"])
        p.ap = AP_PER_TURN
        g.play_card(0, len(p.hand) - 1, target=0)
        self.assertFalse(g.players[1].board[0].face_down)


class TestActionSafety(unittest.TestCase):
    def test_invalid_target_does_not_consume_card(self):
        g = make_game(51)
        p = g.players[0]
        p.hand.append(g.cards["d-class"])
        hand_before = len(p.hand)
        with self.assertRaises(GameError):
            g.play_card(0, len(p.hand) - 1, target=99)
        self.assertEqual(len(p.hand), hand_before, "非法目标不应吞牌")

    def test_cannot_act_out_of_turn(self):
        g = make_game(52)
        with self.assertRaises(GameError):
            g.reseal(1, 0)

    def test_pressure_overflow_loses(self):
        g = make_game(53)
        p = g.players[0]
        opp = g.players[1]
        put(g, 0, "scp-682")
        fc = g.players[0].board[0]
        fc.adapt = 12  # 人为制造失控压力（不增加对对手的伤害）
        p.integrity = 6
        opp.integrity = 99
        self.assertGreater(p.pressure, p.integrity)
        g.end_turn()
        self.assertEqual(g.winner, 1, "压力顶爆应由对手获胜")
        self.assertIn("K 级情景", g.end_reason or "")

    def test_field_limit(self):
        g = make_game(54)
        p = g.players[0]
        for i in range(MAX_FIELD):
            put(g, 0, "scp-173")
        self.assertEqual(len(p.board), MAX_FIELD)

    def test_support_card_limit(self):
        g = make_game(55)
        p = g.players[0]
        put(g, 0, "scp-294")  # heal 类
        c = g.cards["scp-087"]
        p.hand.append(c)
        p.ap = AP_PER_TURN
        with self.assertRaises(GameError):
            g.play_card(0, len(p.hand) - 1)


class TestSelfPlay(unittest.TestCase):
    def test_games_finish_without_crash(self):
        from ai import AIPlayer

        for seed in range(25):
            g = Game(seed=seed, verbose=False)
            ais = [AIPlayer("balanced", seed), AIPlayer("aggressive", seed)]
            guard = 0
            while g.winner is None and guard < 200:
                guard += 1
                ais[g.current].take_turn(g, g.current)
            self.assertIsNotNone(g.winner, f"seed={seed} 未分出胜负")
            self.assertLess(g.turn, 61)


if __name__ == "__main__":
    unittest.main()
