"""LifeLog PC: 会話ごとの見出しと要点でも、意味で探せるようにする（2026-12-25）。

今までの「意味で探す」（semantic.py）は、文字起こしの 1 行ずつとの近さだけを見ていた。「年末の予定の相談」と聞くと
「予定が。」のような短い一言ばかりが上に来て、その話をした会話にたどり着けないことが多かった。
そこで、会話ごとの「見出し＋要点＋話した人の名前」も数の並びにして、別のファイル <home>/semantic-conv.db に置く
（semantic.db には混ぜない＝前の版に戻しても、今までの探し方は変わらない）。使うのは MCP の search_meaning だけ。

測った結果（PLAUD の題 44 個を問いにして、同じ時間の会話が出るか。docs/meaning-conversations.md）:
同じ 15 件を返すなら、行だけ 15 件より、行 10 件＋会話 5 件のほうが当たる（その日だけ 86 → 100%・前後 7 日 66 → 82%）。

- 材料は <home>/records/<日>.json を読むだけ。見出しと要点の無い会話は置かない
- 15 分ごとに、変わった日だけを新しい日から。1 回に新しく数の並びにするのは PER_TICK 個くらいまで（はじめの分は何回かに分かれる）
- 新しい区切りが待っているあいだは見送る（jobfirst）。文も数の並びも、この PC の外には送らない
- 止めるのは config.json の "conversation_semantic": false
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

import jobfirst
import records

FILE = "semantic-conv.db"
EVERY = 900.0        # 変わった日を見る間（秒）
FIRST_WAIT = 90.0    # 起動してから初めて見るまで
PER_TICK = 60        # 1 回に新しく数の並びにする数の目安（仮。CPU だけで 1 つ約 0.3 秒）
TEXT_LIMIT = 900     # 1 つの会話の文の長さ（文字）
UNNAMED = re.compile(r"人物\d+")


def on(config: dict | None) -> bool:
    return (config or {}).get("conversation_semantic") is not False


def text_of(conversation: dict) -> str:
    """数の並びにする文（見出し・要点・名前の分かる人）。見出しか要点が無ければ空"""
    title = str(conversation.get("title") or "").strip()
    points = [str(p).strip() for p in conversation.get("points") or [] if str(p).strip()]
    if not title or not points:
        return ""
    names = sorted({str(line.get("speaker") or "").strip() for line in conversation.get("lines") or []} - {"", "自分"})
    names = [n for n in names if not UNNAMED.fullmatch(n)]
    return "\n".join([title, *points, *(["話した人: " + "・".join(names)] if names else [])])[:TEXT_LIMIT]


def items_of(day: str, parsed: dict) -> list[dict]:
    """その日の記録（records.parse_record の形）→ 索引に置く形（id は会話の id "日|始まりのミリ秒"）"""
    out = []
    for c in parsed.get("conversations") or []:
        text = text_of(c)
        if not text:
            continue
        ident = f"{day}|{c['start']}"
        out.append({"id": ident, "day": day, "time": c["start"] / 1000.0, "speaker": None, "text": text,
                    "work": c.get("work") is not False, "conversation": ident})
    return out


class ConvIndex:
    """records の変わった日を見て、index（semantic.SemanticIndex。置き場所は FILE）に置き直す"""

    def __init__(self, folder: Path, index, log: Callable[[str], None], config: Callable[[], dict] | None = None) -> None:
        self.folder = Path(folder)
        self.index = index
        self.log = log
        self.config = config or (lambda: {})
        self.stamps: dict[str, tuple[int, int]] = {}

    def changed(self) -> list[tuple[str, Path, tuple[int, int]]]:
        """前に見たときから変わった日（新しい順）"""
        out = []
        try:
            paths = sorted(self.folder.glob("????-??-??.json"), reverse=True)
        except OSError:
            return out
        for path in paths:
            day = path.name[:-len(".json")]
            if not records.valid_day(day):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            stamp = (stat.st_mtime_ns, stat.st_size)
            if self.stamps.get(day) != stamp:
                out.append((day, path, stamp))
        return out

    def put_day(self, day: str, path: Path) -> int:
        """1 日分を置き直す。無くなった会話は消す。新しく数の並びにした数を返す"""
        try:
            parsed = records.parse_record(json.loads(path.read_bytes().decode("utf-8")))
        except (OSError, UnicodeDecodeError, ValueError):
            return 0   # 書いている途中など。変わったら（時刻が変わるので）また見る
        items = items_of(day, parsed)
        self.index.index(items)
        made = self.index.embedded if items else 0
        keep = {item["id"] for item in items}
        with self.index.lock, self.index.connect() as db:
            gone = [r[0] for r in db.execute("SELECT id FROM items WHERE day=?", (day,)) if r[0] not in keep]
            for ident in gone:
                db.execute("DELETE FROM items WHERE id=?", (ident,))
            if gone:
                self.index._cache = None
        return made

    def tick(self) -> int | None:
        """変わった日を置き直す。何もしなかったら None・したら新しく数の並びにした数"""
        if not self.index.enabled or jobfirst.busy() or not on(self.config()):
            return None
        days = self.changed()
        if not days or not self.index.available():
            return None
        made = 0
        for day, path, stamp in days:
            made += self.put_day(day, path)
            self.stamps[day] = stamp
            if made >= PER_TICK or jobfirst.busy():
                break
        if made:
            self.log(f"意味で探す: 会話の見出しと要点 {made} 個を置きました（残り {len(self.changed())} 日）")  # 中身は書かない
        return made

    def start(self) -> None:
        def run() -> None:
            time.sleep(FIRST_WAIT)
            while True:
                try:
                    self.tick()
                except Exception as error:  # noqa: BLE001 — 何があっても受け付けは続ける
                    self.log(f"会話の見出しと要点を索引にできませんでした: {type(error).__name__}")
                time.sleep(EVERY)

        threading.Thread(target=run, name="semantic-conv", daemon=True).start()
