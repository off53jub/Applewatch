"""LifeLog PC: s65 第 2 段（2026-12-08）。声 → 人の新しい決め方（s65voice.py）を、夜に影として回す。

本番の記録（records）・edits・アプリへの口（GET）には何も出さない。書くのは HOME/s65voice/ の下だけ:
- <日>.json: その日の会話ごとの結果（行の鍵 conv・audio・offset と、unit・cluster・decided・person・cands・near）と数
- enroll.npz・enroll.json: 登録の声（人ごと・機械別の平均。本人は 2 つに小分け）と、その作り方の数
人の印は voices.label_of と同じ（"me"・"n:<番号>"）。名前と文は書かない。

流れ（quality.py の夜の流れの最後の段 "s65voice"。01:00〜05:00・新しい区切りが待っていないとき。失敗してもほかの段は止めない）:
1. 登録: 対象の日の前の ENROLL_DAYS 日の voices/<日>.npz（1.5〜20 秒の行の CAM++。新しく測らない）と、記録の札
   （自分・名前のある人）から作り直す。3 秒以上の行だけ。アプリの札が元なので、人ごとに「平均に近い芯」CORE_KEEP の割合だけ使う
2. 単位: その日のアプリの会話を、始まり順に、間が JOIN_GAP_MIN 分以内・同じ機械・同じ場所ならまとめる
3. 単位ごとに s65voice.label_conversation、そのあと日の中で決めない固まりどうしを結ぶ（s65voice.link_day）
4. 数を log.txt に 1 行と quality-daily.json の "s65voice" に（数だけ）
config.json の "voice_s65_shadow": false で止まる（無ければ動く）。
"""

from __future__ import annotations

import datetime
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Callable

import numpy as np

import s65voice
import voices

FOLDER = "s65voice"
CONFIG_KEY = "voice_s65_shadow"
ENROLL_FILE = "enroll.npz"
ENROLL_INFO = "enroll.json"
ENROLL_DAYS = 14        # 登録に使う日（対象の日の前の日から）
ENROLL_MIN_DUR = 3.0    # 登録に使う行の長さ（秒）。固まりを作る行と同じ
CORE_KEEP = 0.8         # 人ごとに平均に近い順で残す割合（調整用で 1.0〜0.5 の差は小さかった。混ざりを減らす向きの 0.8）
SELF_PROTOS = 2
KEEP_DAYS = 30
VERSION = 1


def enabled(config: dict | None) -> bool:
    return (config or {}).get(CONFIG_KEY) is not False


