"""LifeLog PC: s26 結7（2026-11-25。担当 P）。記録を引く口（lifelog_mcp.py）に足す道具の中身。母艦（mothership.home）を読むだけ。

読む道具:
  get_body(day)                 体の記録（母艦 archive/health/YYYY/MM/DD.md。睡眠・歩数・心拍など）
  search_line(query, from, to)  LINE の行を言葉か人の名前で探す（母艦 archive/line。reports/line-rooms.md で「外す」にした部屋は出さない）。
                                2026-12-28（s85）: 前後の行を付ける・2 行目からの文も探す・呼び名は人の対応表で表示名へ広げる
  list_photos(day)              その日の写真・動画の一覧（母艦 archive/photos の索引。名前と時刻だけ。画像は返さない）
  day_actuals(day)              予定の実績（その日の予定の行と、その時刻に実際にいた所・その時間の会話の数）
  events_since(since, limit)    出来事の流れ（母艦 state/events_stream.jsonl。取り決め K8）
書く道具（**候補を置くだけ**。台帳・人物ノート・TODO には書かない。母艦の M が読み、決めるのは本人）:
  add_note(text, day)                       → 母艦 inbox/mcp_candidates.jsonl に {"kind":"note",...}
  add_person_fact(name, fact, evidence)     → 同じファイルに {"kind":"person_fact",...}（人物ノートを作るのは事実 2 件以上の決まりのまま）
HOME（%LOCALAPPDATA%\\LifeLogPC）には書かない。中身は記録に書かない（数だけ）。
"""

from __future__ import annotations

import datetime
import json
import re
import threading
import unicodedata
from pathlib import Path

import askwide
import motherquery
import s26pfeeds

PAGE_MAX = 8000
LINE_LIMIT_MAX = 300
LINE_TEXT = 500           # 当たった行に出す字の数
LINE_AROUND = 3           # 当たった行の前後に付ける行の数（既定）
LINE_AROUND_MAX = 20
LINE_NEAR_HITS = 15       # 前後の行を付ける当たりの数
LINE_NEAR_TEXT = 160      # 前後の行に出す字の数
CANDIDATES = Path("inbox") / "mcp_candidates.jsonl"
LINE_ROW = re.compile(r"^\s*-\s*\*\*(\d{1,2}:\d{2})\*\*\s*([^:：]{0,40})[:：]\s*(.*)$")
ROOM = re.compile(r"^## (.{1,80})$")
ROOM_OFF = re.compile(r"^- \[([xX])\]\s*`(.+?)`|^- \[ \]\s*外す\s*`(.+?)`|^外す\s*-?\s*\[?[ xX]?\]?\s*`(.+?)`")
_lock = threading.Lock()


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).lower()


def _day(day) -> str:
    if not motherquery.valid_day(day):
        raise ValueError("day は YYYY-MM-DD です")
    return day


def _archive(base: Path, kind: str, day: str) -> Path:
    return Path(base) / "archive" / kind / day[:4] / day[5:7] / f"{day[8:10]}.md"


