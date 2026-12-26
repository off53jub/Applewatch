"""PLAUD の録音も意味で探せるか・録れていない時間の一言が出る所と出ない所（plaudmeaning.py。2026-12-26）

    python pc/v92checks_plaudmeaning.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の記録・本物の Ollama には触れない（一時フォルダ・作り物の文・作り物の数の並び）。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lifelog_mcp  # noqa: E402
import mothersearch  # noqa: E402
import semantic  # noqa: E402
from v6checks import say  # noqa: E402
from v9checks import FakeEmbedder  # noqa: E402

TRIP = "来年の春の旅行は電車で行くことにしました。宿はまだ決めていません。"
SEAT = "見本の会議の席を決めます。窓ぎわは見本さんにお願いします。"
OLD = "前の月の見本の打ち合わせです。資料の直しは終わっています。"


def make(base: Path) -> None:
    for day, title, text in (("2026-12-20", "旅行の相談", TRIP), ("2026-12-21", "見本の会議", SEAT), ("2026-11-02", "前の打ち合わせ", OLD)):
        folder = base / "archive" / "plaud" / day[:4] / day[5:7]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{day[8:]}_{title}.md").write_text(f"# {title}\n\n- source: plaud\n- date: {day}\n\n話者1 00:00:03\n{text}\n", encoding="utf-8")
    folder = base / "digests" / "canonical"
    folder.mkdir(parents=True)
    line = {"source": "plaud", "speaker": None}
    for day, rows in (("2026-12-20", [dict(line, time="13:05:03", rec=0, text="別の録音の文です。関係ありません。"),
                                      dict(line, time="15:10:03", rec=1, text=TRIP)]),
                      ("2026-12-21", [dict(line, time=f"10:0{i}:00", rec=0, text=SEAT) for i in range(3)])):
        (folder / f"{day}.json").write_text(json.dumps({"day": day, "recordings": [], "lines": rows}, ensure_ascii=False), encoding="utf-8")
    gaps = [{"start": "09:55", "end": "10:30", "reason": "中断"},                     # 文がある（PLAUD が録れていた）
            {"start": "11:00", "end": "12:00", "reason": "PC が預かっている"},        # 録れている
            {"start": "13:00", "end": "14:20", "reason": "録音中だったが文字が無い"},  # 声が無かっただけ
            {"start": "17:00", "end": "18:15", "reason": "止まりかけ"}]
    (base / "state").mkdir()
    (base / "state" / "capture_gaps.json").write_text(json.dumps({"days": [{"day": "2026-12-21", "gaps": gaps}]}, ensure_ascii=False), encoding="utf-8")


def check() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home, base = Path(folder) / "home", Path(folder) / "mother"
        (home / "records").mkdir(parents=True)
        make(base)
        embedder = FakeEmbedder()
        semantic.SemanticIndex(home / "semantic.db", embedder, lambda m: None)
        real, lifelog_mcp.Tools._mother = lifelog_mcp.Tools._mother, lambda self: base
        try:
            tools = lifelog_mcp.Tools(home, embedder, {})
            ask = {"query": TRIP, "include_digest": False}
            failed += say("plaud_recordings" not in tools.call("search_meaning", ask), "母艦の索引がまだ無ければ、今までどおり（こわれない）")
            index = mothersearch.MotherIndex(home / "semantic.db", embedder, lambda: base, lambda m: None)
            index.step(budget=10**6, files=mothersearch.discover(base, None, with_state=False))
            got = tools.call("search_meaning", ask).get("plaud_recordings") or []
            first = got[0] if got else {}
            failed += say(len(got) == 3 and first.get("title") == "旅行の相談" and first["day"] == "2026-12-20", "近い録音が、録音ごとに 1 つ・近い順に出る")
            failed += say(first.get("conversation") == "2026-12-20|plaud|1" and first.get("local") == "15:10:03", "正本の同じ文の行から、時刻と開ける id が付く")
            opened = tools.call("get_conversation", {"id": first.get("conversation") or "", "around": "15:10"})
            failed += say(TRIP in json.dumps(opened, ensure_ascii=False), "その id で中身が開ける")
            old = next((r for r in got if r["day"] == "2026-11-02"), {})
            failed += say(bool(old) and "conversation" not in old and old["text"] == OLD, "正本の無い古い日は、id を付けず文だけ")
            some = tools.call("search_meaning", dict(ask, **{"from": "2026-12-21", "to": "2026-12-21"}))
            failed += say([r["day"] for r in some.get("plaud_recordings") or []] == ["2026-12-21"], "日でしぼれる")
            failed += say("17:00〜18:15" in some.get("not_recorded", "") and "09:55" not in some["not_recorded"]
                          and "11:00" not in some["not_recorded"] and "13:00" not in some["not_recorded"],
                          "録れていない時間だけを一言（録れていた・文がある時間は言わない）")
            failed += say("not_recorded" in tools.call("list_conversations", {"day": "2026-12-21"}), "1 日の一覧でも言う")
            quiet = [tools.call("search_text", {"query": "見本", "from": "2026-12-20", "to": "2026-12-21"}), tools.call("search_text", {"query": "見本"}),
                     tools.call("search_text", {"query": "見本", "from": "2026-12-20", "to": "2026-12-20"})]
            failed += say(all("not_recorded" not in q for q in quiet), "何日もの問い・日の無い問い・抜けの無い日では言わない")
            lifelog_mcp.INCLUDE_WORK = False
            try:
                failed += say("plaud_recordings" not in tools.call("search_meaning", ask), "職場を外す聞き方では、PLAUD を出さない")
            finally:
                lifelog_mcp.INCLUDE_WORK = True
        finally:
            lifelog_mcp.Tools._mother = real
    return failed


def run_all() -> int:
    failed = check()
    print(f"v92checks_plaudmeaning: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
