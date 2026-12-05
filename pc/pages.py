"""人・話題の糸・場所・決めごとのページ（2026-11-15。強化案 53・54・55・61。番号は D:\\Lifelog\\docs\\system-proposal-2026-11-13.md の「追記 3」）。

母艦の scripts が作る state を確かめて返す（どれも名前と文を含む非公開のフィード。形は母艦の Check-AppFeeds.py と同じ）:
- GET /people-pages（features の "peoplepages"）← state/people_for_app.json  人のページ（直近 60 日に話した・LINE した人。53）
  {"version":1,"generated_at","items":[{"id","name"(≤20),"group"(≤10),"aliases":[≤20](≤10),
    "last_talk":{"day","summary"(≤120),"source":"app"|"line"}|null,"last_line":day|null,"line_7d","line_30d","talks_30d",
    "topics":[{"text"(≤60),"day"|null}](≤5),"promises":[{"text"(≤80),"by":"me"|"them","day"|null,"source"}](≤8),
    "likes":[≤60](≤6),"next_line"(≤100),"next_why"(≤80),"upcoming":{"day","time","title"(≤40)}|null,"updated":day}](≤120)}
  s55（2026-12-05）: 人物ノートを正本に一本化。項目に省ける "note" が付く（届いたときだけ返す。前の写しには無い）:
    "note":{"name"(≤40),"sections":[{"title"(≤60),"auto":bool,"lines":[文(≤300。頭の空白は残す)](≤40)}](≤20)}
  auto は機械が書き直す箱（本人が中を直しても消える）。行は markdown の 1 行（"- "・"  - "・"### "・"| a | b |"）。
  最近話していない人（数が 0・last_talk が null）も届くので、人数の上限を 60 から 120 にした。
- POST /people-pages/memo（features の "personmemo"。s55）{"id"(≤80), "name"(≤80), "text"(1〜500 字)} → 母艦の
  inbox/person_memo/<UTC の yyyymmddTHHMMSS>-<16進 6 字>.json に {"id","name","text","at"(+09:00)} を 1 つ置く
  （ノートに書き足すのは母艦）。制御文字は改行のほかは断る（400）。母艦のフォルダが無ければ書かずに 503。
- GET /threads（"threads"）← state/threads_for_app.json  話題の糸（何日もまたぐ同じ話。54）
  {"items":[{"id","title"(≤40),"kind":"work"|"private","status":"open"|"settled","decided":[{"text"(≤100),"day"|null}](≤8),
    "open":[…](≤8),"next"(≤100),"days":[day](≤30),"last_day":day,"source":"machine"|"claude"}](≤40)}
- GET /place-pages（"placepages"）← state/places_for_app.json  場所のページ（55）
  {"items":[{"id","name"(≤40),"sure":bool,"visit_days","visits","last_day","spent":int|null,"with":[≤20](≤6),
    "recent":[{"day","time"("HH:MM–HH:MM"),"amount":int|null,"with":[≤20](≤4),"talk"(≤100)}](≤20)}](≤80)}
  s57（2026-12-05）: 場所のノート・案件のノートも正本に一本化。/place-pages の項目と、/threads の仕事の糸（案件のノートから
    来たもの）に、人のページと同じ形の省ける "note" が付く（read_note で確かめる・届いたときだけ返す・前の写しには無い）。
- GET /decisions（"decisions"）← state/decisions_for_app.json  決めごと（DECISIONS.md の Open。61）
  {"items":[{"id","title"(≤60),"deadline":day|null,"default"(≤120),"options":[{"n","label"(≤60),"detail"(≤120),"is_default"}](≤8),
    "background"(≤300),"opened":day|null}](≤30)}
- POST /decisions/answer（"decisions"）{"id", "choice": 0〜20（0 はデフォルト）, "day"} → 今の決めごとの写しで id と選択肢を
  確かめ、母艦の inbox/decision_answers.jsonl に {"id","title","choice","label","day","at"} を 1 行（帳面に書くのは母艦の
  Build-Decisions.py。選んだものの文は写しから作り、アプリの送った文は使わない）。写しに無い id・選択肢は 409。
- GET /summaries（"summaries"。s60・2026-12-05）← state/summaries_for_app.json  月・年のまとめと会った記録（母艦の
  Build-SummariesForApp.py が digests/monthly・digests/yearly の md と state/met_ledger.json から作る）
  {"version":1,"generated_at","months":[{"month":"YYYY-MM","title"(≤60),"sections":[{"title"(≤60),"lines":[文(≤300)](≤80)}](≤20)}](≤24),
    "years":[{"year":"YYYY",…同じ形}](≤5),
    "met":{"recent":[{"day","person"(≤20),"kind":"会った"|"通話・オンライン","where"(≤40),"what"(≤80),"talk"(≤80),"sure":bool}](≤60),
           "by_month":[{"month","met_days","online_days","people":[≤20](≤20)}](≤24)}}
  行は md の 1 行のまま（"- "・"### "・"| a | b |"）。新しい順に並べ直して返す。
読むだけ（POST は 1 行足すだけ）。型・長さ・形を確かめ、おかしな行は落とす。無い・読めないときは {"available": false, "reason": …}。
中身（名前・題・選んだもの）は記録（log.txt）に書かない。
"""

