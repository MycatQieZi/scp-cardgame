"""SCP 卡牌对战 —— 平衡性批量模拟

跑 N 局 AI 对 AI，统计：
- 先手胜率
- 各策略之间的胜率矩阵
- 平均对局长度
- 各种结束原因占比（谁被自己顶爆 / 谁被打死）

用法：python3 simulate.py [--games 2000]
"""

from __future__ import annotations

import argparse
import random
from collections import Counter, defaultdict

from ai import AIPlayer
from engine import Game

STYLES = ["conservative", "balanced", "aggressive"]


def run_one(seed: int, s0: str, s1: str) -> dict:
    game = Game(seed=seed)
    ais = [AIPlayer(style=s0, seed=seed + 1), AIPlayer(style=s1, seed=seed + 2)]

    guard = 0
    while game.winner is None and guard < 300:
        guard += 1
        ais[game.current].take_turn(game, game.current)

    reason = game.end_reason
    if "K 级情景" in reason:
        kind = "压力顶爆"
    elif "容量归零" in reason:
        kind = "被打死"
    elif game.winner is None:
        kind = "超时"
    else:
        kind = "其他"

    return {
        "winner": game.winner,
        "turns": game.turn,
        "kind": kind,
        "reason": reason,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    total = args.games
    print(f"模拟 {total} 局（每种策略对组合各 {total // (len(STYLES) ** 2)} 局）\n")

    matrix = defaultdict(lambda: [0, 0])  # (s0,s1) -> [p0 wins, p1 wins]
    first_win = 0
    turn_sum = 0
    kind_counter = Counter()
    n = 0

    per_cell = max(1, total // (len(STYLES) ** 2))
    seed = args.seed

    for s0 in STYLES:
        for s1 in STYLES:
            for _ in range(per_cell):
                r = run_one(seed, s0, s1)
                seed += 1
                n += 1
                turn_sum += r["turns"]
                kind_counter[r["kind"]] += 1
                if r["winner"] == 0:
                    first_win += 1
                    matrix[(s0, s1)][0] += 1
                elif r["winner"] == 1:
                    matrix[(s0, s1)][1] += 1

    print("── 先手（玩家0）整体胜率 ──")
    print(f"  {first_win}/{n} = {first_win / n * 100:.1f}%")
    print(f"  平均回合数：{turn_sum / n:.1f}\n")

    print("── 策略胜率矩阵（行=玩家0，列=玩家1）──")
    header = "            " + "".join(f"{s:>14}" for s in STYLES)
    print(header)
    for s0 in STYLES:
        row = f"{s0:>12}"
        for s1 in STYLES:
            w, l = matrix[(s0, s1)]
            t = w + l
            pct = w / t * 100 if t else 0
            row += f"{pct:>10.1f}% ({w:>3})"
        print(row)

    print("\n── 结束原因分布 ──")
    for k, v in kind_counter.most_common():
        print(f"  {k:>8}: {v:>5} 局  {v / n * 100:>5.1f}%")


if __name__ == "__main__":
    main()
