"""SCP 卡牌对战 —— 命令行对局

用法：
    python3 play.py                 # 你 vs 均衡型 AI
    python3 play.py --style hard    # 你 vs 激进型 AI
    python3 play.py --auto          # AI 自对弈，看一整局
"""

from __future__ import annotations

import argparse
import sys

from ai import AIPlayer
from engine import Game, GameError, MAX_FIELD

HELP = """
指令：
  play <手牌序号> [目标序号]   部署异常 / 使用反制牌 / 派 D 级人员揭示
  watch <手牌序号> <场上序号>  把 D 级人员指派为己方异常的看护哨位
  reseal <场上序号>            加固 SCP-2317 的封印（支付行动点）
  dec <场上序号>               废除自己的异常 / 调离看守哨位
                               （序号 ≥ 收容位数时 = 调离第 N 名看守）
  show                         重新渲染当前状态
  hand                         只看手牌
  end                          结束回合
  log                          查看战斗日志
  quit                         退出

提示：
- 每种异常都有自己的【收容协议】，卡面说明里的数字就是引擎实际结算值。
- 压力按收容实况折算：看守到位记 0，失效 / 适应 / 扩散会逐回合加压。
- 反制牌对「适应增殖 / 不可描述 / 潜行中」的异常无效，先看卡面再出牌。
- 场面顶不住时用 `dec` 主动拆卡自救，这是本作的核心决策点。
- 每回合抽 2 张牌；D 级人员是看护与揭示的唯一人力，牌库保底 5 张。
"""


def human_turn(game: Game, idx: int) -> None:
    game.start_turn()
    if game.winner is not None:
        return

    while game.winner is None:
        print()
        print(game.render(idx))
        print()
        cmd = input("> ").strip().lower()
        if not cmd:
            continue

        if cmd in ("quit", "q", "exit"):
            print("已退出。")
            sys.exit(0)
        if cmd in ("help", "h", "?"):
            print(HELP)
            continue
        if cmd == "show":
            continue
        if cmd == "hand":
            me = game.players[idx]
            for i, c in enumerate(me.hand):
                print(f"  ({i}) {c.name} {c.cn_name} | 费用{c.cost} | {c.effect}")
            continue
        if cmd == "log":
            for e in game.log[-15:]:
                print(f"  T{e.turn} [{e.actor}] {e.text}")
            continue
        if cmd == "end":
            game.end_turn()
            return

        parts = cmd.split()
        if parts[0] in ("watch", "w"):
            if len(parts) < 3:
                print("用法：watch <手牌序号> <场上序号>")
                continue
            try:
                game.assign_sentinel(idx, int(parts[1]), int(parts[2]))
            except (ValueError, GameError) as e:
                print(f"  ✗ {e}")
            continue
        if parts[0] in ("reseal", "rs"):
            if len(parts) < 2:
                print("用法：reseal <场上序号>")
                continue
            try:
                game.reseal(idx, int(parts[1]))
            except (ValueError, GameError) as e:
                print(f"  ✗ {e}")
            continue
        if parts[0] in ("dec", "decommission", "remove"):
            if len(parts) < 2:
                print("用法：dec <场上序号>")
                continue
            try:
                bi = int(parts[1])
                game.decommission(idx, bi)
            except (ValueError, GameError) as e:
                print(f"  ✗ {e}")
                continue
            continue
        if parts[0] in ("play", "p"):
            if len(parts) < 2:
                print("用法：play <手牌序号> [目标序号]")
                continue
            try:
                hi = int(parts[1])
                tgt = int(parts[2]) if len(parts) > 2 else None
                game.play_card(idx, hi, target=tgt)
            except (ValueError, GameError) as e:
                print(f"  ✗ {e}")
                continue
            continue

        print(f"  未知指令：{cmd}（输入 help 查看帮助）")


def main() -> None:
    ap = argparse.ArgumentParser(description="SCP 卡牌对战")
    ap.add_argument("--style", default="balanced",
                    choices=["conservative", "balanced", "aggressive"],
                    help="AI 难度风格")
    ap.add_argument("--auto", action="store_true", help="AI 自对弈演示")
    ap.add_argument("--seed", type=int, default=None, help="随机种子")
    args = ap.parse_args()

    game = Game(seed=args.seed, verbose=False)
    ai = AIPlayer(style=args.style, seed=args.seed)

    print("═" * 60)
    print("  SCP 卡牌对战 · 原型 v0.1")
    print("═" * 60)
    print("  你扮演「基金会」，AI 扮演「异常」")
    print("  规则：收容压力 > 收容容量 → 触发 K 级情景 → 你输")
    print("       对手容量归零 → 你赢")
    print("  输入 help 查看指令")
    print("═" * 60)

    # 玩家 0 = 人类，玩家 1 = AI
    while game.winner is None and game.turn < 200:
        if game.current == 0:
            human_turn(game, 0)
        else:
            ai.take_turn(game, 1)

    print()
    print("═" * 60)
    if game.winner is None:
        print("  对局超时，判定平局。")
    elif game.winner == 0:
        print(f"  ✓ 你赢了！{game.end_reason}")
    else:
        print(f"  ✗ 你输了。{game.end_reason}")
    print("═" * 60)
    print(f"  总回合数：{game.turn}")
    print()
    print("  最后 10 条日志：")
    for e in game.log[-10:]:
        print(f"    T{e.turn} [{e.actor}] {e.text}")


if __name__ == "__main__":
    main()
