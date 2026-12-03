"""LifeLog PC: PLAUD の話し手の分け方で、記録の行の話し手を付け直す案を数える（s52。2026-12-04）。

本人「まわりの声が全然聞き分けられていない問題どうにかしてほしい」→ 測ると（11/24〜12/3 の職場 7 日）、
記録の 1 人の中に PLAUD では別の人が 3〜4 割混ざり、日によってはほかの人の行の 2〜4 割が「自分（me）」になっていた。
PLAUD はほぼ一日中届くようになったので、その分け方であとから付け直す。**まずは数えるだけ**（本人「つくって」＝
「まず数えるだけで作りますか？」への答え）。記録は変えない。人の名前を変えない・人どうしをまとめない。

決まり（どれも仮）:
- 時刻合わせは plaudmatch / judgecheck と同じ（母艦の archive/plaud の公式の文字起こし・estimate_t0）。
- 記録の行（MIN_CHARS 字以上・写真や動画でない）ごとに、前後 WINDOW 秒の PLAUD の発話のうち、行の 2 文字の組を
  いちばん多く含むものを選ぶ（含む割合が MIN_COVER 以上のときだけ）。
- 「録音 × PLAUD の話し手」ごとに、組になった記録の行の話し手（speakerID）を数え、いちばん多い人が
  MIN_SHARE 以上かつ MIN_LINES 行以上なら、その組の行をその人にする案を作る。決まらない組は案を作らない。
- 2 つの PLAUD の話し手が同じ人になってもよい（PLAUD が 1 人を 2 つに割ることがあるため）。
- 夜（01:00〜05:00・plaudmatch と同じ回）に昨日〜3 日前を数え、quality-daily.json の "speaker_fix"（数だけ）と
  HOME/speaker-fix/<日>.json（行の鍵 audio・offset と、今の id → 案の id。文・名前は書かない）に置く。
- config.json の "speaker_fix": false で止める。
"""

from __future__ import annotations

import bisect
import datetime
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import judgecheck

WINDOW = 25.0       # 行の時刻の前後、何秒の PLAUD の発話と比べるか（仮）
MIN_CHARS = 4       # これより短い行は比べない（相づち）
MIN_COVER = 0.5     # 行の 2 文字の組のうち、PLAUD の発話に含まれる割合の下限（仮）
MIN_SHARE = 0.5     # 組の中でいちばん多い人の割合の下限（仮）
MIN_LINES = 3       # 組の中で話し手の付いた行の数の下限（仮）
BACK_DAYS = 3       # PLAUD は遅れて届くので、何日前まで数え直すか
FOLDER = "speaker-fix"
SELF = "me"
NEW = "new"         # 案の印: 覚えている誰でもない・自分でもない人（付け直すときは新しい人物N にする）
SELF_SPLIT = 0.8    # 自分の行がこれ以上の組は、自分のまま（PLAUD が本人を 2 つに割ったとみる。仮）
OTHER_MIN = 2       # 自分以外で決めるときに要る、その人の行の数（仮）


