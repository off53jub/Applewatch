"""LifeLog PC: s53（2026-12-04）夜の Opus の点検。テレビ・動画の声の印と、約束の候補の絞り込み。

なぜ作ったか
------------
12/4 の測り（4 日分・Opus・定額の枠）で、2 つが効いた。
- テレビ・動画の声: 今の見分け（アプリの夜の見分け）が見逃した行が多い。12/3 は Opus だけが見つけた 651 行のうち
  428 行が「人物N」（60 種）に割られていた＝朝のテレビが人物N を増やしている（仮説）。抜き取り 10 行中 9 行は正しかった。
- 約束の候補: 会話から拾った約束 29 件のうち、Opus が 3 つの条件（主語が本人・相手や物が特定できる・本人が言った／頼まれた）を
  満たすと見たのは 8 件。コント動画のセリフ・ゲーム中の言葉・ほかの人の作業・済んだことを落とした。

やること（夜に 1 回・s29pc の night の 1 段）
- 昨日から BACK_DAYS 日の、まだ見ていない日を 1 晩 PER_NIGHT 日まで。1 日 1 回 Opus に聞く。
- テレビの印: Opus が「機械から出た声」とした範囲のうち、まだ印が無く・「自分」でも名前のある人でもない行（人物N・名前なし）だけ。
  GET /media-marks（7 日分）でアプリに渡す。アプリは今ある「放送の行にする」（元の名前は heardSpeaker に残る＝戻せる）で付ける。
- 約束: その日の約束の候補（HOME/promises/state.json）のうち、Opus が落とすとしたものを GET /promises-now から外す。
  台帳（state.json）は消さない。1 日のまとめの「やること」は LINE などからも来るので、ここでは触らない。
- 職場の会話は、アプリの「職場の会話も Claude で」（約束の設定の work）がオンのときだけ渡す。
- 「自分」の札が付いているのに声が違う行は、札を外してから渡す（notme の一覧。2026-12-26）。一覧の無い日は元の札のまま。
- 数だけを quality-daily の "s53_opus" に。文・名前はログに出さない（HOME/s53/<日>.json にだけ）。
- 止めるのは config.json の "s53_opus": false（夜の段も、2 つの受け口の効き目も止まる）。
  定額の枠が使えない晩は何もしない（API には回さない・次の晩にまた）。
"""

from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path

import notme
import s52companion

PURPOSE = "s53-opus"
FOLDER = "s53"
BACK_DAYS = 2
PER_NIGHT = 1
KEEP_DAYS = 7
BODY_CHARS = 140000
TODO_CONTEXT_CHARS = 12000
MAX_MARKS = 3000          # 1 日に渡す印の上限（多すぎる答えは怪しい）
SELF = "me"
JST = datetime.timezone(datetime.timedelta(hours=9))
UNNAMED = re.compile(r"人物\d+")
KINDS = {"テレビ": "テレビ", "動画": "動画", "配信": "動画", "ゲーム": "動画", "ラジオ": "ラジオ・音楽",
         "音楽": "ラジオ・音楽", "放送": "放送", "その他": "放送"}

SYSTEM = """あなたは個人のライフログの点検係です。録音の文字起こし（1 日分）を読み、2 つのことを JSON で答えます。
文字起こしは聞き違いが多いです。行の頭の L番号で行を指します。「自分」は持ち主本人です。

1 media: 人どうしの会話ではなく、テレビ・動画・配信・ラジオ・ゲーム・店内や駅の放送など「機械から出た声」だと思う行の範囲。
  本人や周りの人が画面を見ながら話した言葉は人の会話なので含めない。人の声が間に挟まるときは範囲を分ける。迷うものは入れない。
2 todos: 下に渡す「約束の候補」それぞれについて、3 つの条件を見る:
  主語が持ち主本人か / 対象（何を・だれに）が特定できるか / 持ち主本人が言った（または本人が頼まれた）ことか。
  3 つとも満たすものだけ keep=true。動画やゲームのセリフ、ほかの人の作業、もう済んだことの説明は keep=false。

答えは JSON だけ:
{"media":[{"from":"L1","to":"L9","kind":"テレビ|動画|配信|ラジオ|ゲーム|放送|音楽|その他","why":"短く"}],
 "todos":[{"id":"T1","subject_self":true,"specific":true,"own":true,"keep":true,"why":"短く"}]}"""


def folder(home: Path) -> Path:
    return Path(home) / FOLDER


