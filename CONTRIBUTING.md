# 参与贡献

这是一个**纯业余爱好项目**，不以盈利为目的。欢迎提 issue 和 PR。

## 环境要求

- Python 3.10+（实测 3.15），**零第三方依赖**，只用标准库。
- 不需要 `pip install`，不需要虚拟环境（当然你想要也行）。

```bash
git clone https://github.com/MycatQieZi/scp-cardgame.git
cd scp-cardgame

python3 play.py --seed 42      # 命令行对战
python3 server.py              # Web 对战 http://127.0.0.1:8765
python3 -m unittest discover -s tests -v   # 测试
python3 simulate.py --games 300            # 平衡模拟
```

## 三条设计支柱（改动前请先对齐）

1. **强即危险**。部署的异常越强，压力越高；压力 > 容量直接触发 K 级情景判负。
   任何让「铺场无代价」的改动都会毁掉这个游戏。
2. **每只异常必须是独立机制，而不是同一机制换数值。** 如果一张新卡的行为
   能被现有协议完整表达，那就复用协议；如果不能，就新增协议——
   但不要往卡面上堆「造成 X 点伤害」这种通用数值了事。
3. **卡面文本必须由数据生成。** 玩家读到什么，引擎就结算什么。
   禁止在 `mechanic` / `flavor` 里写死数值，也禁止手写 `effect_text`。

## 加一张新卡

编辑 `data/cards.json`，引擎里不需要写任何卡名分支：

```json
{
  "id": "scp-1471",
  "name": "SCP-1471",
  "cn_name": "魔眼女妖",
  "object_class": "Euclid",
  "card_type": "anomaly",
  "cost": 3, "upkeep": 2, "hazard": 2,
  "scope": "vkau", "intensity": "warning",
  "effect": {"type": "erode"},
  "tags": ["cognitive", "humanoid"],
  "containment": {"type": "sentry", "need": 1, "breach_base": 3, "breach_step": 1, "wrath": 0},
  "mechanic": "看一眼照片，她就记住了你。此后每天她都会离你的视野更近一步。",
  "flavor": "第 41 天，它出现在我家门铃摄像头的回放里。"
}
```

约束：
- `cost` **不得超过 5**（每回合行动点上限），否则这张卡永远打不出。测试会拦住你。
- `containment.type` 必须是 `engine.CONTAINMENT_NAMES` 里已登记的键。
- 异常 / Thaumiel 卡必须有 `containment` 和非空 `mechanic`（测试会检查）。

## 加一种新协议

三步，缺一不可：

1. `engine.CONTAINMENT_NAMES` 增加中文名。
2. `engine.end_turn()` 的协议 tick 分支里加结算逻辑
   （改 `dmg_out` / `dmg_self` / `heal` / `corrode` / `log_extra` 这些累加器，
   不要直接改玩家血量，否则回合结束的胜负判定会乱序）。
3. `engine._protocol_lines()` 加卡面说明，**数值一律从 `card.p(...)` 读**。

然后在 `tests/test_engine.py` 里补一条断言它真的生效的用例。

## 提交规范

- 提交信息用中文或英文均可，说清「为什么」而不是「改了哪几行」。
- 涉及数值调整的 PR，请附上 `python3 simulate.py --games 600` 的输出。
  平衡底线：先手胜率 40–55%、平均回合数 < 15、三种 AI 风格无单边碾压。
- 保持零依赖。引入第三方库的 PR 默认拒绝（标准库足够）。

## 版权红线

- **绝对不要**提交 SCP-173 的原图（Izumi Kato 的 *Untitled 2004*），
  它不在 SCP 基金会的 CC 授权范围内。
- 卡牌文本改编自 SCP 基金会条目，须遵守 CC BY-SA 3.0；代码部分为 MIT。
  详见 [LICENSE](LICENSE)。