def read_config(home: Path) -> dict:
    try:
        data = json.loads((Path(home) / "config.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def folder(home: Path) -> Path:
    return Path(home) / FOLDER


def dev_of(audio: str) -> str:
    return "watch" if audio.endswith("-w.m4a") else "import" if audio.endswith("-i.m4a") else "phone"


def place_key(place) -> str | None:
    if not isinstance(place, str) or not place.strip():
        return None
    return place.replace("たぶん", "").strip() or None


def _ts(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) / 1000.0 if value > 1e11 else float(value)  # ミリ秒の数でも
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


# MARK: - 単位（となり合う会話をまとめる）


def join_units(convs: list[dict], gap_min: float = s65voice.JOIN_GAP_MIN) -> dict[int, int]:
    """convs: [{conv, start, end（秒）, dev, place}] → 会話の番号 → 単位の番号（始まり順）。
    間が gap_min 分以内で、機械も場所も（分かる範囲で）同じなら、前の単位に入れる"""
    cs = sorted((c for c in convs if c.get("start") is not None and c.get("end") is not None), key=lambda c: c["start"])
    unit: dict[int, int] = {}
    cur, last = -1, None
    for c in cs:
        join = False
        if last is not None:
            join = c["start"] - last["end"] <= gap_min * 60
            if join and last["dev"] and c["dev"] and last["dev"] != c["dev"]:
                join = False
            if join and last["place"] and c["place"] and last["place"] != c["place"]:
                join = False
        if join:
            last["end"] = max(last["end"], c["end"])
            last["dev"] = c["dev"] or last["dev"]
            last["place"] = c["place"] or last["place"]
        else:
            cur += 1
            last = {"end": c["end"], "dev": c["dev"], "place": c["place"]}
        unit[c["conv"]] = cur
    return unit


# MARK: - その日の行


def day_lines(parsed: dict, vectors: dict[str, np.ndarray]) -> tuple[list[dict], list[dict]]:
    """(会話の並び, 行の並び)。テレビなどの声の会話・行は入れない。行は {conv, audio, offset, T, dur, dev, v, app, guess}
    s66: end の無い行は終わりを補って使う（guess=True。特徴は置き場所の「音声|始まり」で補った区間に当たる）"""
    convs, lines = [], []
    for ci, conv in enumerate((voices.with_ends(parsed) or {}).get("conversations") or []):
        if not isinstance(conv, dict) or conv.get("media"):
            continue
        devs: Counter = Counter()
        mine = []
        for line in conv.get("lines") or []:
            if not isinstance(line, dict) or line.get("media") is not None:
                continue
            audio, start, end = line.get("audio"), line.get("offset"), line.get("end")
            if not isinstance(audio, str) or not audio or not _num(start):
                continue
            devs[dev_of(audio)] += 1
            T = _ts(line.get("time"))
            if T is None:
                continue
            dur = float(end) - float(start) if _num(end) and float(end) > float(start) else 0.0
            v = vectors.get(voices.seg_key(audio, start, end)) if _num(end) else None
            if v is not None:
                v = np.asarray(v, np.float32)
                n = float(np.linalg.norm(v))
                v = v / n if n > 0 and np.isfinite(n) else None
            lines.append({"conv": ci, "audio": audio, "offset": round(float(start), 2), "T": T, "dur": dur,
                          "dev": dev_of(audio), "v": v, "app": voices.label_of(line),
                          "guess": bool(line.get(voices.GUESS_FLAG))})
            mine.append(T)
        if not mine:
            continue
        start, end = _ts(conv.get("start")), _ts(conv.get("end"))
        convs.append({"conv": ci, "start": start if start is not None else min(mine),
                      "end": end if end is not None else max(mine),
                      "dev": devs.most_common(1)[0][0] if devs else None, "place": place_key(conv.get("place"))})
    return convs, lines


def _vectors(home: Path, day: str) -> dict[str, np.ndarray]:
    return voices.DayStore(home, day).load().vectors


# MARK: - 登録の声


def build_enroll(home: Path, store, day: str, days: int = ENROLL_DAYS, keep: float = CORE_KEEP) -> tuple[dict, dict]:
    """対象の日の前の days 日の、自分・名前のある人の 3 秒以上の行から登録を作る。(book, 数)"""
    target = datetime.date.fromisoformat(day)
    by: dict[str, list[tuple[np.ndarray, str]]] = {}
    used = []
    for back in range(1, days + 1):
        d = (target - datetime.timedelta(days=back)).isoformat()
        parsed = store.day(d) if store is not None else None
        if parsed is None:
            continue
        vecs = _vectors(home, d)
        if not vecs:
            continue
        used.append(d)
        for x in day_lines(parsed, vecs)[1]:
            label = x["app"]
            if x["v"] is None or x["dur"] < ENROLL_MIN_DUR or not label or not (label == "me" or label.startswith("n:")):
                continue
            by.setdefault(label, []).append((x["v"], x["dev"]))
    vecs, persons, devs = [], [], []
    kept = {}
    for person, rows in by.items():
        V = np.stack([v for v, _ in rows])
        idx = s65voice.core_index(V, keep)
        kept[person] = [len(rows), int(len(idx))]
        for i in idx:
            vecs.append(V[i])
            persons.append(person)
            devs.append(rows[i][1])
    book = s65voice.enroll(np.stack(vecs), persons, devs, s65voice.MIN_ENROLL, {"me": SELF_PROTOS}) if vecs else {}
    stats = {"days": used, "people": len(book.get("any", {})), "lines": sum(v[0] for v in kept.values()),
             "core_lines": sum(v[1] for v in kept.values()), "keep": keep,
             "per_dev": {d: len(m) for d, m in book.items()}}
    return book, stats


def save_enroll(home: Path, book: dict, stats: dict, day: str) -> Path:
    """登録を enroll.npz（行ごとに 機械・人・小分けの番号・特徴）と enroll.json（数）に置く"""
    out = folder(home)
    out.mkdir(parents=True, exist_ok=True)
    keys, rows = [], []
    for dev, people in book.items():
        for person, protos in people.items():
            for k, v in enumerate(np.atleast_2d(protos)):
                keys.append(f"{dev}|{person}|{k}")
                rows.append(np.asarray(v, np.float32))
    target = out / ENROLL_FILE
    part = out / "enroll.part.npz"
    dim = len(rows[0]) if rows else 0
    np.savez(part, keys=np.array(keys, dtype=str), vecs=np.stack(rows) if rows else np.zeros((0, dim), np.float32),
             model=np.array(voices.MODEL))
    os.replace(part, target)
    info = dict(stats, version=VERSION, for_day=day, model=voices.MODEL,
                generated_at=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
    _write_json(out / ENROLL_INFO, info)
    return target


def load_enroll(home: Path) -> dict:
    """enroll.npz → book（無い・型が違えば {}）"""
    try:
        with np.load(folder(home) / ENROLL_FILE, allow_pickle=False) as data:
            if str(data["model"]) != voices.MODEL:
                return {}
            keys = [str(k) for k in data["keys"]]
            vecs = np.asarray(data["vecs"], np.float32)
    except (OSError, KeyError, ValueError):
        return {}
    acc: dict = {}
    for key, v in zip(keys, vecs):
        dev, person, _ = key.rsplit("|", 2)
        acc.setdefault(dev, {}).setdefault(person, []).append(v)
    return {d: {p: np.stack(vs) for p, vs in m.items()} for d, m in acc.items()}


def _write_json(path: Path, data: dict) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(part, path)


# MARK: - 1 日ぶん


def label_day(parsed: dict, vectors: dict[str, np.ndarray], book: dict, day: str,
              day_link: float | None = s65voice.DAY_LINK) -> tuple[list[dict], dict]:
    """その日の行の札と数。記録・ファイルは変えない（純粋）"""
    convs, lines = day_lines(parsed, vectors)
    unit_of = join_units(convs)
    groups: dict[int, list[dict]] = {}
    for x in lines:
        u = unit_of.get(x["conv"])
        if u is not None:
            groups.setdefault(u, []).append(x)
    rows: list[tuple[dict, str | None, bool]] = []
    cents: dict[str, dict] = {}
    for u, ls in sorted(groups.items()):
        ls.sort(key=lambda x: x["T"])
        t0 = ls[0]["T"]
        items = [{"line_id": i, "t": x["T"] - t0, "dur": x["dur"], "dev": x["dev"], "v": x["v"]} for i, x in enumerate(ls)]
        got = s65voice.label_conversation(items, book, tag=f"u{u}", cents_out=cents)
        for x, r in zip(ls, got):
            row = {"conv": x["conv"], "audio": x["audio"], "offset": x["offset"], "unit": u, "cluster": r["cluster"],
                   "decided": r["decided"], "person": r["person"], "cands": r["cands"]}
            if r.get("near"):
                row["near"] = r["near"]
            rows.append((row, x["app"], x["v"] is not None))
    linked = s65voice.link_day(cents, day_link, prefix=day[5:]) if day_link is not None else {}
    for row, _, _ in rows:
        if not row["decided"] and row["cluster"] in linked:
            row["unit_cluster"] = row["cluster"]
            row["cluster"] = linked[row["cluster"]]
    out = [r for r, _, _ in rows]
    decided = [(r, app) for r, app, _ in rows if r["decided"]]
    named_app = [(r, app) for r, app in decided if app == "me" or (app or "").startswith("n:")]
    counts = {
        "convs": len(convs), "units": len(set(unit_of.values())), "lines": len(out),
        "with_voice": sum(1 for _, _, h in rows if h),
        "clusters": len(cents), "day_clusters": len({r["cluster"] for r in out if r["cluster"]}),
        "linked": len(linked),
        "decided": len(decided), "unknown": len(out) - len(decided),
        "cands": sum(1 for r in out if not r["decided"] and r["cands"]),
        "differ": sum(1 for r, app in decided if app != r["person"]),
        "differ_named": sum(1 for r, app in named_app if app != r["person"]),
        "self": sum(1 for r, _ in decided if r["person"] == "me"),
    }
    return out, counts


def run_day(home: Path, store, day: str, book: dict, enroll_stats: dict | None = None) -> dict | None:
    """その日を決めて HOME/s65voice/<日>.json に置く。記録が無ければ None。数を返す"""
    parsed = store.day(day) if store is not None else None
    if parsed is None:
        return None
    started = time.time()
    rows, counts = label_day(parsed, _vectors(home, day), book, day)
    counts["seconds"] = round(time.time() - started, 1)
    counts["people"] = len(book.get("any", {}))
    out = folder(home)
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / f"{day}.json", {
        "version": VERSION, "day": day, "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": voices.MODEL,
        "params": {"join_gap_min": s65voice.JOIN_GAP_MIN, "th": s65voice.TH_AVG, "long": s65voice.LONG,
                   "accept": s65voice.ACCEPT, "self_accept": s65voice.SELF_ACCEPT, "margin": s65voice.MARGIN,
                   "day_link": s65voice.DAY_LINK, "short_accept": s65voice.SHORT_ACCEPT,
                   "enroll_days": ENROLL_DAYS, "core_keep": CORE_KEEP},
        "enroll": enroll_stats or {}, "counts": counts, "lines": rows})
    return counts


def prune(home: Path, today: datetime.date) -> int:
    limit = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    gone = 0
    for path in folder(home).glob("????-??-??.json"):
        if path.stem < limit:
            try:
                path.unlink()
                gone += 1
            except OSError:
                pass
    return gone


def summary(day: str, counts: dict | None) -> str:
    """log.txt に書く 1 行（数だけ）"""
    if counts is None:
        return f"s65 声の影: {day[5:]} 記録なし"
    return (f"s65 声の影: {day[5:]} 会話 {counts['convs']}・単位 {counts['units']}・固まり {counts['clusters']}"
            f"（日の札 {counts['day_clusters']}）・行 {counts['lines']}（声あり {counts['with_voice']}）"
            f"・決めた {counts['decided']}（本人 {counts['self']}）・分からない {counts['unknown']}・候補つき {counts['cands']}"
            f"・アプリの札と食い違い {counts['differ']}（名前のある札と {counts['differ_named']}）・登録 {counts['people']} 人"
            f"・{counts['seconds']} 秒")


def nightly(home: Path, store, today: datetime.date, log: Callable[[str], None], config: dict | None = None,
            update_day: Callable | None = None) -> dict | None:
    """昨日の分。止めてあれば None"""
    if not enabled(config if config is not None else read_config(home)):
        return None
    day = (today - datetime.timedelta(days=1)).isoformat()
    book, stats = build_enroll(home, store, day)
    save_enroll(home, book, stats, day)
    counts = run_day(home, store, day, book, stats)
    log(summary(day, counts))
    if counts is not None and update_day is not None:
        update_day(home, day, {"s65voice": {k: counts[k] for k in ("convs", "units", "clusters", "lines", "decided",
                                                                    "unknown", "cands", "differ")}})
    prune(home, today)
    return counts