def _page(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return {"found": False}
    out = {"found": True, "text": text[:PAGE_MAX]}
    if len(text) > PAGE_MAX:
        out["more"] = len(text) - PAGE_MAX
    return out


def get_body(base: Path, day: str) -> dict:
    return {"day": _day(day), **_page(_archive(base, "health", day))}


def list_photos(base: Path, day: str) -> dict:
    return {"day": _day(day), **_page(_archive(base, "photos", day))}


def rooms_off(base: Path) -> set[str]:
    try:
        lines = (Path(base) / "reports" / "line-rooms.md").read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return set()
    out = set()
    for line in lines:
        m = ROOM_OFF.match(line.strip())
        if m:
            out.add(m.group(2) or m.group(3) or m.group(4))
    return out


def line_rows(path: Path, needed: list[str] = ()) -> list[dict]:
    """1 日の LINE の行（room・time・who・text）。2 行目からの文（字下げの行）は、その前の行につなぐ。

    needed の言葉のどれかがその日のどこにも無ければ、行に分けずに空を返す（全部の日を探すときの時間のほとんどはここ）"""
    try:
        body = path.read_text(encoding="utf-8-sig")
    except OSError:
        return []
    whole = fold(body) if needed else ""
    if not all(t in whole for t in needed):
        return []
    lines = body.splitlines()
    rows: list[dict] = []
    room, last = None, None
    for raw in lines:
        head = ROOM.match(raw)
        if head:
            room, last = head.group(1).strip(), None
            continue
        m = LINE_ROW.match(raw)
        if m:
            last = {"room": room, "time": m.group(1), "who": m.group(2).strip(), "text": m.group(3)}
            rows.append(last)
        elif last is not None and raw[:1].isspace() and raw.strip():
            last["text"] += "\n" + raw.strip()
    return rows


def _line_hit(row: dict, terms: list[tuple[str, set[str]]]) -> bool:
    """全部の言葉が行にあるか。人の名前（known がある言葉）は、その人との部屋・その人の行でも当たり。

    部屋の名前だけで当たるのは、ほかの言葉が行の中にあるときか、人の名前だけで探したとき"""
    said = fold(f"{row['time']} {row['who']}: {row['text']}")
    room = fold(row["room"] or "")
    inside = [t in said for t, _ in terms]
    near = [askwide.same_person(row["room"] or "", known) or askwide.same_person(row["who"], known) for _, known in terms]
    return (all(i or n or t in room for i, n, (t, _) in zip(inside, near, terms))
            and (any(inside) or all(near)))


def _near(rows: list[dict], at: int, step: int, count: int, shown: set[int]) -> list[str]:
    """同じ部屋の前（step -1）か後ろ（+1）の行。もう出した行の所で止める"""
    out, i = [], at + step
    while 0 <= i < len(rows) and len(out) < count and rows[i]["room"] == rows[at]["room"] and i not in shown:
        shown.add(i)
        out.append(f"{rows[i]['time']} {rows[i]['who']}: {rows[i]['text'][:LINE_NEAR_TEXT]}")
        i += step
    return out[::step]


def search_line(base: Path, query: str, frm: str | None = None, to: str | None = None, limit: int = 50,
                around: int = LINE_AROUND) -> dict:
    words = [t for t in str(query or "").split() if t.strip()]
    if not words:
        raise ValueError("query が空です")
    terms, candidates = [], []
    for word in words:
        known, others = askwide.names_for(base, word)   # 2026-12-28: 呼び名でも、LINE の表示名の行が見つかるように
        terms.append((fold(word), known))
        candidates += [c for c in others if c not in candidates]
    needed = [t for t, known in terms if not known]
    limit = max(1, min(int(limit or 50), LINE_LIMIT_MAX))
    around = max(0, min(int(around), LINE_AROUND_MAX))
    folder = Path(base) / "archive" / "line"
    files = sorted(folder.glob("????/??/??.md"), reverse=True) if folder.is_dir() else []
    off = rooms_off(base)
    hits, hidden, more = [], 0, False
    for path in files:
        day = f"{path.parent.parent.name}-{path.parent.name}-{path.stem}"
        if (frm and day < frm) or (to and day > to):
            continue
        rows = line_rows(path, needed)
        found = [i for i, row in enumerate(rows) if _line_hit(row, terms)]
        hidden += sum(1 for i in found if rows[i]["room"] in off)
        found = [i for i in found if rows[i]["room"] not in off]
        found = found[:limit - len(hits)]
        shown = set(found)
        for i in found:
            hit = {"day": day, **rows[i], "text": rows[i]["text"][:LINE_TEXT]}
            if len(hits) < LINE_NEAR_HITS:   # 前後の行は、新しい日の当たりから決まった数だけ（答えが長くなりすぎない）
                for key, step in (("before", -1), ("after", 1)):
                    lines = _near(rows, i, step, around, shown)
                    if lines:
                        hit[key] = lines
            hits.append(hit)
        if len(hits) >= limit:
            more = True
            break
    out = {"hits": hits, "excluded_rooms": hidden}
    if more:
        out["more"] = True
    if candidates:
        out["candidates"] = candidates   # 同じ呼び名の人が 2 人以上。混ぜないで、どの人かを確かめる
    return out


def day_actuals(base: Path, day: str, conversations=None) -> dict:
    """予定の行ごとに、その時刻にいた所と、その時間（始まり〜終わり。終わりが無ければ 1 時間）の会話の数"""
    day = _day(day)
    plan = motherquery.day_timeline(base, day, ["予定"], include_conversations=False, limit=100)["rows"]
    out = []
    for row in plan:
        start = motherquery._minutes(row.get("time"))
        if start is None:
            out.append({**row, "where": None})
            continue
        end = motherquery._minutes(row.get("end")) or start + 60
        where = motherquery.where_at(base, day, row["time"])
        here = where.get("here") or []
        item = {**row, "where": [h.get("place") or h.get("text") for h in here][:3] or None}
        if not here:
            item["where_before"] = (where.get("before") or {}).get("place")
        if conversations is not None:
            item["conversations"] = sum(1 for a, b in conversations if a <= end and b >= start)
        out.append(item)
    return {"day": day, "plans": out, "count": len(out)}


def events_since(base: Path, since: str | None = None, limit: int = 100) -> dict:
    return s26pfeeds.read_events(base, since, limit)


def _append(base: Path, row: dict) -> dict:
    path = Path(base) / CANDIDATES
    row = {**row, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "by": "mcp", "status": "candidate"}
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"ok": True, "placed": "候補として置きました（決めるのは本人・母艦が次の回に読む）"}


