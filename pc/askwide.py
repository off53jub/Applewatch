"""Claude の道具（MCP）で「記録にあるのに 0 件」になるのを減らす（2026-12-25・読むだけ）。

家の PC の記録だけを文字どおりに探すと、3 つの理由で見つからなかった:
1. **PLAUD の文を見ていない** — 母艦の 1 日の正本（digests/canonical/<日>.json）の source が "plaud" の行も探す（PlaudLines）
2. **呼び名と、記録の話し手の名前が違う** — 母艦の人の対応表（state/people-index.md）で、同じ人の名前へ広げる（names_for）
3. **ひらがな・カタカナの違い** — ふつうに探して 0 件のときだけ、かなをそろえて探し直す（wide）

どれも読むだけ。PLAUD の行には職場の印が無いので、--exclude-work のときは呼ばない（lifelog_mcp.py が見る）。
母艦が無い・壊れているときは、何も足さない（答えは今までどおり）。
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import records
import s52companion

PLAUD_LIMIT = 20          # search_text に付ける PLAUD の行の数の上限（1 行が長いので少なめ）
PLAUD_TEXT = 240          # 1 行に出す字の数（当たった所のまわり。全部は get_conversation で）
PLAUD_LINES = 300         # get_conversation で 1 度に出す PLAUD の行の数
AROUND = 10 * 60          # around（時刻）のまわりに出す秒
DAY_FILE = re.compile(r"\d{4}-\d{2}-\d{2}")
PLAUD_ID = re.compile(r"(\d{4}-\d{2}-\d{2})\|plaud\|(\d{1,3})")
CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?")
# 対応表のうち、人の行ではない節（本人・混ぜてはいけない組・決まっていないもの）
NOT_PEOPLE = ("本人", "混ぜてはいけない組", "未確定", "人ではないもの")
UNNAMED = re.compile(r"人物\s*\d+")


# MARK: - かなをそろえる


def wide(text: str) -> str:
    """ひらがな → カタカナ、ヴァ → バ のようにそろえた文（0 件のときの探し直しだけに使う）"""
    text = records.fold(text)
    text = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in text)
    for a, b in (("ヴァ", "バ"), ("ヴィ", "ビ"), ("ヴェ", "ベ"), ("ヴォ", "ボ"), ("ヴ", "ブ")):
        text = text.replace(a, b)
    return text


# MARK: - 呼び名 → 記録の話し手の名前


def _bare(name: str) -> str:
    return re.sub(r"(さん|くん|君|ちゃん|様)$", "", records.fold(name).strip())


def _sections(base: Path) -> tuple[str, ...]:
    try:
        text = (Path(base) / "state" / "people-index.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ()
    heads = (line[3:].strip() for line in text.splitlines() if line.startswith("## "))
    return tuple(h for h in heads if not h.startswith(NOT_PEOPLE))


def names_for(base: Path | None, name: str) -> tuple[set[str], list[str]]:
    """(同じ人の名前（比べる形）, 候補の呼び名)。1 人に決まらなければ名前は空で、候補が 2 つ以上なら候補を返す"""
    if base is None:
        return set(), []
    wanted = _bare(name)
    sections = _sections(base)
    if len(wanted) < 2 or not sections:
        return set(), []
    rows = s52companion.people_rows(base, sections=sections)
    mine = {_bare(n) for r in s52companion.people_rows(base, sections=("本人",)) for n in r["names"]}
    keys = [{_bare(n) for n in r["names"] if not UNNAMED.fullmatch(n.strip())} for r in rows]
    found = [i for i, k in enumerate(keys) if wanted in k]
    if len(found) != 1:
        return set(), [rows[i]["call"] for i in found]
    # 2 人以上の行にある名前と本人の名前は、別の人が混ざるので使わない
    others = set().union(*(k for i, k in enumerate(keys) if i != found[0])) if len(keys) > 1 else set()
    return {k for k in keys[found[0]] - others - mine if len(k) >= 2}, []


def same_person(speaker: str, names: set[str]) -> bool:
    """話し手の名前が、広げた名前のどれかとぴったり同じか（一部だけの一致では広げない）"""
    return bool(names) and _bare(speaker) in names


# MARK: - PLAUD の行（母艦の 1 日の正本）


def _seconds(clock: str) -> int | None:
    match = CLOCK.fullmatch((clock or "").strip())
    return int(match[1]) * 3600 + int(match[2]) * 60 + int(match[3] or 0) if match else None


def _cut(text: str, terms: list[str], form) -> str:
    """長い行は、最初に当たった所のまわりだけ（切った所は …）"""
    if len(text) <= PLAUD_TEXT:
        return text
    at = min((i for i in (form(text).find(t) for t in terms) if i >= 0), default=0)
    start = max(0, min(at - PLAUD_TEXT // 3, len(text) - PLAUD_TEXT))
    end = start + PLAUD_TEXT
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


class PlaudLines:
    """正本の PLAUD の行を探す（読むだけ。日ごとに覚えておき、ファイルが変わったら読み直す）"""

    def __init__(self, base: Path | None) -> None:
        self.folder = Path(base) / "digests" / "canonical" if base is not None else None
        self.cache: dict[str, tuple[tuple, list[dict]]] = {}
        self.lock = threading.Lock()

    def days(self, start: str | None = None, end: str | None = None) -> list[str]:
        """ある日（新しい順）"""
        if self.folder is None:
            return []
        try:
            names = [p.stem for p in self.folder.glob("*.json") if DAY_FILE.fullmatch(p.stem)]
        except OSError:
            return []
        return sorted((d for d in names if (not start or d >= start) and (not end or d <= end)), reverse=True)

    def day(self, day: str) -> list[dict]:
        """その日の PLAUD の行（時刻の順）。無い・読めないときは空"""
        if self.folder is None or not DAY_FILE.fullmatch(day):
            return []
        path = self.folder / f"{day}.json"
        try:
            stat = path.stat()
        except OSError:
            return []
        stamp = (stat.st_mtime_ns, stat.st_size)
        with self.lock:
            kept = self.cache.get(day)
            if kept is not None and kept[0] == stamp:
                return kept[1]
            try:
                body = json.loads(path.read_text(encoding="utf-8"))
                raw = body.get("lines") or []
            except (OSError, ValueError, AttributeError):
                return []   # 書いている途中かもしれないので、覚えない
            rows = []
            for line in raw:
                if not isinstance(line, dict) or line.get("source") != "plaud" or not isinstance(line.get("text"), str):
                    continue
                row = {"time": str(line.get("time") or ""), "rec": line.get("rec"), "speaker": line.get("speaker") or None,
                       "text": line["text"]}
                if line.get("weak") or line.get("conflict_with"):
                    row["unsure"] = True   # 聞き取りが弱い・ほかの記録と食い違う（母艦の印）
                rows.append(row)
            self.cache[day] = (stamp, rows)
            return rows

    @staticmethod
    def _out(row: dict, text: str | None = None) -> dict:
        out = {"local": row["time"], "speaker": row["speaker"], "text": row["text"] if text is None else text}
        if row.get("unsure"):
            out["unsure"] = True
        return out

    def search(self, query: str, start: str | None, end: str | None, limit: int, form=records.fold) -> tuple[list[dict], bool]:
        """言葉が全部ある行（新しい日から）。(行, まだあるか)"""
        terms = [form(t) for t in query.split() if t.strip()]
        hits: list[dict] = []
        if not terms:
            return hits, False
        for day in self.days(start, end):
            for row in self.day(day):
                folded = form(f"{row['speaker'] or ''} {row['text']}")
                if all(term in folded for term in terms):
                    if len(hits) >= limit:
                        return hits, True
                    hits.append(dict(self._out(row, _cut(row["text"], terms, form)), kind="plaud", day=day,
                                     conversation=f"{day}|plaud|{row['rec']}"))
        return hits, False

    def recording(self, ident: str, around: str | None = None) -> dict | None:
        """録音 1 つの中身（id は search の "日|plaud|番号"）。around（HH:MM）があれば、その前後 10 分。無ければ None"""
        match = PLAUD_ID.fullmatch(ident.strip())
        if not match:
            return None
        rows = [r for r in self.day(match[1]) if str(r["rec"]) == match[2]]
        if not rows:
            return None
        out = {"id": ident.strip(), "day": match[1], "kind": "plaud", "local": f"{rows[0]['time']}〜{rows[-1]['time']}",
               "total_lines": len(rows)}
        center = _seconds(around) if around else None
        if around and center is None:
            raise ValueError("around は時刻（例 14:30）です")
        if center is not None:
            rows = [r for r in rows if (at := _seconds(r["time"])) is not None and abs(at - center) <= AROUND]
        if len(rows) > PLAUD_LINES:
            out["more"] = len(rows) - PLAUD_LINES
            rows = rows[:PLAUD_LINES]
        out["lines"] = [self._out(r) for r in rows]
        return out