from __future__ import annotations

import datetime
import json
import os
import re
import secrets
import threading
import unicodedata
from pathlib import Path

import appfeeds as A

PEOPLE = Path("state") / "people_for_app.json"
THREADS = Path("state") / "threads_for_app.json"
PLACES = Path("state") / "places_for_app.json"
DECISIONS = Path("state") / "decisions_for_app.json"
ANSWERS = Path("inbox") / "decision_answers.jsonl"
SUMMARIES = Path("state") / "summaries_for_app.json"
FEATURES = ("peoplepages", "threads", "placepages", "decisions", "summaries")
PEOPLE_LIMIT = 120
# s55: 人物ノートそのもの（"note"）と、アプリから足すメモ（POST /people-pages/memo）
NOTE_NAME = 40
NOTE_SECTIONS = 20
NOTE_TITLE = 60
NOTE_LINES = 40
NOTE_LINE = 300
MEMO_INBOX = Path("inbox") / "person_memo"
MEMO_FEATURE = "personmemo"
MEMO_KEY_MAX = 80
MEMO_TEXT_MAX = 500
JST = datetime.timezone(datetime.timedelta(hours=9))
THREAD_LIMIT = 40
PLACE_LIMIT = 80
DECISION_LIMIT = 30
CHOICE_MAX = 20
PROMISE_SOURCES = ("line", "talk", "task", "todo")
SPAN = re.compile(r"\d{2}:\d{2}–\d{2}:\d{2}")
HM = re.compile(r"\d{1,2}:\d{2}")


def _rows(value, limit: int) -> list[dict]:
    return [x for x in (value if isinstance(value, list) else [])[:limit * 4] if isinstance(x, dict)]


def _bool(value) -> bool:
    return value is True


def _yen(value) -> int | None:
    return A._int(value, 0, 100_000_000)


def _dated(value, n: int, limit: int) -> list[dict]:
    out = []
    for x in _rows(value, limit):
        text = A._text(x.get("text"), n)
        if text:
            out.append({"text": text, "day": A._day(x.get("day"))})
        if len(out) >= limit:
            break
    return out


def _head(data: dict, items: list) -> dict:
    return {"available": True, "version": A._version(data), "generated_at": A._iso(data.get("generated_at")), "items": items}


# MARK: - 人のページ（53）

def _note_line(value) -> str:
    """ノートの 1 行。改行・タブなどの制御文字は空白にし、右の空白を除く（頭の空白は字下げなので残す）"""
    if not isinstance(value, str):
        return ""
    text = "".join(" " if unicodedata.category(c) == "Cc" else c for c in value).rstrip()
    return text[:NOTE_LINE] if text.strip() else ""


def read_note(value) -> dict | None:
    """s55: 人物ノート（"note"）。s57 から場所のノート・案件のノートにも使う。題の無い節・文でない行は落とす。節が 1 つも無ければ None"""
    if not isinstance(value, dict):
        return None
    sections = []
    for s in _rows(value.get("sections"), NOTE_SECTIONS):
        title = A._text(s.get("title"), NOTE_TITLE)
        if not title:
            continue
        lines = []
        for raw in (s.get("lines") if isinstance(s.get("lines"), list) else [])[:NOTE_LINES * 4]:
            line = _note_line(raw)
            if line:
                lines.append(line)
            if len(lines) >= NOTE_LINES:
                break
        sections.append({"title": title, "auto": _bool(s.get("auto")), "lines": lines})
        if len(sections) >= NOTE_SECTIONS:
            break
    if not sections:
        return None
    return {"name": A._text(value.get("name"), NOTE_NAME), "sections": sections}


