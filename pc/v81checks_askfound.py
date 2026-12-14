"""2026-12-14（外部レビューの「先に直す 2」と「合わせて直す点」。中身は askmother.py の ask・pick_sources）。

    python pc/v81checks_askfound.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の母艦・Claude・録音は使わない（一時のフォルダ・作り物の探し方と答え・作り物の音声探し）。確かめること:
- "found" はいつも bool。答えがあれば true のまま（録音ストアなし・音声なし・音声あり・複数出典・出典番号なし）。
- 答えが無ければ false。音声を探す所が例外を出しても、答えは true のまま。
- "sources" は確かめられた番号だけ。番号が空・範囲の外だけなら sources は空で、先頭 8 件は "related"（関連候補）に。
- 何も見つからないときも "related" は空の配列で付く。
"""

from __future__ import annotations

import datetime
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import askmother  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="v81checks-"))
DAY = datetime.date(2026, 1, 10)


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


def fake_mother(name: str) -> dict:
    base = TMP / name
    (base / "scripts").mkdir(parents=True, exist_ok=True)
    (base / "scripts" / "Search-Lifelog.py").write_text("", encoding="utf-8")  # 有るかだけ見られる（動かさない）
    return {"lifelog_home": str(base)}


def hits(n: int) -> list[dict]:
    """架空の抜き出し n 件（日・時刻を分けて、同じものとしてまとめられないように）"""
    return [{"day": f"2026-01-{i % 9 + 1:02d}", "time": f"10:{i:02d}", "source": "app",
             "text": f"見本の話その{i}", "context": []} for i in range(n)]


def fake_call(used, found: bool = True, answer: str = "見本の答えです"):
    def call(system, prompt, **kwargs):
        if kwargs.get("tier") == "light":
            return {"data": {"queries": [{"words": ["見本"], "sources": [], "from": "", "to": ""}], "money": False,
                             "money_words": [], "topics": [], "lookups": []}}
        return {"data": {"answer": answer, "used": used, "found": found}}
    return call


class Store:
    """録音ストアの作り物（audioclip.locate を差し替えるので中身は使わない）"""


def run(label: str, config: dict, rows: list[dict], used, store, locate, found: bool = True, answer: str = "見本の答えです"):
    saved = (askmother.claude.call, askmother.run_search, askmother.SEMANTIC, askmother.audioclip.locate)
    try:
        askmother.claude.call = fake_call(used, found, answer)
        askmother.run_search = lambda _config, _query, _budget: [dict(r) for r in rows]
        askmother.SEMANTIC = None
        askmother.audioclip.locate = locate
        return askmother.ask("見本はどうなった？", config, today=DAY, store=store)
    finally:
        askmother.claude.call, askmother.run_search, askmother.SEMANTIC, askmother.audioclip.locate = saved


def no_audio(*_args):
    return None


def with_audio(_store, day, moment, text, source):
    return {"available": True, "audio": "sample.m4a", "offset": 1.0, "length": 5.0,
            "conversation": f"{day}|0", "path": "/audio-clip?audio=sample.m4a&offset=1.00&length=5.00"}


def first_only():
    """複数出典で、最初に探した 1 件だけ音声があり、あとは無い（前は最後の null で found が消えた）"""
    calls = []

    def locate(_store, day, moment, text, source):
        calls.append(text)
        return with_audio(_store, day, moment, text, source) if len(calls) == 1 else None
    return locate


def broken(*_args):
    raise RuntimeError("音声の置き場が読めない（作り物）")


def check_found() -> int:
    failed = 0
    config = fake_mother("found")
    rows = hits(10)
    cases = [
        ("録音ストアなし", None, no_audio, [1]),
        ("音声なし", Store(), no_audio, [1]),
        ("音声あり", Store(), with_audio, [1]),
        ("複数出典（最後は音声なし）", Store(), first_only(), [1, 2]),
        ("出典番号なし", Store(), no_audio, []),
    ]
    for label, store, locate, used in cases:
        got = run(label, config, rows, used, store, locate)
        failed += say(got["found"] is True, f"{label}: 答えがあれば found は true（bool）のまま（{got['found']!r}）")
    got = run("音声あり", config, rows, [1], Store(), with_audio)
    failed += say(got["sources"] and got["sources"][0].get("audio", {}).get("audio") == "sample.m4a",
                  "音声の場所は出どころの 1 件の \"audio\" に入る")
    got = run("複数出典", config, rows, [1, 2], Store(), first_only())
    with_clip = [s for s in got["sources"] if "audio" in s]
    failed += say(len(got["sources"]) == 2 and len(with_clip) == 1 and got["found"] is True,
                  "複数出典: 音声のある 1 件だけに audio・found は true")
    got = run("音声探しが例外", config, rows, [1, 2], Store(), broken)
    failed += say(got["found"] is True and len(got["sources"]) == 2 and not any("audio" in s for s in got["sources"]),
                  "音声を探す所が例外を出しても、答えは true・出どころはそのまま（audio なし）")
    got = run("答えなし", config, rows, [], Store(), with_audio, found=False, answer="")
    failed += say(got["found"] is False and got["answer"] == askmother.NOT_FOUND and got["sources"] == []
                  and got["related"] == [], "答えが無ければ found は false・sources も related も空")
    got = run("found だけ true で答えが空", config, rows, [1], None, no_audio, found=True, answer="")
    failed += say(got["found"] is False, "Claude が found=true でも答えが空なら false")
    got = run("抜き出し 0 件", config, [], [1], Store(), with_audio)
    failed += say(got["found"] is False and got["sources"] == [] and got["related"] == [],
                  "何も見つからないときも related は空の配列で付く")
    return failed


def check_related() -> int:
    failed = 0
    config = fake_mother("related")
    rows = hits(10)
    got = run("出典番号なし", config, rows, [], None, no_audio)
    failed += say(got["sources"] == [] and len(got["related"]) == askmother.RELATED_MAX == 8,
                  f"番号が空なら sources は空・先頭 8 件は related（{len(got['sources'])}・{len(got['related'])}）")
    failed += say([r["n"] for r in got["related"]] == list(range(1, 9)), "related は渡した抜き出しの先頭から")
    got = run("番号が範囲の外だけ", config, rows, [0, 11, 99], None, no_audio)
    failed += say(got["sources"] == [] and len(got["related"]) == 8, "番号が範囲の外だけなら、確かめられない扱い（related）")
    got = run("番号あり", config, rows, [3, 3, 5, 42], None, no_audio)
    failed += say([s["n"] for s in got["sources"]] == [3, 5] and got["related"] == [],
                  "確かめられた番号だけを sources に（重なり・範囲の外は落とす）・related は空")
    got = run("関連候補にも音声", config, rows, [], Store(), with_audio)
    failed += say(all(r.get("audio") for r in got["related"]), "related の 1 件にも audio が付く（前の sources と同じ）")
    keys = set(askmother.source_row({"n": 1, "day": "2026-01-01", "time": "", "source": "app", "text": "x"}))
    failed += say(keys == {"n", "day", "time", "source", "label", "text"}, f"1 件の形は今までどおり {sorted(keys)}")
    got = run("答えなし・番号あり", config, rows, [2], None, no_audio, found=False, answer="")
    failed += say(got["found"] is False and [s["n"] for s in got["sources"]] == [2] and got["related"] == [],
                  "答えなしで番号があるときは前と同じく sources に（related は空）")
    return failed


def run_all() -> int:
    return check_found() + check_related()


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
