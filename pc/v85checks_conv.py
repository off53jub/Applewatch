"""会話ごとの見出しと要点でも、意味で探せるか（convindex.py・lifelog_mcp.py の search_meaning。2026-12-25）

    python pc/v85checks_conv.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の記録・本物の Ollama・この PC の %LOCALAPPDATA%\\LifeLogPC には触れない（一時フォルダ・作り物の記録・作り物の数の並び）。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import convindex  # noqa: E402
import jobfirst  # noqa: E402
import lifelog_mcp  # noqa: E402
import records  # noqa: E402
import semantic  # noqa: E402
from v6checks import say  # noqa: E402
from v9checks import FakeEmbedder  # noqa: E402

BASE = 1_798_000_000_000


class Counting(FakeEmbedder):
    """頼まれた文を覚えておく（同じ文を作り直していないかを見る）"""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def embed(self, texts):
        self.asked += list(texts)
        return super().embed(texts)


def talk(minute: int, title: str | None, points: list[str], text: str, speaker: str = "見本さん", work: bool = False) -> dict:
    start = BASE + minute * 60_000
    return {"start": records.iso_ms(start), "end": records.iso_ms(start + 50_000), "title": title, "points": points, "work": work,
            "lines": [{"time": records.iso_ms(start + 1000), "text": text, "speaker": speaker},
                      {"time": records.iso_ms(start + 9000), "text": "うん。", "speaker": "人物12"}]}


def write(home: Path, day: str, talks: list[dict], step: int) -> None:
    folder = home / "records"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}.json"
    work = [t["start"] for t in talks if t.pop("work", False)]   # 職場の印は、記録の頭に会話の始まりで並ぶ（iPhone の書き方）
    path.write_text(json.dumps({"conversations": talks, "work": work}, ensure_ascii=False), encoding="utf-8")
    os.utime(path, (1_798_000_000 + step, 1_798_000_000 + step))


def rows(index) -> dict[str, str]:
    with index.lock, index.connect() as db:
        return dict(db.execute("SELECT id, text FROM items"))


def check_index() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        trip = talk(0, "年末の旅行の相談", ["行き先は温泉にする", "車で行く"], "予定が。")
        seat = talk(60, "席の予約", ["窓ぎわを取る"], "うん。", work=True)
        blank = talk(120, None, [], "見出しの無い会話")
        write(home, "2026-12-22", [trip, seat, blank], 1)
        write(home, "2026-12-21", [talk(-1440, "見本の打ち合わせ", ["資料を直す"], "はい。", speaker="人物7")], 1)
        logged: list[str] = []
        embedder = Counting()
        index = semantic.SemanticIndex(home / convindex.FILE, embedder, lambda m: None)
        config: dict = {}
        conv = convindex.ConvIndex(home / "records", index, logged.append, lambda: config)
        config["conversation_semantic"] = False
        failed += say(conv.tick() is None and not embedder.asked, "config.json の \"conversation_semantic\": false なら何もしない")
        config.clear()
        busy, jobfirst.busy = jobfirst.busy, lambda *a, **k: True
        try:
            failed += say(conv.tick() is None, "新しい区切りが待っているあいだは見送る")
        finally:
            jobfirst.busy = busy
        made = conv.tick()
        texts = rows(index)
        failed += say(made == 3 and len(texts) == 3 and not any("見出しの無い" in t for t in texts.values()),
                      f"見出しと要点のある会話だけを置く（{made} 個）")
        one = texts[f"2026-12-22|{BASE}"]
        failed += say(one == "年末の旅行の相談\n行き先は温泉にする\n車で行く\n話した人: 見本さん" and "予定が" not in one
                      and "人物" not in "".join(texts.values()), "置く文は見出し・要点・名前の分かる人だけ（行の文・人物N は入れない）")
        failed += say(logged and not any("旅行" in m for m in logged), "記録には数だけ書く")
        before = len(embedder.asked)
        failed += say(conv.tick() is None and len(embedder.asked) == before, "変わっていなければ何もしない")
        # 1 つ直し、1 つ消す
        write(home, "2026-12-22", [talk(0, "年末の旅行の相談", ["行き先は海にする"], "予定が。")], 2)
        made = conv.tick()
        texts = rows(index)
        failed += say(made == 1 and set(texts) == {f"2026-12-22|{BASE}", f"2026-12-21|{BASE - 1440 * 60_000}"} and "海" in texts[f"2026-12-22|{BASE}"],
                      "変わった日だけ置き直し、無くなった会話は消す（ほかの日はそのまま）")
        write(home, "2026-12-22", [talk(0, "年末の旅行の相談", ["行き先は海にする"], "予定が。", work=True)], 3)
        failed += say(conv.tick() == 0, "文が同じなら、数の並びを作り直さない")
        (home / "records" / "2026-12-20.json").write_text("{こわれた", encoding="utf-8")
        failed += say(conv.tick() == 0 and conv.tick() is None, "読めない記録でつまずかない・同じものを何度も読まない")
        # 1 回の量
        saved, convindex.PER_TICK = convindex.PER_TICK, 2
        try:
            for d in range(1, 6):
                write(home, f"2026-11-0{d}", [talk(-60000 + d * 1440, f"見本 {d}", ["要点"], "あ")], 1)
            first = conv.tick()
            left = len(conv.changed())
            failed += say(first == 2 and left == 3, f"1 回に置くのは少しずつ（{first} 個・残り {left} 日）")
            while conv.tick() is not None:
                pass
            failed += say(len(rows(index)) == 7 and not conv.changed(), "何回かに分けて、全部の日を置く")
        finally:
            convindex.PER_TICK = saved
    return failed


def check_mcp() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        write(home, "2026-12-22", [talk(0, "年末の旅行の相談", ["行き先は温泉にする", "車で行く"], "予定が。"),
                                   talk(60, "席の予約", ["窓ぎわを取る"], "うん。", work=True)], 1)
        embedder = FakeEmbedder()
        lines = semantic.SemanticIndex(home / "semantic.db", embedder, lambda m: None)
        lines.index([{"id": "a", "day": "2026-12-22", "time": (BASE + 1000) / 1000, "speaker": "見本さん", "text": "予定が。", "work": False,
                      "conversation": f"2026-12-22|{BASE}"}])
        tools = lifelog_mcp.Tools(home, embedder, {})
        ask = {"query": "年末の旅行の相談 行き先は温泉にする", "k": 3}
        failed += say("conversations" not in tools.call("search_meaning", ask), "索引がまだ無ければ、答えの形は前のまま")
        conv = convindex.ConvIndex(home / "records", semantic.SemanticIndex(home / convindex.FILE, embedder, lambda m: None), lambda m: None)
        conv.tick()
        got = tools.call("search_meaning", ask)
        top = (got.get("conversations") or [{}])[0]
        failed += say(top.get("id") == f"2026-12-22|{BASE}" and top.get("title") == "年末の旅行の相談" and "score" in top
                      and "lines" in top and [h["text"] for h in got["hits"]] == ["予定が。"],
                      "MCP search_meaning: 見出しと要点の近い会話を conversations に付ける（行の答えは今までどおり）")
        failed += say(len(got["conversations"]) <= lifelog_mcp.CONV_K
                      and "conversations" not in tools.call("search_meaning", {**ask, "from": "2026-12-23"}), "数の上限と、日の範囲を守る")
        lifelog_mcp.INCLUDE_WORK = False
        try:
            hidden = tools.call("search_meaning", {"query": "席の予約 窓ぎわを取る", "k": 3})
        finally:
            lifelog_mcp.INCLUDE_WORK = True
        failed += say(all(c["title"] != "席の予約" for c in hidden.get("conversations") or []), "--exclude-work のときは職場の会話を出さない")
        write(home, "2026-12-22", [talk(60, "席の予約", ["窓ぎわを取る"], "うん。")], 2)
        gone = tools.call("search_meaning", ask)
        failed += say(all(c["title"] == "席の予約" for c in gone.get("conversations") or []), "記録から消えた会話は、索引に残っていても出さない")
        (home / convindex.FILE).write_bytes(b"broken")
        broken = lifelog_mcp.Tools(home, embedder, {}).call("search_meaning", ask)
        failed += say("hits" in broken and "conversations" not in broken, "索引が壊れていても、行の答えは返す")
    return failed


def run_all() -> int:
    return check_index() + check_mcp()


if __name__ == "__main__":
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    sys.exit(1 if failed else 0)