def read_people_pages(base: Path) -> dict:
    data, failure = A._load(base, PEOPLE, "人のページ")
    if failure or data is None or not isinstance(data.get("items"), list):
        return failure or {"available": False, "reason": "母艦の人のページの形が違います"}
    items, seen = [], set()
    for x in _rows(data["items"], PEOPLE_LIMIT):
        pid, name = A._id(x.get("id")), A._text(x.get("name"), 20)
        if pid is None or pid in seen or not name:
            continue
        last = x.get("last_talk")
        last_talk = None
        if isinstance(last, dict) and A._day(last.get("day")) and last.get("source") in ("app", "line") \
                and A._text(last.get("summary"), 120):
            last_talk = {"day": last["day"], "summary": A._text(last["summary"], 120), "source": last["source"]}
        promises = []
        for p in _rows(x.get("promises"), 8):
            text = A._text(p.get("text"), 80)
            if text and p.get("by") in ("me", "them") and p.get("source") in PROMISE_SOURCES:
                promises.append({"text": text, "by": p["by"], "day": A._day(p.get("day")), "source": p["source"]})
            if len(promises) >= 8:
                break
        up = x.get("upcoming")
        upcoming = None
        if isinstance(up, dict) and A._day(up.get("day")) and A._text(up.get("title"), 40):
            time = up.get("time") if isinstance(up.get("time"), str) and HM.fullmatch(up["time"]) else ""
            upcoming = {"day": up["day"], "time": time, "title": A._text(up["title"], 40)}
        seen.add(pid)
        item = {"id": pid, "name": name, "group": A._text(x.get("group"), 10),
                "aliases": A._strings(x.get("aliases"), 20, 10), "last_talk": last_talk,
                "last_line": A._day(x.get("last_line")),
                "line_7d": A._int(x.get("line_7d"), 0, 1_000_000) or 0,
                "line_30d": A._int(x.get("line_30d"), 0, 1_000_000) or 0,
                "talks_30d": A._int(x.get("talks_30d"), 0, 1_000_000) or 0,
                "topics": _dated(x.get("topics"), 60, 5), "promises": promises,
                "likes": A._strings(x.get("likes"), 60, 6), "next_line": A._text(x.get("next_line"), 100),
                "next_why": A._text(x.get("next_why"), 80), "upcoming": upcoming, "updated": A._day(x.get("updated"))}
        note = read_note(x.get("note"))
        if note is not None:  # s55: 届いたときだけ（前の形のままの写しは、行の形を変えない）
            item["note"] = note
        items.append(item)
        if len(items) >= PEOPLE_LIMIT:
            break
    return _head(data, items)


# MARK: - 話題の糸（54）

def read_threads(base: Path) -> dict:
    data, failure = A._load(base, THREADS, "話題の糸")
    if failure or data is None or not isinstance(data.get("items"), list):
        return failure or {"available": False, "reason": "母艦の話題の糸の形が違います"}
    items, seen = [], set()
    for x in _rows(data["items"], THREAD_LIMIT):
        tid, title = A._id(x.get("id")), A._text(x.get("title"), 40)
        days = []
        for d in (x.get("days") if isinstance(x.get("days"), list) else [])[:120]:
            if A._day(d) and d not in days:
                days.append(d)
        days = sorted(days, reverse=True)[:30]
        if tid is None or tid in seen or not title or x.get("kind") not in ("work", "private") \
                or x.get("status") not in ("open", "settled") or not days:
            continue
        seen.add(tid)
        items.append({"id": tid, "title": title, "kind": x["kind"], "status": x["status"],
                      "decided": _dated(x.get("decided"), 100, 8), "open": _dated(x.get("open"), 100, 8),
                      "next": A._text(x.get("next"), 100), "days": days, "last_day": days[0],
                      "source": x.get("source") if x.get("source") in ("machine", "claude") else "machine"})
        note = read_note(x.get("note"))
        if note is not None:  # s57: 案件のノート（届いたときだけ）
            items[-1]["note"] = note
        if len(items) >= THREAD_LIMIT:
            break
    items.sort(key=lambda t: t["last_day"], reverse=True)
    return _head(data, items)


