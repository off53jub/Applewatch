"""PLAUD の録音も「意味で探す」に出す・その日に録れていない時間を一言添える（2026-12-26・読むだけ）。

1. PlaudMeaning — 母艦の PLAUD の文は、mothersearch.py がもう意味の索引（semantic.db の mother_chunks）に置いている。
   使っていたのは Mac・iPhone からの質問（askmother.py）だけで、MCP の search_meaning は見ていなかった。
   同じ索引を読むだけで探し、録音ごとに 1 つ（近い順）にする。新しい索引もファイルも作らない。
   正本（digests/canonical）に同じ文があれば、その時刻と、get_conversation で開ける id（日|plaud|番号）を付ける。
2. unrecorded — 1 日だけを指した問いのとき、その日の録れていない時間（母艦の state/capture_gaps.json）を返す。
   録れているもの（PC が預かっている・声が無かっただけ）と、PLAUD などの文がある時間は「録れていない」と言わない。

PLAUD の行には職場の印が無いので、--exclude-work のときは呼ばない（lifelog_mcp.py が見る）。
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from pathlib import Path

import numpy as np

import records
import semantic

RECORDINGS = 5            # 出す録音の数
TEXT = 240                # 1 つに出す字の数
PROBE = 12                # 正本の行と同じ文かを見る字の数
GAP_LINES = 3             # 録れていないはずの時間に、文がこれだけあれば「録れていない」とは言わない
RECORDED = ("PC が預かっている", "録音中だったが文字が無い")   # 録れてはいる（文字が無いだけ）


def _bare(text: str) -> str:
    return re.sub(r"[\W_]+", "", records.fold(text))


class PlaudMeaning:
    """index は lifelog_mcp.ReadOnlyIndex（semantic.db を読むだけで開く）。lines は askwide.PlaudLines"""

    def __init__(self, index, lines) -> None:
        self.index = index
        self.lines = lines
        self.lock = threading.Lock()
        self.stamp: tuple | None = None
        self.rows: list[tuple[int, str, str]] = []      # (rowid, 日, ファイル)
        self.days = np.array([], dtype="U10")
        self.matrix = np.zeros((0, 0), dtype="<f2")

    def _load(self, db) -> None:
        stamp = db.execute("SELECT COUNT(*), MAX(indexed_at) FROM mother_files WHERE source='plaud'").fetchone()
        if stamp == self.stamp:
            return
        rows = db.execute("SELECT rowid, day, path, vec FROM mother_chunks WHERE source='plaud' AND model=?",
                          (self.index.model,)).fetchall()
        size = len(rows[0][3]) if rows else 0
        rows = [r for r in rows if len(r[3]) == size]
        self.matrix = np.frombuffer(b"".join(r[3] for r in rows), dtype="<f2").reshape(len(rows), size // 2) if rows \
            else np.zeros((0, 0), dtype="<f2")
        self.rows = [r[:3] for r in rows]
        self.days = np.array([r[1] for r in rows], dtype="U10")
        self.stamp = stamp

    def search(self, query: str, start: str | None, end: str | None, limit: int = RECORDINGS) -> list[dict]:
        """問いに近い録音（近い順）。索引に PLAUD の表がまだ無ければ空"""
        with self.lock, self.index.connect() as db:
            try:
                self._load(db)
            except sqlite3.OperationalError:
                return []      # 母艦の索引がまだ無い
            if not self.rows:
                return []
            vector = semantic.normalize(self.index.embedder.embed([query]))[0]
            if len(vector) != self.matrix.shape[1]:
                return []
            mask = np.ones(len(self.rows), dtype=bool)
            if start:
                mask &= self.days >= start
            if end:
                mask &= self.days <= end
            at = np.flatnonzero(mask)
            scores = self.matrix[at].astype(np.float32) @ vector
            out: list[dict] = []
            seen: set[str] = set()
            for i in np.argsort(-scores, kind="stable"):
                rowid, day, path = self.rows[at[i]]
                if path in seen:
                    continue
                seen.add(path)
                got = db.execute("SELECT text FROM mother_chunks WHERE rowid=? AND path=?", (rowid, path)).fetchone()
                if got is None:
                    continue
                item = {"day": day, "title": re.sub(r"^\d{2}_", "", Path(path).stem), "text": got[0][:TEXT],
                        "score": round(float(scores[i]), 4)}
                item.update(self._place(day, got[0]))
                if "conversation" not in item:
                    item["text"] = got[0]   # 正本の無い古い日は開けないので、まとまりの文を全部（600 字まで）
                if item.get("conversation") in seen:
                    continue   # 同じ録音が別の名前のファイルでもう 1 つある
                if "conversation" in item:
                    seen.add(item["conversation"])
                out.append(item)
                if len(out) >= limit:
                    break
        return out

    def _place(self, day: str, text: str) -> dict:
        """その文が、正本のどの録音のいつの行か（文が同じ行で見る。分からなければ空）"""
        want = _bare(text)
        votes: dict = {}
        for row in self.lines.day(day):
            head = _bare(row["text"])[:PROBE]
            if len(head) == PROBE and head in want:
                votes.setdefault(row["rec"], []).append(row["time"])
        if not votes:
            return {}
        rec = max(votes, key=lambda r: len(votes[r]))
        return {"local": votes[rec][0], "conversation": f"{day}|plaud|{rec}"}


# MARK: - 録れていない時間


def _minutes(clock: object) -> int | None:
    match = re.match(r"(\d{1,2}):(\d{2})", str(clock or ""))
    return int(match[1]) * 60 + int(match[2]) if match else None


def unrecorded(base: Path | None, lines, day: str) -> list[str]:
    """その日の録れていない時間（「13:05〜14:20」）。表に無い日・読めないときは空（録れていたとは言わない）"""
    if base is None:
        return []
    try:
        days = json.loads((Path(base) / "state" / "capture_gaps.json").read_text(encoding="utf-8-sig"))["days"]
        gaps = [g for d in days if d.get("day") == day for g in d.get("gaps") or []]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    out = []
    for gap in gaps:
        start, end = _minutes(gap.get("start")), _minutes(gap.get("end"))
        if start is None or end is None or gap.get("reason") in RECORDED:
            continue
        if lines.count(day, start * 60, end * 60) < GAP_LINES:
            out.append(f"{gap['start']}〜{gap['end']}")
    return sorted(out)