def add_note(base: Path, text: str, day: str | None = None) -> dict:
    text = " ".join(str(text or "").split())
    if not text or len(text) > 1000:
        raise ValueError("text は 1〜1000 文字です")
    if day is not None:
        _day(day)
    return _append(base, {"kind": "note", "text": text, "day": day or datetime.date.today().isoformat()})


def add_person_fact(base: Path, name: str, fact: str, evidence: str | None = None) -> dict:
    name, fact = " ".join(str(name or "").split()), " ".join(str(fact or "").split())
    if not name or len(name) > 40:
        raise ValueError("name は 1〜40 文字です")
    if not fact or len(fact) > 500:
        raise ValueError("fact は 1〜500 文字です")
    row = {"kind": "person_fact", "name": name, "fact": fact}
    if evidence:
        row["evidence"] = " ".join(str(evidence).split())[:300]
    return _append(base, row)


TOOLS = [
    {"name": "get_body",
     "description": "1日の体の記録（睡眠・歩数・心拍・HRV など。母艦の archive/health の文）。",
     "inputSchema": {"type": "object", "required": ["day"], "properties": {"day": {"type": "string", "description": "日（YYYY-MM-DD）"}}}},
    {"name": "search_line",
     "description": "LINE の行を言葉か人の名前で探す（空白で区切った言葉が全部ある行。新しい日から）。人の名前（呼び名でよい）は、その人との部屋の行と、"
                    "その人が書いた行に当たる。名前だけで from と to を同じ日にすると、その日のやり取りを通して読める。before・after は同じ部屋の前後の行。"
                    "時刻や返事は前後の行にあることが多い（足りなければ around を増やす）。who は書いた人。「by◯◯」「〜だって」の行は、who がほかの人の言葉を伝えている"
                    "（だれの言葉・だれのことかを前後で確かめ、who のことと決めつけない）。外すにした部屋は出さない。",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string"}, "from": {"type": "string"}, "to": {"type": "string"},
         "limit": {"type": "integer", "description": f"出す数（{LINE_LIMIT_MAX} まで。既定 50）"},
         "around": {"type": "integer", "description": f"前後に付ける行の数（{LINE_AROUND_MAX} まで。既定 {LINE_AROUND}。0 で付けない）"}}}},
    {"name": "list_photos",
     "description": "その日の写真・動画の一覧（時刻と名前だけ。画像は返さない）。",
     "inputSchema": {"type": "object", "required": ["day"], "properties": {"day": {"type": "string"}}}},
    {"name": "day_actuals",
     "description": "予定の実績: その日の予定の行ごとに、その時刻に実際にいた所と、その時間の会話の数。",
     "inputSchema": {"type": "object", "required": ["day"], "properties": {"day": {"type": "string"}}}},
    {"name": "events_since",
     "description": "出来事の流れ（新しい約束・期限・人物の更新・版の出荷など。1 行 1 出来事）。since（ISO 8601）より新しいもの。無ければ 24 時間。",
     "inputSchema": {"type": "object", "properties": {"since": {"type": "string"},
                                                      "limit": {"type": "integer", "description": "出す数（300 まで）"}}}},
    {"name": "add_note",
     "description": "メモを候補として置く（母艦の inbox に 1 行。台帳には書かない。決めるのは本人）。",
     "inputSchema": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}, "day": {"type": "string"}}}},
    {"name": "add_person_fact",
     "description": "人物の事実の候補を置く（母艦の inbox に 1 行。人物ノートは直さない・作らない。決めるのは本人）。",
     "inputSchema": {"type": "object", "required": ["name", "fact"], "properties": {
         "name": {"type": "string"}, "fact": {"type": "string"}, "evidence": {"type": "string", "description": "根拠（会話の id など）"}}}},
]
WRITE_TOOLS = ("add_note", "add_person_fact")
