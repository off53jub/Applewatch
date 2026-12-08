"""LifeLog PC: s68（2026-12-08。docs/s68-voice-cands.md）: 夜の「声 → 人」の影（s65night.py）が出した候補を、アプリに渡す口。

    GET /voice-cands?day=YYYY-MM-DD   （合言葉つき。features に "voicecands"）

HOME/s65voice/<日>.json を読むだけで、何も書かない（記録・edits・札は変えない）。本番の札（speakerID）は変えない。
候補のある行だけを返す。行の決め手は 録音の名前（audio）＋その中の位置（offset。小数 2 けた）。
記録（records）が読めれば、行の時刻（line_time。ISO 8601・UTC・ミリ秒）も添える（/speaker-check・/edits と同じ決め手）。
候補は上位 CAND_LIMIT まで・点つき。人を決めた行は、決めた人を 1 位にして "decided": true を付ける。
人の印は voices.label_of と同じ: "me"（自分）・"n:<番号>"（名前のある人。番号はアプリの speakerID）。
id は印から作ったアプリの speakerID（"me" はそのまま）。名前は返さない（アプリが自分の人の一覧で引く）。

返す形:
{"available": true, "day": "2026-12-07", "generated_at": "...", "version": 1,
 "lines": [{"audio": "20261207-073433-w.m4a", "offset": 45.51, "line_time": "2026-12-06T22:35:18.510Z",
            "decided": false, "cands": [{"person": "n:687", "id": "687", "score": 0.543}, ...]}]}
ファイルが無い日は {"available": true, "day": ..., "lines": []}（200）。日の形が違えば 400。
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

FEATURE = "voicecands"
GETS = ("/voice-cands",)
FOLDER = "s65voice"   # s65night.FOLDER と同じ（numpy を読み込まないよう、ここでは import しない）
CAND_LIMIT = 3
LINE_LIMIT = 5000     # 1 日の行の上限（12/7 は候補つき 672・決めた 325）
VERSION = 1
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
PERSON = re.compile(r"me|n:[^\s|]{1,64}")


def features() -> list[str]:
    return [FEATURE]


def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value \
        and value not in (float("inf"), float("-inf"))


def person_id(person: str) -> str:
    """印 → アプリの speakerID（"me" → "me"・"n:687" → "687"）"""
    return person if person == "me" else person[2:]


def _cands(row: dict) -> list[dict]:
    """行の候補（上位 CAND_LIMIT・点の高い順・同じ人は 1 つ）。決めた行は決めた人を 1 位に "decided": true"""
    seen, out = set(), []
    for c in row.get("cands") or []:
        if not isinstance(c, dict):
            continue
        p, s = c.get("person"), c.get("score")
        if not isinstance(p, str) or not PERSON.fullmatch(p) or not _num(s) or p in seen:
            continue
        seen.add(p)
        out.append({"person": p, "id": person_id(p), "score": round(float(s), 3)})
    out.sort(key=lambda c: -c["score"])
    decided = row.get("decided") is True and isinstance(row.get("person"), str) and PERSON.fullmatch(row["person"])
    if decided:
        p = row["person"]
        top = next((c for c in out if c["person"] == p), None)
        if top is None:  # 候補に無い（作りとしては起きない）ときは点なしで足さず、決めた印も付けない
            return out[:CAND_LIMIT]
        out.remove(top)
        top = dict(top, decided=True)
        out.insert(0, top)
    return out[:CAND_LIMIT]


def iso_ms(ms: int | float) -> str:
    """1970 年からのミリ秒 → "2026-11-07T06:58:25.123Z"（records.iso_ms・voices._iso と同じ書き方）"""
    moment = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(milliseconds=int(ms))
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{int(ms) % 1000:03d}Z"


def line_times(parsed: dict | None) -> dict[tuple[str, float], str]:
    """記録の行の (audio, offset 小数 2 けた) → 行の時刻（ISO 8601・UTC・ミリ秒。/speaker-check の line_time と同じ）。
    records.RecordStore.day の行の "time" は 1970 年からのミリ秒（文字なら、そのまま）"""
    out: dict[tuple[str, float], str] = {}
    for conv in (parsed or {}).get("conversations") or []:
        if not isinstance(conv, dict):
            continue
        for line in conv.get("lines") or []:
            if not isinstance(line, dict):
                continue
            audio, offset, when = line.get("audio"), line.get("offset"), line.get("time")
            if not isinstance(audio, str) or not audio or not _num(offset):
                continue
            if _num(when):
                text = iso_ms(when)
            elif isinstance(when, str) and when:
                text = when[:40]
            else:
                continue
            out.setdefault((audio, round(float(offset), 2)), text)
    return out


def read(home: Path, day: str, store=None) -> tuple[int, dict]:
    """(HTTP の番号, 中身)。読むだけ"""
    if not isinstance(day, str) or not DAY.fullmatch(day):
        return 400, {"error": "day は YYYY-MM-DD で"}
    empty = {"available": True, "day": day, "generated_at": "", "version": VERSION, "lines": []}
    path = Path(home) / FOLDER / f"{day}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 200, empty
    if not isinstance(data, dict) or not isinstance(data.get("lines"), list) or data.get("day") not in (None, day):
        return 200, empty
    times: dict[tuple[str, float], str] = {}
    if store is not None:
        try:
            times = line_times(store.day(day))
        except Exception:  # noqa: BLE001 — 時刻が添えられなくても候補は返す
            times = {}
    lines = []
    for row in data["lines"]:
        if len(lines) >= LINE_LIMIT:
            break
        if not isinstance(row, dict):
            continue
        audio, offset = row.get("audio"), row.get("offset")
        if not isinstance(audio, str) or not audio or not _num(offset):
            continue
        cands = _cands(row)
        if not cands:
            continue
        offset = round(float(offset), 2)
        item = {"audio": audio, "offset": offset, "decided": bool(cands[0].get("decided")), "cands": cands}
        when = times.get((audio, offset))
        if when:
            item["line_time"] = when
        lines.append(item)
    return 200, dict(empty, generated_at=str(data.get("generated_at") or "")[:40], lines=lines)


def http_get(handler, query: str, home: Path, store=None) -> None:
    """認証は呼ぶ側（lifelog_pc.py）が済ませてから"""
    from urllib.parse import parse_qs

    day = (parse_qs(query or "").get("day") or [""])[0]
    try:
        status, body = read(home, day, store)
    except Exception as error:  # noqa: BLE001
        status, body = 500, {"error": f"読めませんでした: {type(error).__name__}"}
    handler.send_json(status, body)