def record_lines(home: Path, day: str) -> list[dict]:
    """その日の記録の行: {"t", "bg", "media", "key", "id"}（文は比べるためだけに持つ。外に出さない）"""
    try:
        data = json.loads((Path(home) / "records" / f"{day}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out, seen = [], set()
    for conv in (data.get("conversations") or []) if isinstance(data, dict) else []:
        for line in (conv.get("lines") or []) if isinstance(conv, dict) else []:
            if not isinstance(line, dict):
                continue
            try:
                t = datetime.datetime.fromisoformat(str(line["time"]).replace("Z", "+00:00")).timestamp()
            except (KeyError, ValueError, TypeError):
                continue
            key = (str(line.get("audio") or ""), line.get("offset"))
            n = judgecheck.norm(str(line.get("text") or ""))
            if (key, n) in seen:
                continue
            seen.add((key, n))
            sid = line.get("speakerID")
            out.append({"t": t, "n": n, "bg": judgecheck.bigrams(n), "media": bool(line.get("media")),
                        "key": {"audio": key[0], "offset": key[1]}, "id": str(sid) if sid else None})
    return sorted(out, key=lambda x: x["t"])


def timed_recordings(home: Path, base: Path, day: str) -> list[dict]:
    recs = judgecheck.load_officials(base, day)
    if not recs:
        return []
    lines = judgecheck.record_lines(home, day)
    for rec in recs:
        rec["t0"] = judgecheck.estimate_t0(rec["blocks"], lines, rec["hint"])
    return [r for r in recs if r.get("t0") is not None]


def pair(lines: list[dict], recs: list[dict]) -> list[tuple[dict, tuple[int, str]]]:
    """記録の行 → (録音の番号, PLAUD の話し手)"""
    blocks = sorted(((rec["t0"] + b["t"], i, b) for i, rec in enumerate(recs) for b in rec["blocks"] if b["bg"]),
                    key=lambda x: x[0])
    times = [b[0] for b in blocks]
    out = []
    for line in lines:
        if line["media"] or len(line["n"]) < MIN_CHARS or not line["bg"]:
            continue
        lo = bisect.bisect_left(times, line["t"] - WINDOW)
        hi = bisect.bisect_right(times, line["t"] + WINDOW)
        best, cover = None, 0.0
        for _, i, b in blocks[lo:hi]:
            c = len(line["bg"] & b["bg"]) / len(line["bg"])
            if c > cover:
                best, cover = (i, b["spk"]), c
        if best is not None and cover >= MIN_COVER:
            out.append((line, best))
    return out


def decide(pairs: list[tuple[dict, tuple[int, str]]]) -> dict[tuple[int, str], str]:
    """PLAUD の話し手の組 → 案の人（決まった組だけ）。NEW は「覚えている誰でもない・自分でもない人」

    自分（me）は、録音ごとに「自分の行がいちばん多い組」だけにする（ほかの人の声が自分に吸われていたのを
    多数決で追認しないため。11/24・12/2 は多数決だけだと他→自分が増えた）。ただし自分の割合が SELF_SPLIT 以上の組は
    PLAUD が本人を 2 つに割ったとみて自分のままにする。ほかの組では自分の行を数えずに決め、
    ほかの人の行が足りず自分の行が多いだけなら NEW にする。"""
    groups: dict[tuple[int, str], Counter] = defaultdict(Counter)
    for line, group in pairs:
        if line["id"]:
            groups[group][line["id"]] += 1
    self_group: dict[int, tuple[int, str]] = {}
    for group, counts in groups.items():
        best = self_group.get(group[0])
        if counts[SELF] and (best is None or counts[SELF] > groups[best][SELF]):
            self_group[group[0]] = group
    out = {}
    for group, counts in groups.items():
        labeled = sum(counts.values())
        if labeled < MIN_LINES:
            continue
        mine = counts[SELF]
        if self_group.get(group[0]) == group or mine / labeled >= SELF_SPLIT:
            who, k = counts.most_common(1)[0]
            if k / labeled >= MIN_SHARE:
                out[group] = who
            continue
        others = Counter({k: v for k, v in counts.items() if k != SELF})
        if others:
            who, k = others.most_common(1)[0]
            if k >= OTHER_MIN and k / sum(others.values()) >= MIN_SHARE:
                out[group] = who
                continue
        if mine / labeled >= MIN_SHARE:
            out[group] = NEW
    return out


def day_fix(home: Path, base: Path, day: str) -> tuple[dict, list[dict]]:
    """(数, 行ごとの案)。数は {"lines", "paired", "groups", "decided", "change", "none_to", "me_to_other",
    "other_to_me", "other_to_other", "me_to_new", "other_to_new", "plaud_people", "record_people", "recordings"}"""
    recs = timed_recordings(Path(home), Path(base), day)
    lines = record_lines(Path(home), day) if recs else []
    pairs = pair(lines, recs) if recs else []
    target = decide(pairs)
    stats = Counter()
    proposals = []
    for line, group in pairs:
        to = target.get(group)
        if to is None or to == line["id"]:
            continue
        old = line["id"]
        kind = "none_to" if old is None else "other_to_me" if to == SELF else "me_to_new" if old == SELF and to == NEW \
            else "me_to_other" if old == SELF else "other_to_new" if to == NEW else "other_to_other"
        stats[kind] += 1
        proposals.append({**line["key"], "from": old, "to": to, "recording": group[0], "plaud": group[1]})
    groups = {g for _, g in pairs}
    out = {"lines": len(lines), "paired": len(pairs), "groups": len(groups), "decided": len(target),
           "change": len(proposals), "none_to": stats["none_to"], "me_to_other": stats["me_to_other"],
           "other_to_me": stats["other_to_me"], "other_to_other": stats["other_to_other"],
           "me_to_new": stats["me_to_new"], "other_to_new": stats["other_to_new"],
           "plaud_people": len(groups), "record_people": len({l["id"] for l, _ in pairs if l["id"]}),
           "recordings": len(recs)}
    return out, proposals


def write_proposals(home: Path, day: str, stats: dict, proposals: list[dict]) -> Path:
    folder = Path(home) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"day": day, "stats": stats, "proposals": proposals}, ensure_ascii=False),
                   encoding="utf-8")
    os.replace(tmp, path)
    return path


def nightly(home: Path, base: Path | None, today: datetime.date, update_day, config: dict | None = None) -> dict:
    """昨日〜3 日前を数える。書いた日 → 数"""
    if (config or {}).get("speaker_fix") is False or base is None or not Path(base).is_dir():
        return {}
    out = {}
    for back in range(1, BACK_DAYS + 1):
        day = (today - datetime.timedelta(days=back)).isoformat()
        stats, proposals = day_fix(home, base, day)
        if not stats["recordings"] and back != 1:
            continue
        update_day(home, day, {"speaker_fix": stats})
        if stats["recordings"]:
            write_proposals(home, day, stats, proposals)
        out[day] = stats
    return out


def summary(got: dict) -> str:
    """記録（log.txt）に書く 1 行（数だけ）"""
    if not got:
        return "PLAUD の分け方での話し手の付け直し案: 数えられる日がありません"
    parts = []
    for day, s in got.items():
        if not s.get("paired"):
            parts.append(f"{day[5:]} —")
            continue
        parts.append(f"{day[5:]} 組{s['paired']}行のうち{s['change']}行（自分→他 {s['me_to_other']}・自分→新 "
                     f"{s['me_to_new']}・他→自分 {s['other_to_me']}・他→他 {s['other_to_other']}・他→新 "
                     f"{s['other_to_new']}・無し→有り {s['none_to']}）")
    return "PLAUD の分け方での話し手の付け直し案（数えるだけ）: " + "・".join(parts)
