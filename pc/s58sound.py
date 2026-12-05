"""LifeLog PC: s58（2026-12-05）テレビ・動画の声を、音の印だけで見つける（強化案 6・0 円の決まり）。

なぜ
----
行には音の印（"sound": 「音楽」「拍手・笑い」など）が付いている。家で、だれとも言い交わさずに
「音楽」「拍手・笑い」の印の行が長く続くところは、テレビ・動画の声のことが多い（仮説）。
s53 の夜の Opus の印（1 晩 1 日・定額の枠）は見る日が限られ、晩によっては動かないので、
言語モデルを使わない決まりで同じ受け口（GET /media-marks）に足す。

決まり（数はすべて仮。2026-12-05 に直近 7 日で数えた。PR の本文）
- 見る会話: 場所に「自宅」が入る会話だけ（職場・外は見ない）。会話ごと放送の印のものは見ない。
- 続き（run）: 文のある行を時刻の順に並べ、次のどれかで切る:
  「自分」の行・名前のある人の行・前の行から GAP 秒より空いた所。
  ＝ 続きの中には本人の言葉が無い（本人と言い交わしていない）。
- 印を付ける続き: 行が MIN_LINES 行以上・長さ MIN_SECONDS 秒以上で、
  「音楽」「拍手・笑い」の印の行（とすでに放送の印のある行）が SHARE 以上で、
  続きの声（人物N）の「本人と言い交わす度合い」（その日のその声の行のうち、前後 REPLY_WINDOW 秒に「自分」の行がある割合）
  の平均が PARTNER_MAX 以下。
  これが無いと、人どうしの会話（本人の声が人物N に割れている所）にも印が付く日があった（ある 1 日で 1,244 行）。
  Opus が放送とした続きは、この度合いがどれも 0.07 以下、その日の人の会話の続きは多くが 0.3〜0.5 だった。
- 印を付ける行: その続きの中の、まだ印が無く・「自分」でも名前のある人でもない行（人物N・名前なし。s53opus.markable と同じ）。
  ただし「自分」の行の直後 REPLY_SECONDS 秒以内の行は、本人への返事かもしれないので付けない。
- 種類: 「拍手・笑い」が多い続きは「テレビ」、それ以外は「放送」（アプリの 4 種のうち。見分けは仮）。
- GET /media-marks: s53（Opus）の印に、この決まりの印を足す（同じ行は Opus を残す）。id は s53 と同じ「日|行の時刻」。
  各行に "source"（"opus" か "rule"）を付ける（アプリは知らない項目を読み飛ばす）。
- 見るのは今日を入れて KEEP_DAYS 日。記録のファイルが変わらなければ前の答えを使う（ファイルの時刻と大きさで見る）。
- 止めるのは config.json の "s58_sound_marks": false（書かなければオン）。文・名前はどこにも書かない。
"""

from __future__ import annotations

import bisect
import datetime
import json
import re
import threading
from pathlib import Path

SWITCH = "s58_sound_marks"
SOUNDS = ("音楽", "拍手・笑い")
LAUGH = "拍手・笑い"
HOME_WORD = "自宅"
MIN_LINES = 10           # 仮
MIN_SECONDS = 45.0       # 仮
SHARE = 0.6              # 仮
GAP = 60.0               # 秒。これより空いたら別の続き（仮）
REPLY_SECONDS = 8.0      # 「自分」の行の直後のこれだけは付けない（仮）
REPLY_WINDOW = 15.0      # 「言い交わす度合い」で見る前後の秒（仮）
PARTNER_MAX = 0.1        # 続きの声の「言い交わす度合い」の平均がこれを越えたら付けない（仮）
KEEP_DAYS = 7
MAX_MARKS = 3000         # 1 日の上限（s53 と同じ。多すぎる答えは怪しいので出さない）
SELF = "me"
JST = datetime.timezone(datetime.timedelta(hours=9))
UNNAMED = re.compile(r"人物\d+")

_cache: dict = {}
_lock = threading.Lock()


def on(config: dict | None) -> bool:
    return (config or {}).get(SWITCH) is not False


def _when(text) -> float | None:
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def _named(line: dict) -> bool:
    name = str(line.get("speaker") or "").strip()
    return bool(name) and not UNNAMED.fullmatch(name)


def markable(line: dict) -> bool:
    """印を付けてよい行: まだ印が無く・自分でも名前のある人でもない（人物N か 名前なし）"""
    return line.get("media") is None and line.get("speakerID") != SELF and not _named(line)


def runs(conversation: dict) -> list[list[tuple[float, dict]]]:
    """会話の行を、「自分」・名前のある人・GAP 秒の空きで切った続き（それらの行は入れない）"""
    rows = []
    for ln in conversation.get("lines") or []:
        if isinstance(ln, dict) and str(ln.get("text") or "").strip():
            t = _when(ln.get("time"))
            if t is not None:
                rows.append((t, ln))
    rows.sort(key=lambda r: r[0])
    out: list[list[tuple[float, dict]]] = []
    cur: list[tuple[float, dict]] = []
    last_self = None
    prev = None
    for t, ln in rows:
        breaker = ln.get("speakerID") == SELF or (_named(ln) and ln.get("media") is None)
        if breaker or (prev is not None and t - prev > GAP):
            if cur:
                out.append(cur)
            cur = []
        if ln.get("speakerID") == SELF:
            last_self = t
        if not breaker:
            ln_reply = last_self is not None and 0 <= t - last_self <= REPLY_SECONDS
            cur.append((t, {**ln, "_reply": ln_reply}) if ln_reply else (t, ln))
        prev = t
    if cur:
        out.append(cur)
    return out


