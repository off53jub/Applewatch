"""Claude の道具（MCP）で「記録にあるのに 0 件」になるのを減らす（2026-12-25・読むだけ）。

家の PC の記録だけを文字どおりに探すと、4 つの理由で見つからなかった:
1. **PLAUD の文を見ていない** — 母艦の 1 日の正本（digests/canonical/<日>.json）の source が "plaud" の行も探す（PlaudLines）
2. **呼び名と、記録の話し手の名前が違う** — 母艦の人の対応表（state/people-index.md）で、同じ人の名前へ広げる（names_for）
3. **ひらがな・カタカナの違い** — ふつうに探して 0 件のときだけ、かなをそろえて探し直す（wide）
4. **声に名前が付いていない** — 母艦の会った記録（state/met_ledger.json）の、その人の日を添える（met_rows。2026-12-26）

会話を開いたとき（get_conversation）も、同じ時間に PLAUD の文があれば、正本の行で見せる（PlaudLines.merged。2026-12-25）。
実際に開かれた会話 37 回のうち 25 回は PLAUD の文があったのに、PLAUD と 47% しか合わない家の PC の文だけを見せていた。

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
MET_LIMIT = 20            # conversations_with に付ける「会った日」の数
MET_OPEN = 5              # そのうち、その時間の会話も付ける数（新しい方から）
MET_TALKS = 3             # 1 つの「会った日」に付ける会話の数
MET_TEXT = 80             # 会った記録の 1 つの欄に出す字の数
MERGE_MIN = 3             # 会話の時間に PLAUD の行がこれより少なければ、正本の行では見せない
MERGE_PAD = 10            # 会話の始まりと終わりの前後に足す秒
ALIKE_N = 5               # 同じ話かを見る字の並びの長さ
ALIKE_MIN = 0.065         # 同じ話とみる重なり（2026-11-08〜12-25 の 392 会話: 別の日の文と組むと 95% がこれ以下・本物で下回るのは 16）
NUMBERED = re.compile(r"(?:話者|話し手|発言者|スピーカー|Speaker)\s*\d+", re.I)   # PLAUD は持ち主の声だけに名前を付ける
DAY_FILE = re.compile(r"\d{4}-\d{2}-\d{2}")
PLAUD_ID = re.compile(r"(\d{4}-\d{2}-\d{2})\|plaud\|(\d{1,3})")
CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?")
# 対応表のうち、人の行ではない節（本人・混ぜてはいけない組・決まっていないもの）
NOT_PEOPLE = ("本人", "混ぜてはいけない組", "未確定", "人ではないもの")
UNNAMED = re.compile(r"人物\s*\d+")
NAME = re.compile(r"[㐀-鿿]|.{2,}", re.S)   # 名前として引く形: 2 字以上か、漢字 1 字（1 字の名前の人もいる。2026-12-28）


# MARK: - かなをそろえる


def wide(text: str) -> str:
    """ひらがな → カタカナ、ヴァ → バ のようにそろえた文（0 件のときの探し直しだけに使う）"""
    text = records.fold(text)
    text = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in text)
    for a, b in (("ヴァ", "バ"), ("ヴィ", "ビ"), ("ヴェ", "ベ"), ("ヴォ", "ボ"), ("ヴ", "ブ")):
        text = text.replace(a, b)
    return text


def alike(a: str, b: str) -> float:
    """2 つの文の重なり（短い方の、ALIKE_N 字の並びのうち、もう片方にもある割合。0〜1）"""
    sets = []
    for text in (a, b):
        bare = re.sub(r"[\W_]+", "", records.fold(text))
        sets.append({bare[i:i + ALIKE_N] for i in range(len(bare) - ALIKE_N + 1)})
    least = min(len(s) for s in sets)
    return len(sets[0] & sets[1]) / least if least else 0.0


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
    if not NAME.fullmatch(wanted) or not sections:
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


# MARK: - 会った記録（母艦の台帳）


def met_rows(base: Path | None, name: str, known: set[str], start: str | None = None,
             end: str | None = None) -> tuple[list[dict], str | None]:
    """その人に会った・通話した日（新しい日から）と、台帳が見終わっている最後の日。無い・壊れているときは ([], None)

    声に名前が付かない会話が多いので、話し手の名前だけで探すと「最後に会った日」を間違える（2026-12-26 に測ると、
    会った・通話したと分かっている 28 回のうち、話し手の名前で見つかるのは 10 回・最後の日が合うのは 11 人中 3 人）。
    known は names_for の答え（同じ人の名前）。名前の一部だけの一致では足さない"""
    if base is None:
        return [], None
    try:
        days = json.loads((Path(base) / "state" / "met_ledger.json").read_text(encoding="utf-8-sig"))["days"]
        seen = sorted((d for d in days if DAY_FILE.fullmatch(d)), reverse=True)
    except (OSError, ValueError, KeyError, TypeError):
        return [], None
    wanted = _bare(name)
    rows: list[dict] = []
    for day in seen:
        body = days[day]
        if (start and day < start) or (end and day > end) or not isinstance(body, dict):
            continue
        for item in body.get("items") or []:
            who = _bare(str(item.get("person") or "")) if isinstance(item, dict) else ""
            if not who or (who != wanted and who not in known):
                continue
            row = {"day": day}
            for key in ("kind", "sure", "where", "what", "talk"):
                if isinstance(item.get(key), str) and item[key].strip():
                    row[key] = item[key].strip()[:MET_TEXT]
            for key, clock in (("from", item.get("start")), ("to", item.get("end"))):
                if isinstance(clock, str) and _seconds(clock) is not None:
                    row[key] = clock.strip()
            rows.append(row)
    return rows, seen[0] if seen else None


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
        self.opened: tuple[str, tuple, dict] | None = None   # 最後に開いた 1 日の正本（merged 用。全部の日は控えない）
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

    def _open(self, day: str) -> dict | None:
        """その日の正本の全部（最後の 1 日だけ控える）。無い・読めないときは None"""
        if self.folder is None or not DAY_FILE.fullmatch(day):
            return None
        path = self.folder / f"{day}.json"
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            with self.lock:
                if self.opened is not None and self.opened[:2] == (day, stamp):
                    return self.opened[2]
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(body, dict) or not isinstance(body.get("lines"), list):
            return None
        with self.lock:
            self.opened = (day, stamp, body)
        return body

    def merged(self, day: str, start: int, end: int) -> dict | None:
        """start〜end（その日の 0 時からの秒）の正本の行。PLAUD の文と、PLAUD が拾わなかったアプリの行を時刻の順に並べたもの。

        PLAUD の行が MERGE_MIN より少ない・その録音の時刻をアプリに合わせられていないときは None（今までの行で見せる）"""
        body = self._open(day)
        if body is None:
            return None
        recordings = body.get("recordings") or []
        placed = {i for i, r in enumerate(recordings) if isinstance(r, dict) and r.get("clock") == "aligned"}
        rows, used, weak = [], set(), 0
        for line in body["lines"]:
            if not isinstance(line, dict) or not isinstance(line.get("text"), str):
                continue
            at = _seconds(str(line.get("time") or ""))
            if at is None or not start - MERGE_PAD <= at <= end + MERGE_PAD:
                continue
            plaud = line.get("source") == "plaud"
            if plaud and line.get("rec") not in placed:
                return None        # 時刻の合っていない録音が混ざる所では、別の時間の文を見せてしまう
            if not plaud and line.get("weak"):
                weak += 1          # 聞き取りが弱い行（正本でも文を載せない）
                continue
            out = {"local": line["time"], "speaker": line.get("speaker") or None, "text": line["text"],
                   "from": "plaud" if plaud else "app"}
            voice = str(line.get("plaud_speaker") or "").strip()
            if out["speaker"] is None and voice:
                if NUMBERED.fullmatch(voice):
                    out["voice"] = voice                    # だれかは分からないが、同じ録音の中で同じ番号なら同じ声
                else:
                    out["speaker"] = records.SELF_NAME      # PLAUD が持ち主と名付けた声
            if line.get("conflict_with"):
                out["unsure"] = True
            if isinstance(line.get("self_off"), dict) and out["speaker"] is None:
                out["speaker_was"] = line["self_off"].get("was") or records.SELF_NAME
            if line.get("speaker_maybe") and str(out["speaker"] or "").startswith("人物"):     # 後から「自分」に直った行には添えない
                out["speaker_maybe"] = line["speaker_maybe"]     # 2026-12-26: 声の近さで、たぶんこの人（母艦の正本の印）
            rows.append(out)
            if plaud:
                used.add(line["rec"])
        if sum(1 for r in rows if r["from"] == "plaud") < MERGE_MIN:
            return None
        return {"lines": rows, "recordings": [f"{day}|plaud|{i}" for i in sorted(used)], "weak": weak}

    def count(self, day: str, start: int, end: int) -> int:
        """start〜end（その日の 0 時からの秒）にある正本の行の数（PLAUD もアプリも。聞き取りが弱い行は数えない）"""
        body = self._open(day)
        return sum(1 for line in (body["lines"] if body else []) if isinstance(line, dict) and not line.get("weak")
                   and (at := _seconds(str(line.get("time") or ""))) is not None and start <= at < end)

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
