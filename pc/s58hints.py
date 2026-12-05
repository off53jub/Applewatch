"""LifeLog PC: s58（2026-12-05）聞き取りのヒントに、その日に話しそうな人の名前を足す（強化案 5）。

なぜ
----
アプリが送るヒント（params.hints。いまは 25 語）は、ほぼ決まった言葉の一覧で、その日に会う人の名前は入っていない。
名前は聞き違いやすく、あとで人のページ・約束の「だれと」に効く。母艦にはその日の手がかりが 3 つある:
- その日の予定（archive/calendar/YYYY/MM/DD.md）に名前が出てくる人
- その日と前の日の LINE（archive/line/YYYY/MM/DD.md）の「## トーク名」と、送った人の名前
- 直近 MET_DAYS 日に会った・話した人（state/met_ledger.json の days.<日>.items[].person）
どれも state/people-index.md（同じ人かの正本）の別名で「呼び名」（表のいちばん左）にそろえる。

決まり（数は仮）
- 並びは 予定 → LINE（やりとりの多い順）→ 会った人（多い順・新しい順）。同じ人は 1 回。CAP 人まで。
- 今のヒント（アプリの一覧と、ほかの段が足した言葉）は 1 語も消さず・並びも変えない。名前は後ろに足す。
- 足すのは全体が ROOM 語になるまで。根拠: この PC で名前が届くのは
  Haas・Reazon の登録語（hotword_string は先頭 60 語まで・2〜15 字・モデルの知らない字を含む語は捨てる）と
  Qwen3-ASR の context（先頭 40 語）。Whisper は 2026-11-18 の測りで「渡さない」が既定（hintpolicy.py）。
  40 語を越えると Qwen では名前が届かないので、40 を上限にした。Whisper の測り（40 語で F 0.431・渡さない 0.512）のとおり、
  長い一覧は書き過ぎを増やすことがあるので、名前は多くても CAP 人。
- 名前は記録（log.txt）に書かない（数だけ）。名前が出ていくのは、この PC の中の聞き取りのモデルだけ。
- 止めるのは config.json の "s58_people_hints": false（書かなければオン）。母艦が読めないときは前のヒントのまま。
効き目は仮説（測り方は PR の本文）。
"""

from __future__ import annotations

import datetime
import json
import re
import threading
import time
import unicodedata
from pathlib import Path

SWITCH = "s58_people_hints"
CAP = 8                  # 足す名前の数（仮）
ROOM = 40                # ヒント全体がこの数になるまでしか足さない（Qwen の context の 40 語）
MET_DAYS = 14            # 会った人を見る日数
LINE_DAYS = 2            # LINE はその日と前の日（その日の分は翌日の夜中に母艦に入るため）
CACHE_SECONDS = 600
READ_MAX = 4 * 1024 * 1024
ALIAS_MIN = 2
SELF_WORDS = ("自分", "本人")
_PAREN = re.compile(r"[（(][^）)]*[）)]")
_LINE_ROW = re.compile(r"^\s*[-*]\s*(?:\*\*)?\[?\d{1,2}:\d{2}\]?(?:\*\*)?\s+([^:：]{1,40})[:：]")

_cache: dict = {}
_lock = threading.Lock()


def on(config: dict | None) -> bool:
    return (config or {}).get(SWITCH) is not False


def key(text) -> str:
    """比べる形（NFKC・小文字・空白を除く）"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _read(path: Path) -> str | None:
    try:
        if path.stat().st_size > READ_MAX:
            return None
        return path.read_text(encoding="utf-8-sig")
    except OSError:
        return None


# MARK: - 人の対応表


def index(text: str) -> list[dict]:
    """people-index.md の表 → [{"name": 呼び名, "aliases": {比べる形}}]。本人の行・見出しの行は除く。
    別名は 呼び名・アプリ・LINE・人物ノート・別名 の列（「、」区切り・かっこの中は外す）。確度の列は見ない"""
    out: list[dict] = []
    lines = (text or "").splitlines()
    section = ""
    for i, line in enumerate(lines):
        if line.startswith("#"):
            section = line
            continue
        if not line.startswith("|") or re.match(r"^\|\s*-", line):
            continue
        if i + 1 < len(lines) and re.match(r"^\|\s*-", lines[i + 1]):
            continue  # 見出しの行
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not cells or any(w in section for w in SELF_WORDS):
            continue
        app = cells[1] if len(cells) > 1 else ""
        if re.search(r"[（(]\s*me\s*[）)]", app) or app.strip() == "me":
            continue
        name = re.sub(r"\s+", "", _PAREN.sub("", cells[0])).strip()
        if len(name) < ALIAS_MIN or name in SELF_WORDS or name == "-":
            continue
        aliases = {key(name)}
        for cell in cells[1:5]:
            for part in re.split(r"[、,/]", _PAREN.sub("", cell)):
                k = key(part)
                if len(k) >= ALIAS_MIN and k != "-":
                    aliases.add(k)
        if all(row["name"] != name for row in out):
            out.append({"name": name, "aliases": aliases})
    return out


def _by_alias(people: list[dict]) -> dict[str, str]:
    table: dict[str, str] = {}
    for row in people:
        for a in sorted(row["aliases"], key=len, reverse=True):
            table.setdefault(a, row["name"])
    return table


# MARK: - 3 つの手がかり


def from_calendar(text: str | None, people: list[dict]) -> list[str]:
    """予定の文に別名が出てくる人（出てくる順）"""
    flat = key(text)
    if not flat:
        return []
    found = []
    for row in people:
        pos = [flat.find(a) for a in row["aliases"] if a and a in flat]
        if pos:
            found.append((min(pos), row["name"]))
    return [n for _, n in sorted(found)]


def from_line(texts: list[str | None], people: list[dict]) -> list[str]:
    """LINE のトーク名（## の見出し）と送った人の名前が、だれかの別名とぴったり同じ人（やりとりの多い順）"""
    table = _by_alias(people)
    counts: dict[str, int] = {}
    order: list[str] = []
    for text in texts:
        for line in (text or "").splitlines():
            who = None
            if line.startswith("## "):
                who = line[3:]
            else:
                m = _LINE_ROW.match(line)
                if m:
                    who = m[1]
            name = table.get(key(who)) if who else None
            if name:
                if name not in counts:
                    order.append(name)
                counts[name] = counts.get(name, 0) + 1
    return sorted(order, key=lambda n: (-counts[n], order.index(n)))


