# SCP 卡牌对战 · SCP Card Containment

![测试与平衡回归](https://github.com/MycatQieZi/scp-cardgame/actions/workflows/test.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![依赖](https://img.shields.io/badge/%E7%AC%AC%E4%B8%89%E6%96%B9%E4%BE%9D%E8%B5%96-0-green)
![License](https://img.shields.io/badge/license-MIT%20%2B%20CC%20BY--SA%203.0-blue)

一个基于 SCP 基金会三轴分类体系（项目等级 / 扰动等级 / 风险等级）改编的卡牌对战游戏。
纯 Python 标准库实现，**零第三方依赖**，clone 下来就能跑。

核心机制：**强即危险** —— 你部署的异常越强，收容压力越高，一旦压力超过收容容量就会触发 K 级情景直接判负。

> ⚠️ 这是一个非商业同人爱好项目。它不是「扣血石头剪刀布」——
> 34 张卡里的每一只异常，都有自己的收容协议和独立机制。

## 快速开始

需要 Python 3.10+（无第三方依赖，纯标准库）。

```bash
cd scp-cardgame

# 人机对战（你扮演基金会，AI 扮演异常）
python3 play.py

# 选不同风格的 AI
python3 play.py --style conservative   # 保守型，几乎不铺场
python3 play.py --style balanced       # 均衡型（默认）
python3 play.py --style aggressive     # 激进型，容易自己顶爆

# 指定随机种子（可复现同一局）
python3 play.py --seed 42
```

### 对局指令

| 指令 | 作用 |
|---|---|
| `play <手牌序号> [目标序号]` | 部署异常 / 使用反制牌 / 派出 D 级人员 |
| `watch <手牌序号> <场上序号>` | 把 D 级人员指派为己方异常的看守哨位 |
| `reseal <场上序号>` | 加固 SCP-2317 的封印（支付行动点） |
| `dec <场上序号>` | 废除自己的异常 / 调离看守哨位（序号 ≥ 收容位数时） |
| `show` | 重新渲染当前状态 |
| `hand` | 只看手牌 |
| `end` | 结束回合 |
| `log` | 查看最近日志 |
| `help` | 查看帮助 |
| `quit` | 退出 |

### 平衡性模拟

```bash
python3 simulate.py              # 2000 局 AI 自对弈，输出胜率矩阵
python3 simulate.py --games 900  # 指定局数
```

## 玩法特色：专属收容协议

这不是「换皮石头剪刀布」。34 张卡里每只异常都按原作设定拥有**独立机制**
（`data/cards.json` 的 `containment` 字段，卡面文本由引擎数值程序化生成）：

- **SCP-173 / 096（目视看守）**：必须指派 D 级哨位盯着，盯住时零伤害零压力；
  看护一离开就逐回合失效升级。096 被看见真容会当场报复揭示者。
- **SCP-682（适应增殖）**：反制无效反而让它 +1 适应，越打越强、打不死。
- **SCP-106（相位游荡）**：潜行/显形交替，潜行拖走看守，显形永久腐蚀容量上限。
- **SCP-2317（封印倒数）**：每回合剥一道封印，可花 AP 加固，归零双向毁灭。
- **SCP-2935（必然降临）**：不可拦截的倒计时，归零时双方一起挨 12 点。
- **SCP-055 / 2521（不可描述）**：免疫揭示与反制，靠自伤维持。
- 还有瘟疫医师、疫情扩散、仿制、神庇、无限空间、网络渗透、恐慌、附身、
  强制命令、物质转化、末日预案、兴奋剂、一次性……详见 [RULES.md](RULES.md)。

D 级人员因此有了两种用途：**揭示**对手的背面异常，或**指派为己方看守哨位**
（最多 3 名，不占收容位）。牌库保底 5 张 D 级，不会再出现「全员摸不到人」的僵局。

## 文件结构

```
scp-cardgame/
├── data/cards.json       # 卡池数据（34 张：SCP 条目 + 基金会装备，含专属收容协议）
├── engine.py             # 规则引擎：协议结算、看守哨位、封印/倒计时、胜负判定
├── ai.py                 # AI 对手：保守 / 均衡 / 激进，会补看护、加固封印、避开免疫
├── play.py               # 命令行对局（人类 vs AI）
├── server.py             # 标准库 Web 服务（无第三方依赖）
├── static/index.html     # Web 界面（协议徽章、收容实况、看护栏、图鉴）
├── simulate.py           # 平衡性批量模拟
├── tests/test_engine.py  # 30 项协议结算回归测试
├── .github/workflows/    # CI：多版本 Python 测试 + 平衡冒烟
├── RULES.md              # 完整规则书
├── CONTRIBUTING.md       # 设计支柱与加卡/加协议指南
├── CHANGELOG.md          # 更新日志
├── ROADMAP.md            # 路线图
└── LICENSE               # MIT（代码） + CC BY-SA 3.0（卡牌文本）
```

## Web 界面

```bash
python3 server.py            # http://127.0.0.1:8765
python3 server.py --port 9000
```

### 测试与模拟

```bash
python3 -m unittest discover -s tests -v   # 30 项协议结算回归测试
python3 simulate.py --games 300            # 平衡性批量模拟
```

## 文档

| 文件 | 内容 |
|---|---|
| [RULES.md](RULES.md) | 完整规则书：资源、24 种收容协议、回合流程、改卡指南 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 设计支柱、加卡流程、加协议流程、提交规范、版权红线 |
| [CHANGELOG.md](CHANGELOG.md) | 版本更新记录与平衡数据对比 |
| [ROADMAP.md](ROADMAP.md) | 下一步计划（以及明确不做的事） |
| [LICENSE](LICENSE) | 代码 MIT / 卡牌文本 CC BY-SA 3.0 双重授权 |

## 当前平衡数据（900 局模拟，v0.2 协议版）

| 指标 | 数值 |
|---|---|
| 先手胜率 | 42.0% |
| 平均回合数 | 9.5 |
| 「容量归零」结束占比 | 94.8% |
| 「压力顶爆」结束占比 | 4.8% |
| 回合上限 | 60 |

> 压力威慑力显著提升（v0.1 仅 0.1%）：看守型异常放任失效、疫情扩散不处理，
> 都会真的把自己顶爆。自爆惩罚符合「强即危险」的设计支柱。
>
> 一个有意思的新现象：**同归于尽型协议（2935 / 2317）让激进型后手更强**
> （51% vs 先手 34%）——看清对手的场面再决定要不要引爆结局，
> 这是协议化设计带来的自然策略深度。

## 授权

代码部分采用 [MIT License](LICENSE)；卡牌文本改编自
[SCP 基金会](https://scp-wiki.wikidot.com/)条目，采用
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)。
详见 [LICENSE](LICENSE)。

**注意**：SCP-173 的原始图片（Izumi Kato 的 *Untitled 2004*）不在 CC 协议内，
不得用于任何商业或公开分发的素材。

## 后续可做的事

- [x] 每张异常按原作设定拥有专属收容协议（v0.2）
- [x] D 级看守哨位 + 信息不对称揭示（v0.2）
- [x] Web 界面（server.py + static/，v0.2）
- [ ] 增加更多卡牌（现有 34 张，可扩到 60+；新协议只需改 cards.json + 引擎 tick）
- [ ] 让 AI 的策略差异化更明显
- [ ] 加入「镜像对局」或换牌组构筑
