"""1 日のページ（アプリの「記録」と「日記」。s87。2026-12-31）。

- GET /daypage?day=YYYY-MM-DD（features の "daypage"）← 母艦の digests/daypage/YYYY-MM-DD.json（母艦の scripts/Build-DayPages.py が作る）。
  見出し・まとめ・出来事・滞在（場所と座標）・歩数・睡眠・天気。日の数の限りは無い（/timeline は直近 14 日だけ）。
  無い・読めない・形が違うときは {"available": false, "reason"}。おかしな行は落とす。
- GET /daypage/index ← digests/daypage/index.json。日 → 見出し（新しい日から）。日付の一覧に使う。
中身（場所の名前・座標・まとめの文）は記録（log.txt）に書かない。
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

FOLDER = Path("digests") / "daypage"
GETS = ("/daypage", "/daypage/index")
FEATURES = ["daypage"]

DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
KINDS = ("home", "work")
EVENTS_MAX = 40
STAYS_MAX = 60
INDEX_MAX = 4000


def _day(value) -> str | None:
    if not isinstance(value, str) or not DAY.fullmatch(value):
        return None
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return None
    return value


def _text(value, n: int) -> str | None:
    text = " ".join(value.split())[:n] if isinstance(value, str) else ""
    return text or None


def _number(value, low: float, high: float) -> float | None:
    """数（true・NaN・範囲の外は None）"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        return None
    return value


def _count(value, high: int) -> int | None:
    n = _number(value, 0, high)
    return int(n) if n is not None else None


def _clock(value) -> str | None:
    return value if isinstance(value, str) and CLOCK.fullmatch(value) else None


def _load(path: Path) -> tuple[dict | None, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None, "母艦のこの日のまとめがまだありません"
    except (OSError, ValueError) as error:
        return None, f"母艦の 1 日のまとめを読めませんでした: {type(error).__name__}"
    if not isinstance(data, dict):
        return None, "母艦の 1 日のまとめの形が違います"
    return data, ""


def read_day(base: Path, day: str | None) -> dict:
    if _day(day) is None:
        return {"available": False, "reason": "日付は YYYY-MM-DD です"}
    data, why = _load(base / FOLDER / f"{day}.json")
    if data is None:
        return {"available": False, "reason": why}
    if data.get("day") != day:
        return {"available": False, "reason": "母艦の 1 日のまとめの日付が違います"}
    events = []
    for x in data.get("events") if isinstance(data.get("events"), list) else []:
        if not isinstance(x, dict) or _clock(x.get("time")) is None or _text(x.get("text"), 400) is None:
            continue
        events.append({"time": x["time"], "end": _clock(x.get("end")), "text": _text(x["text"], 400)})
    stays = []
    for x in data.get("stays") if isinstance(data.get("stays"), list) else []:
        if not isinstance(x, dict) or _clock(x.get("start")) is None or _clock(x.get("end")) is None:
            continue
        lat, lon = _number(x.get("lat"), -90, 90), _number(x.get("lon"), -180, 180)
        if lat is None or lon is None:
            continue
        stays.append({"start": x["start"], "end": x["end"], "lat": lat, "lon": lon, "name": _text(x.get("name"), 40),
                      "kind": x.get("kind") if x.get("kind") in KINDS else None})
    return {"available": True, "version": 1, "day": day, "headline": _text(data.get("headline"), 40),
            "weather": _text(data.get("weather"), 40), "summary": _text(data.get("summary"), 1500),
            "events": events[:EVENTS_MAX], "stays": stays[:STAYS_MAX],
            "distance_km": _number(data.get("distance_km"), 0, 40_000),
            "steps": _count(data.get("steps"), 500_000), "sleep_min": _count(data.get("sleep_min"), 24 * 60)}


def read_index(base: Path) -> dict:
    data, why = _load(base / FOLDER / "index.json")
    if data is None:
        return {"available": False, "reason": why}
    days = []
    for x in data.get("days") if isinstance(data.get("days"), list) else []:
        if isinstance(x, dict) and _day(x.get("day")) and _text(x.get("headline"), 40):
            days.append({"day": x["day"], "headline": _text(x["headline"], 40)})
    return {"available": True, "version": 1, "days": days[:INDEX_MAX]}


def http_get(handler, base: Path) -> None:
    url = urlparse(handler.path)
    if url.path == "/daypage/index":
        handler.send_json(200, read_index(base))
        return
    day = (parse_qs(url.query).get("day") or [None])[0]
    if _day(day) is None:
        handler.send_json(400, {"error": "day は YYYY-MM-DD です"})
        return
    handler.send_json(200, read_day(base, day))