def from_met(ledger: dict | None, people: list[dict], day: str, days: int = MET_DAYS) -> list[str]:
    """直近 days 日（その日を含む）に会った・話した人（多い順・新しい順）"""
    table = _by_alias(people)
    try:
        since = (datetime.date.fromisoformat(day) - datetime.timedelta(days=days)).isoformat()
    except ValueError:
        return []
    days_of = (ledger or {}).get("days") if isinstance(ledger, dict) else None
    count: dict[str, int] = {}
    last: dict[str, int] = {}
    for d, body in (days_of or {}).items() if isinstance(days_of, dict) else []:
        if not isinstance(d, str) or not since < d <= day or not isinstance(body, dict):
            continue
        for item in body.get("items") or []:
            name = table.get(key(item.get("person"))) if isinstance(item, dict) else None
            if name:
                count[name] = count.get(name, 0) + 1
                last[name] = max(last.get(name, 0), int(d.replace("-", "")))
    return sorted(count, key=lambda n: (-count[n], -last[n]))


def too_short(name: str) -> bool:
    """かなだけの 2 字以下の呼び名は足さない（仮）。登録語にすると、似た音の所に出やすい。
    2026-12-05 の下調べ: その日の名前のうち、かな 2 字の 1 人は、いまでも PLAUD の 3.6 倍この PC に書かれていた
    （録っている長さの差もあるので、書き過ぎかどうかは仮説）。足さなくても、すでに書けている"""
    k = key(name)
    return len(k) <= 2 and all("぀" <= c <= "ヿ" for c in k)


def day_names(base: Path, day: str, cap: int = CAP) -> dict:
    """{"names": [...], "calendar": 数, "line": 数, "met": 数}（予定 → LINE → 会った人。同じ人は 1 回・cap 人まで）"""
    base = Path(base)
    people = index(_read(base / "state" / "people-index.md") or "")
    if not people:
        return {"names": [], "calendar": 0, "line": 0, "met": 0}
    y, m, d = day[:4], day[5:7], day[8:10]
    cal = from_calendar(_read(base / "archive" / "calendar" / y / m / f"{d}.md"), people)
    texts = []
    try:
        moment = datetime.date.fromisoformat(day)
    except ValueError:
        return {"names": [], "calendar": 0, "line": 0, "met": 0}
    for back in range(LINE_DAYS):
        x = moment - datetime.timedelta(days=back)
        texts.append(_read(base / "archive" / "line" / f"{x:%Y}" / f"{x:%m}" / f"{x:%d}.md"))
    line = from_line(texts, people)
    try:
        ledger = json.loads(_read(base / "state" / "met_ledger.json") or "{}")
    except ValueError:
        ledger = {}
    met = from_met(ledger, people, day)
    names: list[str] = []
    for n in cal + line + met:
        if n not in names and not too_short(n):
            names.append(n)
    return {"names": names[:max(0, cap)], "calendar": len(cal), "line": len(line), "met": len(met)}


def names_for(base: Path, day: str) -> list[str]:
    """day_names の名前（CACHE_SECONDS のあいだ覚えておく）"""
    now = time.time()
    with _lock:
        got = _cache.get((str(base), day))
        if got and now - got[0] < CACHE_SECONDS:
            return list(got[1])
    names = day_names(base, day)["names"]
    with _lock:
        _cache.clear()
        _cache[(str(base), day)] = (now, names)
    return list(names)


def add(hints: list[str], epoch: float | None, base: Path | None, config: dict | None,
        room: int = ROOM) -> tuple[list[str], int]:
    """今のヒントの後ろに、その日に話しそうな人の名前を足す。(新しいヒント, 足した数)。今のヒントは消さない"""
    hints = list(hints or [])
    if not on(config) or base is None or epoch is None:
        return hints, 0
    try:
        day = datetime.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d")
        names = names_for(Path(base), day)
    except Exception:  # noqa: BLE001 — 読めなくても、ヒントは前のまま
        return hints, 0
    have = {key(h) for h in hints}
    fresh = [n for n in names if key(n) not in have][:max(0, room - len(hints))]
    return hints + fresh, len(fresh)
