"""2026-12-05（s57）: 場所のノート・案件のノートを正本に一本化した分を確かめる（pages.py）。本物の HOME・母艦は使わない（一時フォルダ）。

    python pc/v57checks_placenote.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

- GET /place-pages: 項目に省ける "note"（人のページと同じ形・read_note で確かめる）を通す。無ければ行の形は前のまま
- GET /threads: 仕事の糸（案件のノートから来たもの）に省ける "note" を通す。無い糸・私的な糸は前のまま
- 前の形の写し（note の無いもの）・形の違う note は、前と同じ項目を返す（note のキーを付けない）
名前・文はすべて作り物（見本カフェ・見本案件）。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if not any(mark in os.environ.get("LOCALAPPDATA", "")
           for mark in ("v25s", "v26s", "v27s", "v30s", "v31s", "v32s", "v33s", "v34s", "v35s", "v55s", "v57s")):
    os.environ["LOCALAPPDATA"] = str(Path(tempfile.mkdtemp(prefix="v57s-local-")))

import pages  # noqa: E402
from v6checks import say  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="v57s-"))
PLACE_KEYS = {"id", "name", "sure", "visit_days", "visits", "last_day", "spent", "with", "recent"}
THREAD_KEYS = {"id", "title", "kind", "status", "decided", "open", "next", "days", "last_day", "source"}


def mother(name: str) -> Path:
    base = TMP / name
    base.mkdir(parents=True, exist_ok=True)
    return base


def write(base: Path, rel: Path, items: list) -> None:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "generated_at": "2026-12-05T03:00:00+09:00", "items": items},
                               ensure_ascii=False), encoding="utf-8")


def place(pid: str, name: str, **over) -> dict:
    row = {"id": pid, "name": name, "sure": False, "visit_days": 2, "visits": 3, "last_day": "2026-11-14", "spent": 1280,
           "with": [], "recent": [{"day": "2026-11-14", "time": "14:28–14:45", "amount": 780, "with": [],
                                   "talk": "見本の打ち合わせ"}]}
    row.update(over)
    return row


def thread(tid: str, title: str, kind: str = "work", **over) -> dict:
    row = {"id": tid, "title": title, "kind": kind, "status": "open", "decided": [{"text": "金曜に出す", "day": "2026-11-14"}],
           "open": [], "next": "資料を直す", "days": ["2026-11-14", "2026-11-12"], "last_day": "2026-11-14", "source": "machine"}
    row.update(over)
    return row


PLACE_NOTE = {"name": "見本カフェ",
              "sections": [{"title": "立ち寄り", "auto": True, "lines": ["- 行った日: 2 日", "| 2026-11-14 | 14:28–14:45 |"]},
                           {"title": "そこでの会話", "auto": True, "lines": ["- 2026-11-14 14:28–14:45: 見本の打ち合わせ"]},
                           {"title": "手書き", "auto": False, "lines": ["本人の\tメモ", 7]},
                           {"title": "", "lines": ["題の無い節は落とす"]}]}


def check_places() -> int:
    failed = 0
    base = mother("places")
    write(base, pages.PLACES, [place("pl_a", "見本カフェ", note=PLACE_NOTE), place("pl_b", "見本の駅"),
                               place("pl_c", "見本の店", note={"name": "x", "sections": [{"title": "", "lines": []}]}),
                               place("pl_d", "見本の公園", note="文")])
    got = pages.read_place_pages(base)
    items = {i["id"]: i for i in got.get("items") or []}
    failed += say(set(items) == {"pl_a", "pl_b", "pl_c", "pl_d"}, f"場所のページ: note があっても無くても項目は残す {sorted(items)}")
    a = items.get("pl_a", {})
    note = a.get("note") or {}
    titles = [(s["title"], s["auto"]) for s in note.get("sections") or []]
    failed += say(note.get("name") == "見本カフェ" and titles == [("立ち寄り", True), ("そこでの会話", True), ("手書き", False)],
                  f"場所のページ: note の節（自動の箱の印つき）を通し、題の無い節は落とす {titles}")
    hand = (note.get("sections") or [{}, {}, {}])[2] if len(note.get("sections") or []) > 2 else {}
    failed += say(hand.get("lines") == ["本人の メモ"], f"場所のページ: 制御文字は空白に・文でない行は落とす {hand.get('lines')}")
    failed += say(set(a) == PLACE_KEYS | {"note"}, f"場所のページ: note のある項目のキー {sorted(a)}")
    failed += say(all(set(items.get(k, {})) == PLACE_KEYS for k in ("pl_b", "pl_c", "pl_d")),
                  "場所のページ: note が無い・空・形が違う項目は前と同じキー（note を付けない）")
    failed += say(a.get("recent") and a["recent"][0].get("talk") == "見本の打ち合わせ", "場所のページ: 立ち寄りの行は前のまま")
    return failed


def check_threads() -> int:
    failed = 0
    base = mother("threads")
    pj_note = {"name": "見本案件",
               "sections": [{"title": "メモ", "auto": False, "lines": ["本人の手書き"]},
                            {"title": "いまの記録", "auto": True, "lines": ["- 語彙辞書: 出現 3 回"]},
                            {"title": "話題の糸", "auto": True, "lines": ["- いま: まだのことがある", "### 決まったこと",
                                                                        "- 金曜に出す（2026-11-14）"]}]}
    write(base, pages.THREADS, [thread("th_a", "見本案件", note=pj_note), thread("th_b", "見本旅行", kind="private"),
                                thread("th_c", "見本の別件", note={"sections": "節ではない"})])
    got = pages.read_threads(base)
    items = {i["id"]: i for i in got.get("items") or []}
    failed += say(set(items) == {"th_a", "th_b", "th_c"}, f"話題の糸: note があっても無くても糸は残す {sorted(items)}")
    a = items.get("th_a", {})
    secs = (a.get("note") or {}).get("sections") or []
    failed += say([s["title"] for s in secs] == ["メモ", "いまの記録", "話題の糸"] and secs[2]["auto"] is True
                  and "### 決まったこと" in secs[2]["lines"], "話題の糸: 案件のノートの節を通す（小見出しの行もそのまま）")
    failed += say(set(a) == THREAD_KEYS | {"note"}, f"話題の糸: note のある糸のキー {sorted(a)}")
    failed += say(set(items.get("th_b", {})) == THREAD_KEYS and set(items.get("th_c", {})) == THREAD_KEYS,
                  "話題の糸: 私的な糸・形の違う note は前と同じキー")
    return failed


def check_old_feed() -> int:
    """前の形の写し（s55 より前）がそのまま読めること"""
    failed = 0
    base = mother("old")
    write(base, pages.PLACES, [place("pl_old", "見本の古い店")])
    write(base, pages.THREADS, [thread("th_old", "見本の古い案件")])
    p = pages.read_place_pages(base).get("items") or []
    t = pages.read_threads(base).get("items") or []
    failed += say(len(p) == 1 and set(p[0]) == PLACE_KEYS and len(t) == 1 and set(t[0]) == THREAD_KEYS,
                  "前の形の写し: 場所のページ・話題の糸とも前と同じ形で返す")
    return failed


CHECKS = [check_places, check_threads, check_old_feed]


def run_all() -> int:
    failed = 0
    for check in CHECKS:
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001 — 1 つが落ちても、ほかは確かめる
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が途中で落ちました: {error!r}")
    return failed


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(main())
