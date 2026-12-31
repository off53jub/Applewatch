"""1 日のページ（GET /daypage・/daypage/index。daypage.py。s87。2026-12-31）を確かめる。

    python pc/v94checks_daypage.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の母艦には触れない（一時フォルダ・作り物の名前と座標）。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import daypage  # noqa: E402
import mothership  # noqa: E402
from v6checks import say as _say  # noqa: E402

PAGE = {"version": 1, "day": "2026-01-02", "headline": "見本の公園へ", "headline_by": "claude", "weather": "晴れ・最高 9℃・最低 1℃",
        "summary": "見本の公園へ行った。", "steps": 6000, "sleep_min": 400, "distance_km": 3.2,
        "events": [{"time": "09:00", "end": "10:00", "text": "散歩した。"}, {"time": "9:00", "text": "時刻の形が違う"},
                   {"time": "11:00", "end": "だめ", "text": "終わりだけ違う"}, {"time": "12:00", "text": ""}, "行ではない"],
        "stays": [{"start": "09:00", "end": "10:00", "lat": 10.5, "lon": 20.5, "name": "見本公園", "kind": None},
                  {"start": "10:00", "end": "11:00", "lat": 100, "lon": 20.5, "name": "範囲の外"},
                  {"start": "11:00", "end": "12:00", "lat": True, "lon": 20.5},
                  {"start": "12:00", "end": "13:00", "lat": 10, "lon": 20, "name": "見本の職場", "kind": "work"},
                  {"start": "13:00", "end": "14:00", "lat": 10, "lon": 20, "kind": "知らない種類"}]}


def say(text: str, ok) -> int:
    return _say(bool(ok), text)


class Handler:
    def __init__(self, path: str):
        self.path, self.sent = path, None

    def send_json(self, status: int, body: dict) -> None:
        self.sent = (status, body)


def run_all() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as t:
        base = Path(t)
        failed += say("まだ無い日は available false", daypage.read_day(base, "2026-01-02")["available"] is False
                      and daypage.read_index(base)["available"] is False)
        folder = base / daypage.FOLDER
        folder.mkdir(parents=True)
        (folder / "2026-01-02.json").write_text(json.dumps(PAGE, ensure_ascii=False), encoding="utf-8")
        (folder / "2026-01-03.json").write_text(json.dumps(PAGE, ensure_ascii=False), encoding="utf-8")
        (folder / "2026-01-04.json").write_text("[1]", encoding="utf-8")
        (folder / "2026-01-05.json").write_text("{こわれた", encoding="utf-8")
        (folder / "index.json").write_text(json.dumps({"days": [{"day": "2026-01-02", "headline": "見本の公園へ"}, {"day": "x", "headline": "y"},
                                                                {"day": "2026-01-01"}]}, ensure_ascii=False), encoding="utf-8")
        got = daypage.read_day(base, "2026-01-02")
        failed += say("1 日のページを読む", got["available"] and got["headline"] == "見本の公園へ" and got["steps"] == 6000
                      and got["sleep_min"] == 400 and got["distance_km"] == 3.2 and got["weather"].startswith("晴れ"))
        failed += say("おかしな出来事は落とす", [(e["time"], e["end"]) for e in got["events"]] == [("09:00", "10:00"), ("11:00", None)])
        failed += say("おかしな滞在は落とす", [(s["start"], s["kind"]) for s in got["stays"]] == [("09:00", None), ("12:00", "work"), ("13:00", None)])
        failed += say("日付・形が違うものは available false",
                      all(daypage.read_day(base, d)["available"] is False for d in ("2026-01-03", "2026-01-04", "2026-01-05", "2026-02-30", None)))
        failed += say("フォルダの外を読ませない", daypage.read_day(base, "../index")["available"] is False)
        failed += say("日の一覧", daypage.read_index(base)["days"] == [{"day": "2026-01-02", "headline": "見本の公園へ"}])
        saved = mothership.home
        mothership.home = lambda config: base
        try:
            answers = {}
            for path in ("/daypage?day=2026-01-02", "/daypage/index", "/daypage?day=だめ", "/daypage"):
                h = Handler(path)
                mothership.http_get(h, {})
                answers[path] = h.sent
        finally:
            mothership.home = saved
        failed += say("GET の道", answers["/daypage?day=2026-01-02"][1]["available"] and answers["/daypage/index"][1]["available"]
                      and answers["/daypage?day=だめ"][0] == 400 and answers["/daypage"][0] == 400)
        failed += say("母艦の道の一覧に入っている", all(p in mothership.GETS for p in daypage.GETS))
    print(f"v94checks_daypage: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
