"""LifeLog PC（s63 / 案 32-19）: 会話を 1 つ返すとき、母艦が結んだ相手（支払い・写真・LINE・予定・場所・推された相手）を短く添える。

母艦（ふだん D:\\Lifelog）の次のファイルを**読むだけ**。何も書かない。
  digests/events/<日>.jsonl           出来事（talk の src は archive/lifelog-app/YYYY/MM/DD.md#HH:MM = 会話の始まりの時刻）
  digests/links/<日>.jsonl            繋がり（a・b は出来事の id。tier は 確か／たぶん。status が cut は本人が切ったもの＝使わない。
                                      "ai": false は、母艦が「AI に渡さない」と印を付けた行＝返さない。追記 33-9・2026-12-13）
  digests/links-cross/<日>.jsonl      日をまたぐ繋がり（ファイルの日は a の日）
  digests/episodes/<日>.json          guessed（名前のない会話の相手の推し。「たぶん」）

母艦の場所は、config.json の "links_home" → 環境変数 LIFELOG_LINKS_HOME → mothership.home（config.json の "lifelog_home"。無ければ D:\\Lifelog）の順。

職場の決まり（lifelog_mcp の「職場の会話は返さない」と同じ向き）:
  - 会話が「職場ではない」とはっきりしているとき（記録の work が False）だけ添える。職場・分からない会話には何も添えない
  - 会話の出来事が職場の出来事（work_meeting・work_digest）と結ばれている・場所が職場のとき・出来事の名前が職場と読めるときは、何も添えない
  - 添える側の出来事が work_meeting・work_digest・職場と読めるもの（支払いの「位置: 職場」など）なら、その 1 件は添えない
  - 迷うものは添えない
ファイルが無い・壊れている・合う会話が決まらないときは、何も添えない（今までどおりの答え。落ちない）。
しきい値（10 件・探す日の幅・職場の言葉）は仮。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import mothership

MAX_ITEMS = 10            # 1 つの会話に添える数の上限（仮）
CROSS_DAYS = 5            # 日をまたぐ繋がりを探す日の幅（前後。仮。実測の a_day と b_day の差は -4〜+1）
MERGE_SLACK = 60          # まとめられた会話（「N件・計M行」）の幅に入るとみなす秒（仮）
DAY_MAX_LINKS = 12        # 夜のまとめに足す確かな繋がりの数の上限（仮。1 本 約 60 字＝全部で約 1,000 トークンの見込み。仮）
DAY_TITLE_CHARS = 28      # 出来事の名前を切る字数（仮）
ATTACH_KINDS = ("payment", "photo", "line", "calendar", "stay")
WORK_KINDS = ("work_meeting", "work_digest")
# 職場と読める言葉（仮。当たりすぎても「添えない」ほうに倒れるだけ）
WORK_WORDS = ("職場", "本社", "オフィス", "客先", "常駐", "業務", "会議", "定例", "MTG", "ミーティング", "打ち合わせ", "打合せ",
              "UAT", "SBI", "案件", "社内")
TIER_ORDER = {"確か": 0, "たぶん": 1}
KIND_ORDER = {"payment": 0, "photo": 1, "line": 2, "calendar": 3, "stay": 4, "guessed": 5}
KIND_LABEL = {"payment": "支払い", "photo": "写真", "line": "LINE", "calendar": "予定", "stay": "場所", "guessed": "相手の推し"}
NOTE = ("母艦が結んだ相手。tier は 確か／たぶん（たぶんは当たらないことがある。本人が切ったものは出さない）。"
        "職場のものは添えない。")

_lock = threading.Lock()
_cache: dict[str, tuple[tuple, object]] = {}


def links_home(config: dict | None) -> Path:
    config = config or {}
    value = str(config.get("links_home") or "").strip() or str(os.environ.get("LIFELOG_LINKS_HOME") or "").strip()
    return Path(value) if value else mothership.home(config)


def _read(path: Path, loader):
    """ファイルの写し（日付と大きさが変わったら読み直す）。読めなければ None"""
    try:
        stat = path.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    key = str(path)
    with _lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
    try:
        value = loader(path)
    except (OSError, UnicodeDecodeError, ValueError):
        value = None
    with _lock:
        if len(_cache) > 64:
            _cache.clear()
        _cache[key] = (stamp, value)
    return value


def _jsonl(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue   # 壊れた行は飛ばす
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _json(path: Path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    return value if isinstance(value, dict) else None


def events_of(base: Path, day: str) -> dict[str, dict]:
    rows = _read(Path(base) / "digests" / "events" / f"{day}.jsonl", _jsonl)
    return {r["id"]: r for r in rows or [] if isinstance(r.get("id"), str)}


def _links_of(base: Path, day: str, cross: bool) -> list[dict]:
    folder = "links-cross" if cross else "links"
    return _read(Path(base) / "digests" / folder / f"{day}.jsonl", _jsonl) or []


def _shift(day: str, n: int) -> str | None:
    import datetime
    try:
        return (datetime.date.fromisoformat(day) + datetime.timedelta(days=n)).isoformat()
    except ValueError:
        return None


def _hhmm(ms: int) -> str:
    return time.strftime("%H:%M", time.localtime(ms / 1000))


def _is_work_text(*texts) -> bool:
    joined = " ".join(str(t or "") for t in texts)
    return any(w.casefold() in joined.casefold() for w in WORK_WORDS)


# MARK: - 会話 → 母艦の talk の出来事


def find_talk(base: Path, day: str, c: dict) -> dict | None:
    """MCP の会話（day・start ミリ秒・lines）に当たる母艦の talk の出来事。決まらなければ None。
    1) 始まりの時刻 HH:MM が同じ talk が 1 つ → それ  2) 複数 → タイトルの「（N行）」が合う 1 つ
    3) 無ければ、まとめられた talk（「N件・計M行」）の始まり〜終わりに入る 1 つ"""
    events = events_of(base, day)
    talks = [e for e in events.values() if e.get("kind") == "talk" and str(e.get("src") or "").startswith("archive/lifelog-app/")]
    if not talks:
        return None
    hhmm = _hhmm(c["start"])
    same = [t for t in talks if str(t.get("src")).endswith("#" + hhmm)]
    if len(same) == 1:
        return same[0]
    if len(same) > 1:
        n = len(c.get("lines") or [])
        by_lines = [t for t in same if f"（{n}行）" in str(t.get("title") or "")]
        return by_lines[0] if len(by_lines) == 1 else None
    seconds = c["start"] / 1000
    inside = []
    for t in talks:
        if "件・計" not in str(t.get("title") or "") or not t.get("end"):
            continue
        try:
            a = time.mktime(time.strptime(t["start"], "%Y-%m-%dT%H:%M"))
            b = time.mktime(time.strptime(t["end"], "%Y-%m-%dT%H:%M"))
        except (ValueError, TypeError):
            continue
        if a - MERGE_SLACK <= seconds <= b + MERGE_SLACK:
            inside.append(t)
    return inside[0] if len(inside) == 1 else None


# MARK: - 結ばれた相手


def is_sure(link: dict) -> bool:
    """AI に渡してよい「確か」な繋がりか（追記 34-22・2026-12-19）: tier が 確か、または本人が確かめた（status が sure）。
    たぶん・tier の無い行は含めない（時刻だけで結んだ「たぶん」は採点で 2/10 しか当たらなかった）"""
    return isinstance(link, dict) and (link.get("tier") == "確か" or link.get("status") == "sure")


def _partners(base: Path, day: str, talk_id: str, include_no_ai: bool = False,
              sure_only: bool = False) -> list[tuple[dict, dict, str]]:
    """talk の出来事に結ばれた (繋がり, 相手の出来事, 相手の日)。本人が切ったもの（status が cut）は除く。
    追記 33-9（2026-12-13）: 母艦が "ai": false を付けた行（時刻だけで結んだ「たぶん」。採点で 2/10 しか当たらなかった）も除く。
    表（digests/links/）からは消えていない。読む側のここで外す（include_no_ai で前と同じ）"""
    found = []
    seen = set()
    sources = [(day, _links_of(base, day, False))]
    for n in range(-CROSS_DAYS, CROSS_DAYS + 1):
        d = _shift(day, n)
        if d:
            sources.append((d, _links_of(base, d, True)))
    for file_day, rows in sources:
        for link in rows:
            if link.get("status") == "cut":
                continue
            if link.get("ai") is False and not include_no_ai:
                continue
            if sure_only and not is_sure(link):
                continue
            a, b = link.get("a"), link.get("b")
            if talk_id not in (a, b):
                continue
            other = b if a == talk_id else a
            if not isinstance(other, str) or other in seen:
                continue
            other_day = day
            if file_day != day or "a_day" in link:
                other_day = (link.get("b_day") if a == talk_id else link.get("a_day")) or day
            event = events_of(base, other_day).get(other)
            if event is None:
                continue
            seen.add(other)
            found.append((link, event, other_day))
    return found


def _item(kind: str, event: dict, tier: str, day: str, other_day: str) -> dict | None:
    start = str(event.get("start") or "")
    when = start[11:16] if len(start) >= 16 else ""
    if other_day != day and start:
        when = f"{start[5:10]} {when}".strip()
    extra = event.get("extra") if isinstance(event.get("extra"), dict) else {}
    title = str(event.get("title") or "")
    item = {"kind": KIND_LABEL[kind], "tier": tier}
    if when:
        item["time"] = when
    if kind == "payment":
        text = title.split("｜")[0]
        text = text.replace("（カードのメール）", "").strip()
        item["text"] = text
        if extra.get("amount") not in (None, ""):
            item["amount"] = extra["amount"]
    elif kind == "photo":
        item["text"] = title
        if event.get("place_name"):
            item["place"] = event["place_name"]
    elif kind == "line":
        item["text"] = str(extra.get("room") or title)
        if extra.get("count"):
            item["count"] = extra["count"]
    elif kind == "calendar":
        item["text"] = title
    elif kind == "stay":
        item["text"] = str(event.get("place_name") or re.sub(r"（[^）]*）$", "", title)).strip()
        if not item["text"]:
            return None
    return item


def attachments(base: Path, day: str, c: dict, include_no_ai: bool = False, sure_only: bool = True) -> dict | None:
    """会話 c（lifelog_mcp の会話の辞書）に添えるもの。{"note", "items", "more"?}。無ければ None。落ちない。
    include_no_ai: 母艦が "ai": false を付けた繋がりも返す（config.json の "links_include_no_ai": true。既定は返さない。追記 33-9）
    sure_only: tier が「確か」（か本人が確かめた）繋がりだけ返す。既定は True（追記 34-22。"links_sure_only": false で前と同じ）。
    True のあいだは、相手の推し（たぶん）も添えない"""
    try:
        if c.get("work") is not False:
            return None   # 職場・分からない会話には添えない
        talk = find_talk(base, day, c)
        if talk is None:
            return None
        if talk.get("kind") != "talk" or _is_work_text(talk.get("place_name"), talk.get("title")):
            return None
        partners = _partners(base, day, talk["id"], include_no_ai, sure_only)
        # 職場の出来事と結ばれている会話は、職場の会話かもしれないので何も添えない
        if any(e.get("kind") in WORK_KINDS for _, e, _ in partners):
            return None
        items, seen = [], set()
        for link, event, other_day in partners:
            kind = event.get("kind")
            if kind not in ATTACH_KINDS:
                continue
            if _is_work_text(event.get("title"), event.get("place_name"), (event.get("extra") or {}).get("room")):
                continue
            tier = link.get("tier") if link.get("tier") in TIER_ORDER else "たぶん"
            item = _item(kind, event, tier, day, other_day)
            if item is None:
                continue
            key = (item["kind"], item.get("text"), item.get("time"))
            if key in seen:
                continue
            seen.add(key)
            items.append((TIER_ORDER[tier], KIND_ORDER[kind], item.get("time", ""), item))
        guessed = None if sure_only else _read(Path(base) / "digests" / "episodes" / f"{day}.json", _json)
        for g in (guessed or {}).get("guessed") or []:
            if not isinstance(g, dict) or g.get("id") != talk["id"] or not g.get("names"):
                continue
            names = [str(n) for n in g["names"] if isinstance(n, str)][:3]
            if not names or _is_work_text(*names):
                continue
            item = {"kind": KIND_LABEL["guessed"], "tier": "たぶん", "text": "・".join(names)}
            why = [str(w) for w in (g.get("why") or []) if isinstance(w, str)][:2]
            if why:
                item["why"] = " / ".join(why)
            items.append((TIER_ORDER["たぶん"], KIND_ORDER["guessed"], "", item))
        if not items:
            return None
        items.sort(key=lambda x: x[:3])
        out = {"note": NOTE, "items": [x[3] for x in items[:MAX_ITEMS]]}
        if len(items) > MAX_ITEMS:
            out["more"] = len(items) - MAX_ITEMS
        return out
    except Exception:  # noqa: BLE001 — 添えるものが作れなくても、今までどおりの答えを返す
        return None


# MARK: - 夜のまとめ（deepread）に足す、その日の確かな繋がり（追記 34-22）


def _short(event: dict) -> str:
    start = str(event.get("start") or "")
    when = start[11:16] if len(start) >= 16 else ""
    title = " ".join(str(event.get("title") or "").split())
    title = title.split("｜")[0].replace("（カードのメール）", "").strip()[:DAY_TITLE_CHARS]
    kind = str(event.get("kind") or "")
    label = KIND_LABEL.get(kind, "会話" if kind == "talk" else kind)
    return f"{when} {label} {title}".strip()


def day_sure_lines(base: Path | None, day: str, limit: int = DAY_MAX_LINKS) -> list[str]:
    """その日の「確か」な繋がり（母艦 digests/links/<日>.jsonl）を、短い 1 行ずつ（「HH:MM 種類 名前 ⇔ HH:MM 種類 名前」）。
    読むだけ。cut・"ai": false・たぶん・職場の出来事（work_meeting・work_digest・職場と読める言葉）は入れない。
    早い時刻のものから limit 本まで。ファイルが無い・壊れている・limit が 0 以下なら []（落ちない）"""
    if base is None or limit <= 0:
        return []
    try:
        events = events_of(Path(base), day)
        rows = []
        for link in _links_of(Path(base), day, False):
            if link.get("status") == "cut" or link.get("ai") is False or not is_sure(link):
                continue
            a, b = events.get(link.get("a")), events.get(link.get("b"))
            if a is None or b is None:
                continue
            if any(e.get("kind") in WORK_KINDS
                   or _is_work_text(e.get("title"), e.get("place_name"), (e.get("extra") or {}).get("room"))
                   for e in (a, b)):
                continue
            pair = sorted((a, b), key=lambda e: str(e.get("start") or ""))
            rows.append((str(pair[0].get("start") or ""), f"{_short(pair[0])} ⇔ {_short(pair[1])}"))
        rows.sort()
        out, seen = [], set()
        for _, text in rows:
            if text not in seen:
                seen.add(text)
                out.append(text)
        return out[:limit]
    except Exception:  # noqa: BLE001 — 足せなくても、今までどおりのまとめを作る
        return []