def _read(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _time(text) -> str:
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(JST).strftime("%H:%M:%S")
    except (ValueError, TypeError):
        return "--:--:--"


def _who(line: dict) -> str:
    sid, name = line.get("speakerID"), str(line.get("speaker") or "")
    if sid == SELF:
        return "自分"
    return name or "?"


def markable(line: dict) -> bool:
    """印を付けてよい行: まだ印が無く・自分でも名前のある人でもない（人物N か 名前なし）"""
    if line.get("media") is not None or line.get("speakerID") == SELF or line.get("speaker_was"):
        return False   # speaker_was: 声が違うので「自分」を外して読んでいる行。アプリの札は「自分」のままなので、印は付けない
    name = str(line.get("speaker") or "").strip()
    return not name or bool(UNNAMED.fullmatch(name))


def promise_settings(home: Path) -> dict:
    body = _read(Path(home) / "promises" / "state.json", {}) or {}
    return body.get("settings") if isinstance(body.get("settings"), dict) else {}


def promises_of(home: Path, day: str) -> list[dict]:
    body = _read(Path(home) / "promises" / "state.json", {}) or {}
    return [p for p in body.get("items") or [] if isinstance(p, dict) and p.get("day") == day and isinstance(p.get("id"), str)]


def material(data: dict, work_ok: bool) -> dict:
    """{"ids": {L番号: 行}, "body": [文字起こしの行], "skipped_work": 会話の数}"""
    ids: dict[str, dict] = {}
    body: list[str] = []
    used, n, skipped = 0, 0, 0
    for c in data.get("conversations") or []:
        if not isinstance(c, dict):
            continue
        place = str(c.get("place") or "?")
        if not work_ok and "職場" in place:
            skipped += 1
            continue
        head = f"## 会話 {str(c.get('start') or '')[:16]} 場所: {place}"
        if used + len(head) > BODY_CHARS:
            break
        body.append(head)
        used += len(head) + 1
        full = False
        for ln in c.get("lines") or []:
            if not isinstance(ln, dict) or not str(ln.get("text") or "").strip():
                continue
            lid = f"L{n + 1}"
            row = f"{lid} {_time(ln.get('time'))} {_who(ln)}: {str(ln.get('text'))[:200]}"
            if used + len(row) + 1 > BODY_CHARS:
                full = True
                break
            n += 1
            ids[lid] = ln
            body.append(row)
            used += len(row) + 1
        if full:
            break
    return {"ids": ids, "body": body, "skipped_work": skipped}


def prompt_for(day: str, mat: dict, promises: list[dict], ctx: str) -> tuple[str, dict]:
    tokens = {}
    rows = []
    for k, p in enumerate(promises, start=1):
        t = f"T{k}"
        tokens[t] = p["id"]
        rows.append(f"{t} {p.get('what') or ''}（だれの: {p.get('who') or '?'}・元の言葉: 「{p.get('quote') or ''}」）")
    text = (f"# 日付 {day}\n\n{ctx[:TODO_CONTEXT_CHARS]}\n\n# 2 の約束の候補\n" + ("\n".join(rows) or "（なし）") +
            "\n\n# 文字起こし\n" + "\n".join(mat["body"]))
    return text, tokens


def marks_from(answer: dict, ids: dict) -> list[dict]:
    """答えの範囲を行に広げ、印を付けてよい行だけ {"time", "kind"} に"""
    order = list(ids)
    pos = {x: i for i, x in enumerate(order)}
    out, seen = [], set()
    for r in answer.get("media") or []:
        if not isinstance(r, dict):
            continue
        a, b = str(r.get("from") or ""), str(r.get("to") or r.get("from") or "")
        if a not in pos or b not in pos:
            continue
        kind = KINDS.get(str(r.get("kind") or ""), "放送")
        for i in range(min(pos[a], pos[b]), max(pos[a], pos[b]) + 1):
            line = ids[order[i]]
            t = line.get("time")
            if not isinstance(t, str) or t in seen or not markable(line):
                continue
            seen.add(t)
            out.append({"time": t, "kind": kind})
    return out if len(out) <= MAX_MARKS else []


def drops_from(answer: dict, tokens: dict) -> tuple[list[str], int]:
    """落とす約束の id と、答えのあった数"""
    drop, answered = [], 0
    for a in answer.get("todos") or []:
        if not isinstance(a, dict) or str(a.get("id")) not in tokens:
            continue
        answered += 1
        if a.get("keep") is False:
            drop.append(tokens[str(a["id"])])
    return drop, answered


def run_day(home: Path, base: Path | None, day: str, ask=s52companion.subscription_ask) -> dict:
    data = s52companion.load_day(home, day)
    if data is None:
        return {"status": "no_record"}
    # 声が本人と違う行の「自分」を外してから聞く（2026-12-26）。前は外さずに渡していて、ほかの人の話まで
    # 「本人が言った」と読まれていた。読んだ写しの上だけで、記録のファイルは変えない。一覧の無い日は今までどおり
    off = notme.off_times(home, day)
    relabeled = notme.apply(data, off)
    work_ok = promise_settings(home).get("work") is True
    mat = material(data, work_ok)
    if not mat["ids"]:
        return {"status": "no_lines", "skipped_work": mat["skipped_work"]}
    promises = [p for p in promises_of(home, day) if work_ok or not p.get("work")]
    text, tokens = prompt_for(day, mat, promises, s52companion.context(base, day))
    try:
        answer, model, equiv = ask(SYSTEM, text)
    except Exception as error:  # noqa: BLE001
        return {"status": "sub_failed", "why": type(error).__name__, "off_used": bool(off), "off_lines": relabeled}
    got = s52companion.parse(answer)
    marks = marks_from(got, mat["ids"])
    drop, answered = drops_from(got, tokens)
    return {"status": "ok", "marks": marks, "drop": drop, "promises": len(tokens), "answered": answered,
            "lines": len(mat["ids"]), "ranges": len(got.get("media") or []), "skipped_work": mat["skipped_work"],
            "off_used": bool(off), "off_lines": relabeled,
            "model": model, "equiv": round(float(equiv or 0), 3), "prompt_chars": len(text)}


def counts(result: dict) -> dict:
    """quality-daily に書く数だけ"""
    return {"status": result.get("status"), "lines": result.get("lines", 0), "marks": len(result.get("marks") or []),
            "promises": result.get("promises", 0), "dropped": len(result.get("drop") or []),
            "skipped_work": result.get("skipped_work", 0),
            "off_used": bool(result.get("off_used")), "off_lines": result.get("off_lines", 0)}


def nightly(home: Path, base: Path | None, today: datetime.date, config: dict, update_day=None,
            ask=s52companion.subscription_ask) -> dict:
    if (config or {}).get("s53_opus") is False:
        return {}
    done: dict = {}
    for k in range(1, BACK_DAYS + 1):
        if len([v for v in done.values() if v.get("status") in ("ok", "sub_failed")]) >= PER_NIGHT:
            break
        day = (today - datetime.timedelta(days=k)).isoformat()
        path = folder(home) / f"{day}.json"
        if (_read(path, {}) or {}).get("status") not in (None, "sub_failed", "no_record"):
            continue
        result = run_day(home, base, day, ask)
        result["day"] = day
        result["at"] = datetime.datetime.now(JST).isoformat(timespec="seconds")
        s52companion._write(path, result)
        done[day] = counts(result)
        if update_day is not None:
            try:
                update_day(home, day, {"s53_opus": done[day]})
            except OSError:
                pass
        if result.get("status") == "sub_failed":
            break
    _prune(home, today)
    return done


def _prune(home: Path, today: datetime.date) -> None:
    limit = (today - datetime.timedelta(days=KEEP_DAYS + BACK_DAYS + 1)).isoformat()
    for p in folder(home).glob("????-??-??.json"):
        if p.stem < limit:
            try:
                p.unlink()
            except OSError:
                pass


def _days(home: Path, today: datetime.date):
    limit = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    for p in sorted(folder(home).glob("????-??-??.json"), reverse=True):
        if p.stem < limit:
            continue
        body = _read(p, {}) or {}
        if body.get("status") == "ok":
            yield p.stem, body


def feed(home: Path | None, config: dict | None, today: datetime.date | None = None) -> dict:
    """GET /media-marks: {"available", "items": [{"id", "day", "line_time", "kind"}]}"""
    if home is None or (config or {}).get("s53_opus") is False:
        return {"available": False, "reason": "止めてあります" if home is not None else "まだ動いていません"}
    today = today or datetime.datetime.now(JST).date()
    items = []
    for day, body in _days(home, today):
        for m in body.get("marks") or []:
            if isinstance(m, dict) and isinstance(m.get("time"), str) and isinstance(m.get("kind"), str):
                items.append({"id": f"{day}|{m['time']}", "day": day, "line_time": m["time"], "kind": m["kind"]})
    return {"available": True, "items": items}


def dropped(home: Path | None, config: dict | None, today: datetime.date | None = None) -> set[str]:
    """GET /promises-now から外す約束の id"""
    if home is None or (config or {}).get("s53_opus") is False:
        return set()
    today = today or datetime.datetime.now(JST).date()
    return {x for _, body in _days(home, today) for x in body.get("drop") or [] if isinstance(x, str)}


def summary(done: dict) -> str:
    if not done:
        return "s53 Opus の点検: 見る日なし"
    return "s53 Opus の点検: " + "・".join(
        f"{d[5:]} {v.get('status')} テレビの印 {v.get('marks', 0)}・約束 {v.get('promises', 0)} のうち外す {v.get('dropped', 0)}"
        for d, v in sorted(done.items()))
