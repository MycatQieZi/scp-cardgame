"""SCP 卡牌对战 —— 轻量 Web 服务（Python 标准库，无第三方依赖）

用法：
    python3 server.py                 # 默认 http://127.0.0.1:8765
    python3 server.py --port 9000

接口：
    GET  /                页面
    GET  /api/state       当前对局状态
    POST /api/new         {"style": "balanced", "seed": 42}
    POST /api/play        {"hand": 0, "target": null}
    POST /api/dec         {"index": 0}
    POST /api/end         结束人类回合，AI 自动行动
"""

from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from ai import AIPlayer
from engine import (
    AP_PER_TURN,
    CARD_TYPE_NAMES,
    CONTAINMENT_NAMES,
    MAX_FIELD,
    MAX_INTEGRITY,
    MAX_SENTRIES,
    TURN_LIMIT,
    Card,
    Game,
    GameError,
    effect_name,
    effect_text,
    protocol_name,
)

ROOT = Path(__file__).parent
INDEX = ROOT / "static" / "index.html"

_lock = threading.Lock()
_game: Optional[Game] = None
_ai: Optional[AIPlayer] = None

VALID_STYLES = ("conservative", "balanced", "aggressive")


def _card_json(c: Card, index: int) -> dict:
    return {
        "index": index,
        "id": c.id,
        "name": c.name,
        "cn_name": c.cn_name,
        "object_class": c.object_class,
        "card_type": c.card_type,
        "card_type_name": CARD_TYPE_NAMES.get(c.card_type, c.card_type),
        "cost": c.cost,
        "upkeep": c.upkeep,
        "scope": c.scope,
        "scope_val": c.scope_val,
        "intensity": c.intensity,
        "intensity_val": c.intensity_val,
        "effect": c.effect,
        "effect_name": effect_name(c),
        "effect_text": effect_text(c),
        "hazard": c.hazard,
        "tags": list(c.tags),
        "counters": list(c.counters),
        "flavor": c.flavor,
        "containment": c.containment,
        "containment_name": protocol_name(c),
        "mechanic": c.mechanic,
        "proto": {k: v for k, v in c.proto.items() if k != "type"},
    }


def _state(game: Game) -> dict:
    me = game.players[0]
    opp = game.players[1]

    def hand_json(p):
        return [_card_json(c, i) for i, c in enumerate(p.hand)]

    def board_json(p, hide_face_down: bool):
        rows = []
        for i, fc in enumerate(p.board):
            if hide_face_down and fc.face_down:
                rows.append(
                    {
                        "index": i,
                        "hidden": True,
                        "face_down": True,
                        "object_class": "???",
                        "hazard": None,
                        "note": "背面朝下的异常，需使用 D 级人员揭示",
                    }
                )
            else:
                c = fc.card
                row = _card_json(c, i)
                row.update(
                    {
                        "hidden": False,
                        "face_down": fc.face_down,
                        "uid": fc.uid,
                        "live_hazard": fc.effective_hazard,
                        "live_power": fc.effective_power,
                        "status": fc.status,
                        "watchers": fc.watchers,
                        "eyes": fc.eyes,
                        "watch_need": c.p("need", 0) if c.containment == "sentry" else 0,
                        "is_watched": fc.is_watched,
                        "breach": fc.breach,
                        "adapt": fc.adapt,
                        "seals": fc.seals if c.containment == "seals" else None,
                        "timer": fc.timer if c.containment == "doom" else None,
                        "submerged": fc.submerged if c.containment == "phase" else None,
                        "immune_counter": fc.immune_to_counter,
                        "immune_reveal": fc.immune_to_reveal,
                        "reseal_cost": c.p("reseal_cost", 0) if c.containment == "seals" else 0,
                    }
                )
                rows.append(row)
        return rows

    def sentry_json(p):
        rows = []
        for i, s in enumerate(p.sentries):
            rows.append(
                {
                    "index": i,
                    "name": s.card.cn_name,
                    "watching_uid": s.watching_uid,
                    "watching": next(
                        (fc.card.cn_name for fc in p.board if fc.uid == s.watching_uid),
                        "待指派",
                    ),
                }
            )
        return rows

    return {
        "turn": game.turn,
        "current": game.current,
        "winner": game.winner,
        "end_reason": game.end_reason,
        "max_integrity": MAX_INTEGRITY,
        "max_field": MAX_FIELD,
        "max_sentries": MAX_SENTRIES,  # 基础上限；己方实际见 me.sentry_cap
        "max_ap": AP_PER_TURN,
        "turn_limit": TURN_LIMIT,
        "card_count": len(game.cards),
        "containment_names": CONTAINMENT_NAMES,
        "me": {
            "name": me.name,
            "integrity": me.integrity,
            "integrity_cap": me.integrity_cap,
            "pressure": me.pressure,
            "ap": me.ap,
            "hand": hand_json(me),
            "board": board_json(me, hide_face_down=False),
            "sentries": sentry_json(me),
            "sentry_cap": me.sentry_cap(),
            "eyes_pool": me.eyes_pool(),
            "watch_targets": game.legal_watch_targets(0),
            "reseal_targets": game.legal_reseal_targets(0),
            "counter_cost": {
                c.id: game.counter_cost(0, c) for c in me.hand if c.is_counter
            },
            "reveal_targets": game.legal_reveal_targets(0),
            "deck": len(me.deck),
            "discard": len(me.discard),
        },
        "opp": {
            "name": opp.name,
            "integrity": opp.integrity,
            "integrity_cap": opp.integrity_cap,
            "pressure": opp.pressure,
            "hand_count": len(opp.hand),
            "board": board_json(opp, hide_face_down=True),
            "sentries": sentry_json(opp),
            "deck": len(opp.deck),
            "discard": len(opp.discard),
        },
        "log": [
            {"turn": e.turn, "actor": e.actor, "text": e.text}
            for e in game.log[-30:]
        ],
    }