def partner_scores(data: dict) -> dict[str, float]:
    """人物N（speakerID）ごとの「本人と言い交わす度合い」: その日のその声の行のうち、前後 REPLY_WINDOW 秒に
    「自分」の行がある割合。本人の声が人物N に割れていても、本人の相手の声はここが高くなる"""
    me = sorted(t for c in (data or {}).get("conversations") or [] if isinstance(c, dict)
                for ln in c.get("lines") or [] if isinstance(ln, dict) and ln.get("speakerID") == SELF
                for t in [_when(ln.get("time"))] if t is not None)
    total: dict[str, int] = {}
    near: dict[str, int] = {}
    for c in (data or {}).get("conversations") or []:
        for ln in (c.get("lines") or []) if isinstance(c, dict) else []:
            sid = ln.get("speakerID") if isinstance(ln, dict) else None
            t = _when(ln.get("time")) if isinstance(ln, dict) else None
            if not isinstance(sid, str) or not sid or sid == SELF or t is None or ln.get("media") is not None:
                continue
            total[sid] = total.get(sid, 0) + 1
            i = bisect.bisect_left(me, t - REPLY_WINDOW)
            if i < len(me) and me[i] <= t + REPLY_WINDOW:
                near[sid] = near.get(sid, 0) + 1
    return {k: near.get(k, 0) / v for k, v in total.items()}


def judge_run(run: list[tuple[float, dict]], partners: dict[str, float] | None = None) -> str | None:
    """続きが印の条件を満たせば種類（"テレビ"・"放送"）。満たさなければ None"""
    if len(run) < MIN_LINES or run[-1][0] - run[0][0] < MIN_SECONDS:
        return None
    ids = [ln.get("speakerID") for _, ln in run if isinstance(ln.get("speakerID"), str) and ln.get("speakerID")]
    if ids and sum((partners or {}).get(i, 0.0) for i in ids) / len(ids) > PARTNER_MAX:
        return None  # 本人とよく言い交わす声が多い＝人の会話（本人の声が人物N に割れているときも）
    sound = [ln.get("sound") for _, ln in run]
    hits = sum(1 for (_, ln), s in zip(run, sound) if s in SOUNDS or ln.get("media") is not None)
    if hits / len(run) < SHARE:
        return None
    laugh = sum(1 for s in sound if s == LAUGH)
    music = sum(1 for s in sound if s == "音楽")
    return "テレビ" if laugh >= music else "放送"


def marks_for_day(data: dict) -> dict:
    """{"marks": [{"time", "kind"}], "runs": 印を付けた続きの数, "lines": 見た行の数}"""
    marks, seen, used, looked = [], set(), 0, 0
    partners = partner_scores(data or {})
    for c in (data or {}).get("conversations") or []:
        if not isinstance(c, dict) or c.get("media") or HOME_WORD not in str(c.get("place") or ""):
            continue
        for run in runs(c):
            looked += len(run)
            kind = judge_run(run, partners)
            if kind is None:
                continue
            used += 1
            for _, ln in run:
                t = ln.get("time")
                if ln.get("_reply") or not isinstance(t, str) or t in seen or not markable(ln):
                    continue
                seen.add(t)
                marks.append({"time": t, "kind": kind})
    if len(marks) > MAX_MARKS:
        marks = []
    return {"marks": marks, "runs": used, "lines": looked}


def day_marks(home: Path, day: str) -> list[dict]:
    """HOME/records/<日>.json の印（ファイルが変わらなければ前の答え）"""
    path = Path(home) / "records" / f"{day}.json"
    try:
        st = path.stat()
    except OSError:
        return []
    stamp = (st.st_mtime_ns, st.st_size)
    with _lock:
        got = _cache.get(str(path))
        if got and got[0] == stamp:
            return got[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    marks = marks_for_day(data if isinstance(data, dict) else {})["marks"]
    with _lock:
        _cache[str(path)] = (stamp, marks)
    return marks


def items(home: Path, today: datetime.date | None = None) -> list[dict]:
    today = today or datetime.datetime.now(JST).date()
    out = []
    for k in range(KEEP_DAYS):
        day = (today - datetime.timedelta(days=k)).isoformat()
        for m in day_marks(home, day):
            out.append({"id": f"{day}|{m['time']}", "day": day, "line_time": m["time"], "kind": m["kind"], "source": "rule"})
    return out


def merged_feed(home: Path | None, config: dict | None, today: datetime.date | None = None) -> dict:
    """GET /media-marks: s53（Opus）の印に、音の決まりの印を足したもの（同じ行は Opus を残す）"""
    import s53opus

    base = s53opus.feed(home, config, today)
    if home is None:
        return base
    # s61（2026-12-05）: 外出中に家の iPad が拾った行の印（s61away.py。種類「家の iPad（外出中）」・source "ipad_away"）
    away = _ipad_away(home, config, today)
    if not on(config) and not away:
        return base
    got = [dict(x, source="opus") for x in base.get("items") or []] if base.get("available") else []
    have = {x.get("id") for x in got}
    extra = []
    if on(config):
        try:
            extra = [x for x in items(home, today) if x["id"] not in have]
        except Exception:  # noqa: BLE001 — 決まりの印が読めなくても、Opus の印は出す
            extra = []
    have |={x["id"] for x in extra}
    return {"available": True, "items": got + extra + [x for x in away if x["id"] not in have]}


def _ipad_away(home: Path, config: dict | None, today: datetime.date | None) -> list[dict]:
    try:
        import s61away

        return s61away.items(home, today) if s61away.on(config) else []
    except Exception:  # noqa: BLE001 — 読めなくても、ほかの印は出す
        return []