# MARK: - 場所のページ（55）

def read_place_pages(base: Path) -> dict:
    data, failure = A._load(base, PLACES, "場所のページ")
    if failure or data is None or not isinstance(data.get("items"), list):
        return failure or {"available": False, "reason": "母艦の場所のページの形が違います"}
    items, seen = [], set()
    for x in _rows(data["items"], PLACE_LIMIT):
        pid, name, last = A._id(x.get("id")), A._text(x.get("name"), 40), A._day(x.get("last_day"))
        days, visits = A._int(x.get("visit_days"), 0, 100_000), A._int(x.get("visits"), 0, 100_000)
        if pid is None or pid in seen or not name or last is None or days is None or visits is None:
            continue
        recent = []
        for r in _rows(x.get("recent"), 20):
            span = r.get("time") if isinstance(r.get("time"), str) and SPAN.fullmatch(r["time"]) else None
            if A._day(r.get("day")) is None or span is None:
                continue
            recent.append({"day": r["day"], "time": span, "amount": _yen(r.get("amount")),
                           "with": A._strings(r.get("with"), 20, 4), "talk": A._text(r.get("talk"), 100)})
            if len(recent) >= 20:
                break
        seen.add(pid)
        items.append({"id": pid, "name": name, "sure": _bool(x.get("sure")), "visit_days": days, "visits": visits,
                      "last_day": last, "spent": _yen(x.get("spent")), "with": A._strings(x.get("with"), 20, 6),
                      "recent": recent})
        note = read_note(x.get("note"))
        if note is not None:  # s57: 場所のノート（届いたときだけ）
            items[-1]["note"] = note
        if len(items) >= PLACE_LIMIT:
            break
    items.sort(key=lambda p: (p["last_day"], p["visit_days"]), reverse=True)
    return _head(data, items)


# MARK: - 決めごと（61）

def read_decisions(base: Path) -> dict:
    data, failure = A._load(base, DECISIONS, "決めごと")
    if failure or data is None or not isinstance(data.get("items"), list):
        return failure or {"available": False, "reason": "母艦の決めごとの形が違います"}
    items, seen = [], set()
    for x in _rows(data["items"], DECISION_LIMIT):
        did, title = A._id(x.get("id")), A._text(x.get("title"), 60)
        if did is None or did in seen or not title:
            continue
        options, numbers = [], set()
        for o in _rows(x.get("options"), 8):
            n, label = A._int(o.get("n"), 1, CHOICE_MAX), A._text(o.get("label"), 60)
            if n is None or n in numbers or not label:
                continue
            numbers.add(n)
            options.append({"n": n, "label": label, "detail": A._text(o.get("detail"), 120), "is_default": _bool(o.get("is_default"))})
            if len(options) >= 8:
                break
        default = A._text(x.get("default"), 120)
        if not options and not default:
            continue  # 選べるものが無い
        seen.add(did)
        items.append({"id": did, "title": title, "deadline": A._day(x.get("deadline")), "default": default,
                      "options": options, "background": A._text(x.get("background"), 300), "opened": A._day(x.get("opened"))})
        if len(items) >= DECISION_LIMIT:
            break
    items.sort(key=lambda d: (d["deadline"] is None, d["deadline"] or ""))
    return _head(data, items)


class Conflict(ValueError):
    """写しに無い id・選択肢（アプリの写しが古い）"""


def parse_decision_answer(data: bytes, base: Path) -> dict:
    """POST /decisions/answer の中身。おかしければ ValueError、写しに無ければ Conflict"""
    body = A._json_body(data)
    if A._id(body.get("id")) is None:
        raise ValueError("id は英数字と _ . : - で 64 文字までです")
    choice = A._int(body.get("choice"), 0, CHOICE_MAX)
    if choice is None:
        raise ValueError(f"choice は 0〜{CHOICE_MAX} の整数です（0 はデフォルト）")
    if A._day(body.get("day")) is None:
        raise ValueError("day は YYYY-MM-DD です")
    feed = read_decisions(base)
    item = next((d for d in feed.get("items") or [] if d["id"] == body["id"]), None) if feed.get("available") else None
    if item is None:
        raise Conflict("その決めごとは、もう帳面にありません（読み直してください）")
    if choice == 0:
        label = item["default"]
    else:
        label = next((o["label"] for o in item["options"] if o["n"] == choice), "")
    if not label:
        raise Conflict("その選択肢は、いまの帳面にありません（読み直してください）")
    return {"id": item["id"], "title": item["title"], "choice": choice, "label": label, "day": body["day"]}