def _new_game(style: str, seed: Optional[int]) -> None:
    global _game, _ai
    _game = Game(seed=seed)
    _ai = AIPlayer(style=style if style in VALID_STYLES else "balanced", seed=seed)
    # 人类先手：开始第 1 回合
    _game.start_turn()


def _ai_turn() -> None:
    """在人类结束回合后执行 AI 回合，然后开启人类的下一个回合。"""
    global _game, _ai
    assert _game is not None and _ai is not None
    _ai.take_turn(_game, 1)
    if _game.winner is None and _game.current == 0:
        _game.start_turn()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 压低访问日志噪音
        pass

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, path: Path) -> None:
        if not path.exists():
            self.send_error(404, "index.html not found")
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            self._send_html(INDEX)
            return
        if self.path == "/api/state":
            with _lock:
                if _game is None:
                    _new_game("balanced", None)
                self._send_json(200, {"ok": True, "state": _state(_game)})
            return
        if self.path == "/api/cards":
            with _lock:
                if _game is None:
                    _new_game("balanced", None)
                cards = [
                    _card_json(c, i)
                    for i, c in enumerate(_game.cards.values())
                ]
            self._send_json(200, {"ok": True, "cards": cards})
            return
        self.send_error(404)

    def do_POST(self) -> None:
        data = self._read_json()
        if self.path == "/api/new":
            with _lock:
                _new_game(data.get("style", "balanced"), data.get("seed"))
                self._send_json(200, {"ok": True, "state": _state(_game)})
            return

        with _lock:
            if _game is None:
                _new_game("balanced", None)
            assert _game is not None
            try:
                if self.path == "/api/play":
                    hand = data.get("hand")
                    target = data.get("target")
                    if hand is None:
                        raise GameError("缺少手牌序号")
                    _game.play_card(0, int(hand), None if target is None else int(target))
                elif self.path == "/api/dec":
                    idx = data.get("index")
                    if idx is None:
                        raise GameError("缺少场上序号")
                    _game.decommission(0, int(idx))
                elif self.path == "/api/watch":
                    hand = data.get("hand")
                    board = data.get("board")
                    if hand is None or board is None:
                        raise GameError("缺少手牌或场上序号")
                    _game.assign_sentinel(0, int(hand), int(board))
                elif self.path == "/api/reseal":
                    idx = data.get("index")
                    if idx is None:
                        raise GameError("缺少场上序号")
                    _game.reseal(0, int(idx))
                elif self.path == "/api/end":
                    _game.end_turn()
                    if _game.winner is None:
                        _ai_turn()
                else:
                    self.send_error(404)
                    return
            except GameError as e:
                self._send_json(400, {"ok": False, "error": str(e), "state": _state(_game)})
                return
            except Exception as e:  # 兜底，避免服务崩掉
                self._send_json(500, {"ok": False, "error": f"内部错误：{e}", "state": _state(_game)})
                return

            self._send_json(200, {"ok": True, "state": _state(_game)})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    _new_game("balanced", None)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"SCP 卡牌对战服务已启动：http://{args.host}:{args.port}")
    print("按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