def http_post_decision(handler, base: Path, data: bytes, log) -> None:
    try:
        row = parse_decision_answer(data, base)
    except Conflict as error:
        handler.send_json(409, {"error": str(error)})
        return
    except ValueError as error:
        handler.send_json(400, {"error": str(error)})
        return
    row["at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        A.append_inbox(base, ANSWERS, row)
    except OSError as error:
        log(f"決めごとの答えを母艦に置けませんでした: {type(error).__name__}")
        handler.send_json(503, {"error": "母艦に置けませんでした"})
        return
    # 題・選んだものは書かない
    log(f"{handler.client_address[0]} から決めごとの答えを母艦へ: 1 件")
    handler.send_json(200, {"ok": True, "label": row["label"]})


# MARK: - 人物ノートに足すメモ（s55）

_memo_lock = threading.Lock()


def memo_features(base: Path | None) -> list[str]:
    """母艦のフォルダがあるときだけ "personmemo"（無ければアプリはメモの欄を出さない）"""
    try:
        return [MEMO_FEATURE] if base is not None and Path(base).is_dir() else []
    except OSError:
        return []


def _no_control(text: str, newline: bool) -> bool:
    return all(unicodedata.category(c) != "Cc" or (newline and c == "\n") for c in text)


def parse_person_memo(data: bytes) -> dict:
    """POST /people-pages/memo の中身。おかしければ ValueError。返すのは {"id","name","text"}"""
    body = A._json_body(data)
    out = {}
    for key, label in (("id", "id"), ("name", "name")):
        value = body.get(key)
        value = value.strip() if isinstance(value, str) else ""
        if not value or len(value) > MEMO_KEY_MAX or not _no_control(value, newline=False):
            raise ValueError(f"{label} は 1〜{MEMO_KEY_MAX} 文字の文です（制御文字は使えません）")
        out[key] = value
    text = body.get("text")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip() if isinstance(text, str) else ""
    if not text:
        raise ValueError("メモが空です")
    if len(text) > MEMO_TEXT_MAX:
        raise ValueError(f"メモは {MEMO_TEXT_MAX} 文字までです")
    if not _no_control(text, newline=True):
        raise ValueError("メモに使えない文字（改行のほかの制御文字）があります")
    out["text"] = text
    return out


def write_person_memo(base: Path, memo: dict, now: datetime.datetime | None = None) -> Path:
    """母艦の inbox/person_memo/ に 1 つ置く（一時ファイルに書いてから入れ替える）。母艦のフォルダが無ければ OSError"""
    if not Path(base).is_dir():
        raise FileNotFoundError("母艦のフォルダがありません")
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    if moment.tzinfo is None:
        moment = moment.astimezone()
    stamp = moment.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S")
    row = {"id": memo["id"], "name": memo["name"], "text": memo["text"],
           "at": moment.astimezone(JST).isoformat(timespec="seconds")}
    folder = Path(base) / MEMO_INBOX
    with _memo_lock:
        folder.mkdir(parents=True, exist_ok=True)
        for _ in range(20):
            final = folder / f"{stamp}-{secrets.token_hex(3)}.json"
            if not final.exists():
                break
        else:
            raise FileExistsError("同じ名前のファイルがあります")
        tmp = folder / f".{final.name}.{os.getpid()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(row, ensure_ascii=False))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, final)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
    return final


def http_post_person_memo(handler, base: Path | None, data: bytes, log) -> None:
    try:
        memo = parse_person_memo(data)
    except ValueError as error:
        handler.send_json(400, {"error": str(error)})
        return
    if base is None or not Path(base).is_dir():
        log("人のメモを母艦に置けませんでした: 母艦のフォルダがありません")
        handler.send_json(503, {"error": "母艦のフォルダが見つからないので置けませんでした"})
        return
    try:
        write_person_memo(base, memo)
    except OSError as error:
        log(f"人のメモを母艦に置けませんでした: {type(error).__name__}")
        handler.send_json(503, {"error": "母艦に置けませんでした"})
        return
    # 名前・メモの中身は書かない（長さだけ）
    log(f"{handler.client_address[0]} から人のメモを母艦へ: 1 件（{len(memo['text'])} 文字）")
    handler.send_json(200, {"ok": True})


# MARK: - 月・年のまとめと会った記録（s60）

SUM_MONTHS = 24
SUM_YEARS = 5
SUM_SECTIONS = 20
SUM_LINES = 80
SUM_TITLE = 60
MET_RECENT = 60
MET_PEOPLE = 20
MET_KINDS = ("会った", "通話・オンライン")
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
YEAR = re.compile(r"\d{4}")


def _sum_sections(value) -> list[dict]:
    out = []
    for s in _rows(value, SUM_SECTIONS):
        title = A._text(s.get("title"), SUM_TITLE)
        if not title:
            continue
        lines = []
        for raw in (s.get("lines") if isinstance(s.get("lines"), list) else [])[:SUM_LINES * 4]:
            line = _note_line(raw)
            if line:
                lines.append(line)
            if len(lines) >= SUM_LINES:
                break
        if lines:
            out.append({"title": title, "lines": lines})
        if len(out) >= SUM_SECTIONS:
            break
    return out


def _sum_list(value, key: str, pattern: re.Pattern, limit: int) -> list[dict]:
    out, seen = [], set()
    for x in _rows(value, limit):
        k = x.get(key)
        if not isinstance(k, str) or not pattern.fullmatch(k) or k in seen:
            continue
        sections = _sum_sections(x.get("sections"))
        if not sections:
            continue
        seen.add(k)
        out.append({key: k, "title": A._text(x.get("title"), SUM_TITLE), "sections": sections})
        if len(out) >= limit:
            break
    out.sort(key=lambda m: m[key], reverse=True)
    return out


def _met(value) -> dict:
    value = value if isinstance(value, dict) else {}
    recent = []
    for r in _rows(value.get("recent"), MET_RECENT):
        day, person = A._day(r.get("day")), A._text(r.get("person"), 20)
        if day is None or not person or r.get("kind") not in MET_KINDS:
            continue
        recent.append({"day": day, "person": person, "kind": r["kind"], "where": A._text(r.get("where"), 40),
                       "what": A._text(r.get("what"), 80), "talk": A._text(r.get("talk"), 80), "sure": _bool(r.get("sure"))})
        if len(recent) >= MET_RECENT:
            break
    recent.sort(key=lambda r: r["day"], reverse=True)  # 同じ日の中の並びは母艦のまま
    by_month, seen = [], set()
    for m in _rows(value.get("by_month"), SUM_MONTHS):
        month = m.get("month")
        met_days = A._int(m.get("met_days"), 0, 31)
        if not isinstance(month, str) or not MONTH.fullmatch(month) or month in seen or met_days is None:
            continue
        seen.add(month)
        by_month.append({"month": month, "met_days": met_days, "online_days": A._int(m.get("online_days"), 0, 31) or 0,
                         "people": A._strings(m.get("people"), 20, MET_PEOPLE)})
        if len(by_month) >= SUM_MONTHS:
            break
    by_month.sort(key=lambda m: m["month"], reverse=True)
    return {"recent": recent, "by_month": by_month}


def read_summaries(base: Path) -> dict:
    data, failure = A._load(base, SUMMARIES, "月・年のまとめ")
    if failure or data is None:
        return failure or {"available": False, "reason": "母艦の月・年のまとめの形が違います"}
    if not any(k in data for k in ("months", "years", "met")):
        return {"available": False, "reason": "母艦の月・年のまとめの形が違います"}
    return {"available": True, "version": A._version(data), "generated_at": A._iso(data.get("generated_at")),
            "months": _sum_list(data.get("months"), "month", MONTH, SUM_MONTHS),
            "years": _sum_list(data.get("years"), "year", YEAR, SUM_YEARS),
            "met": _met(data.get("met"))}


READERS = {"/people-pages": read_people_pages, "/threads": read_threads, "/place-pages": read_place_pages,
           "/decisions": read_decisions, "/summaries": read_summaries}
POSTS = {"/decisions/answer": http_post_decision, "/people-pages/memo": http_post_person_memo}
