"""LifeLog PC: 「自分」の札が付いているのに、声が本人と違う行を見つける（2026-12-25）。

アプリは 30〜45 秒の音を 1 本ずつ話し手に分ける。1 本の中の声が 1 人にまとめられると、ほかの人の声まで全部「自分」になる。
2026-12-25 に測ると、「自分」の札の約 3 分の 1 がほかの人の声だった（docs/not-me.md）。

- 記録（records）は書き換えない。「この行の「自分」は外して読む」という一覧を HOME/not-me/<日>.json に置くだけ。
  読む側（記録を探す道具 lifelog_mcp.py・母艦の正本）が重ねる。config.json の "not_me": {"enabled": false} で、どこも元の札に戻る。
- 決め方: voices/<日>.npz にある声の特徴から、マイクと部屋の癖（平均）を引き、本人の声の真ん中との近さを見る。
  引く平均は「その日の全部の区間」と「ほかの日」の 2 通りで、どちらで見ても cut 未満の「自分」の行だけを外す。
  その日の平均だけだと、一日中ひとりで話していた日に、本人の声が平均になってしまい、本人の行を外す（2026-11-27 の記録で 229 行中 60 行）。
  ほかの日の平均だけだと、マイクが替わった日に全部がずれる。
- 本人の声の真ん中: PLAUD が本人と名付けた発話（母艦の正本 digests/canonical の plaud_speaker が「話者N」でないもの）と
  重なる区間の平均。アプリの「自分」の札は使わない（間違いの混ざった札で作ると、間違いを正しいと見てしまう）。
  その日を除いた、ほかの日の分だけで作る。
- 外さない行: PLAUD が本人と言っている時間の行・本人が手で直した行と確かめた行・声を測れていない行
  （ただし、同じ音の測れた「自分」の行が 1 つ残らず外れたときの短い行は、一緒に外す）。
- 1 日の「自分」の行の max_share より多くが外れる日は、測り方がおかしいと見て、その日は外さない（held）。
- 重い所の時間（voices.heavy_ok）だけ。音は開かない・言語モデルは使わない（0 円）。記録（log.txt）には数だけ。
"""

from __future__ import annotations

import datetime
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Callable

import numpy as np

import voices

FOLDER = "not-me"
CENTER_FILE = "center.json"
VERSION = 1
NUMBERED = re.compile(r"(?:話者|話し手|発言者|スピーカー|Speaker)\s*\d+", re.I)
HAND = re.compile(r"手で|手入力|本人")
LABEL = "自分"

DEFAULTS = {
    "enabled": True,
    "cut": 0.10,          # 仮: 本人の声の真ん中との近さがこれ未満なら、本人ではないと見る（12/18 までで選び、12/19〜25 で確かめた）
    "min_seconds": 1.5,   # これより短い区間は、声の特徴がぶれるので単独では決めない（voices.CLIP_MIN と同じ）
    "min_day": 40,        # その日の平均を引くのに要る区間の数
    "min_center": 40,     # 本人の声の真ん中に要る区間の数（ほかの日の分）
    "min_days": 3,        # ほかの日の平均に要る日数
    "scan_days": 30,      # さかのぼる日数（声の特徴は voices.KEEP_DAYS 日だけある）
    "center_days": 60,    # 真ん中に使う日ごとの控えを残す日数
    "edge_seconds": 1.0,  # 真ん中を作るとき、発話の境目からこれより近い区間は使わない（PLAUD の時刻は 1 秒きざみ）
    "max_share": 0.75,    # 仮: 1 日の「自分」の行のうち、これより多くが外れたら、その日は外さない
    "keep_days": 400,
}


def settings(config: dict | None) -> dict:
    out = dict(DEFAULTS)
    mine = (config or {}).get("not_me")
    if isinstance(mine, dict):
        out.update({k: v for k, v in mine.items() if k in DEFAULTS})
    return out


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _stamp(path: Path | None) -> str:
    try:
        stat = path.stat() if path is not None else None
    except OSError:
        stat = None
    return f"{stat.st_mtime_ns}|{stat.st_size}" if stat else "-"


def _canonical(mother: Path | None, day: str) -> Path | None:
    return Path(mother) / "digests" / "canonical" / f"{day}.json" if mother is not None else None


# MARK: - PLAUD が本人と言っている時間・本人が直した行


def own_spans(mother: Path | None, day: str) -> list[tuple[int, int]]:
    """PLAUD が本人と名付けた発話の [始まり, 終わり)（ミリ秒・早い順）。

    PLAUD は、持ち主の声だけに名前を付け、ほかの人は「話者N」にする。名前が 2 種類以上ある日は、いちばん多い名前だけを使う。
    時刻をアプリの行に合わせてある録音（clock が aligned）だけ"""
    path = _canonical(mother, day)
    data = _read(path) if path is not None else None
    if not data:
        return []
    good = {i for i, r in enumerate(data.get("recordings") or []) if isinstance(r, dict) and r.get("clock") == "aligned"}
    turns: dict[int, list[tuple[int, str]]] = {}
    names: Counter = Counter()
    for line in data.get("lines") or []:
        if not isinstance(line, dict) or line.get("source") != "plaud" or line.get("rec") not in good:
            continue
        who = str(line.get("plaud_speaker") or "").strip()
        try:
            at = int(datetime.datetime.fromisoformat(f"{day}T{line.get('time')}").timestamp() * 1000)
        except ValueError:
            continue
        turns.setdefault(line["rec"], []).append((at, who))
        if who and not NUMBERED.fullmatch(who):
            names[who] += 1
    if not names:
        return []
    owner = names.most_common(1)[0][0]
    out = []
    for rows in turns.values():
        rows.sort(key=lambda r: r[0])
        for i, (at, who) in enumerate(rows):
            if who == owner:
                end = rows[i + 1][0] if i + 1 < len(rows) else at + 15000
                out.append((at, max(at, min(end, at + 30000))))   # 長い空きの手前の発話は、30 秒まで
    return sorted(out)


def _inside(at: float, spans: list[tuple[int, int]], edge: float = 0.0) -> bool:
    return any(a + edge <= at < b - edge for a, b in spans)


def hand_times(home: Path, day: str) -> set[int]:
    """本人が手で直した行・確かめた行の時刻（ミリ秒）。機械の直し（言語モデル・夜の聞き直しなど）は数えない"""
    import records

    data = _read(Path(home) / "records" / f"{day}.json") or {}
    out = set()
    for conversation in data.get("conversations") or []:
        for line in (conversation.get("lines") or []) if isinstance(conversation, dict) else []:
            if not isinstance(line, dict):
                continue
            hand = any(isinstance(h, dict) and HAND.search(str(h.get("by") or "")) for h in line.get("history") or [])
            if hand or line.get("checked") is True:
                try:
                    out.add(records.parse_time(line.get("time"), "time"))
                except ValueError:
                    continue
    return out


# MARK: - 測る


def _middle(seg: dict) -> float:
    return float(seg["line"]["time"]) + (seg["end"] - seg["start"]) * 500.0


def measure(home: Path, store, day: str, cfg: dict) -> tuple[list[dict], np.ndarray | None]:
    """その日の測れた区間と、長さ 1 にそろえた声の特徴（平均はまだ引かない）。足りない日は ([], None)"""
    parsed = store.day(day) if store is not None else None
    if parsed is None:
        return [], None
    vectors = voices.DayStore(home, day).load().vectors
    segs, rows = [], []
    for seg in voices.segments(parsed):
        if seg.get("guessed") or not isinstance(seg["line"].get("time"), int):
            continue   # 終わりを補った区間は、ほかの人の声が入りやすいので使わない
        if seg["end"] - seg["start"] < float(cfg["min_seconds"]):
            continue
        unit = voices._unit(np.asarray(vectors[seg["key"]], dtype=np.float64)) if seg["key"] in vectors else None
        if unit is not None:
            segs.append(seg)
            rows.append(unit)
    if len(rows) < int(cfg["min_day"]):
        return [], None
    return segs, np.stack(rows)


def day_part(segs: list[dict], matrix: np.ndarray | None, spans: list[tuple[int, int]], cfg: dict) -> dict:
    """その日の控え（真ん中と平均の材料）: 全部の区間の平均 mean・PLAUD が本人と名付けた区間の合計 sum と数 n"""
    if matrix is None:
        return {"n": 0, "sum": [], "mean": []}
    edge = float(cfg["edge_seconds"]) * 1000
    pick = [i for i, seg in enumerate(segs) if _inside(_middle(seg), spans, edge)]
    nums = lambda v: [round(float(x), 5) for x in v]  # noqa: E731
    return {"n": len(pick), "sum": nums(matrix[pick].sum(axis=0)) if pick else [], "mean": nums(matrix.mean(axis=0))}


def frames(parts: dict[str, dict], day: str, matrix: np.ndarray, cfg: dict) -> tuple[list[tuple[np.ndarray, np.ndarray]], int]:
    """[(引く平均, 本人の声の真ん中)] を 2 通り（その日の平均・ほかの日の平均）と、真ん中に使った区間の数。足りなければ空"""
    size = matrix.shape[1]
    rows = [p for d, p in parts.items() if d != day and p.get("model") == voices.MODEL and len(p.get("mean") or []) == size]
    owned = [p for p in rows if p.get("n") and len(p["sum"]) == size]
    count = sum(int(p["n"]) for p in owned)
    if count < int(cfg["min_center"]) or len(rows) < int(cfg["min_days"]):
        return [], count
    total = np.sum([np.asarray(p["sum"], dtype=np.float64) for p in owned], axis=0)
    shift = np.sum([np.asarray(p["mean"], dtype=np.float64) * int(p["n"]) for p in owned], axis=0)
    others = np.mean([np.asarray(p["mean"], dtype=np.float64) for p in rows], axis=0)
    out = [(matrix.mean(axis=0), voices._unit(total - shift)), (others, voices._unit(total / count - others))]
    return ([] if any(center is None for _, center in out) else out), count


def closeness(matrix: np.ndarray, pairs: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """区間ごとの、本人の声との近さ（2 通りのうち近いほう。どちらでも遠いときだけ小さくなる）"""
    seen = []
    for mean, center in pairs:
        moved = matrix - mean
        size = np.linalg.norm(moved, axis=1, keepdims=True)
        seen.append((moved / np.where(size > 0, size, 1.0)) @ center)
    return np.max(seen, axis=0)


def judge(parsed: dict, segs: list[dict], sims: np.ndarray, spans: list[tuple[int, int]], hand: set[int], cfg: dict) -> dict:
    """「自分」の行を見て、外す行を返す"""
    cut = float(cfg["cut"])
    off: list[list] = []
    protected = 0
    heard: dict[str, list[bool]] = {}      # 音の名前 → 測れた「自分」の行が外れたか
    known: set[int] = set()
    for seg, near in zip(segs, sims):
        if seg["label"] != voices.SELF_LABEL:
            continue
        when = seg["line"]["time"]
        known.add(when)
        sim = float(near)
        gone = sim < cut
        if gone and (when in hand or _inside(_middle(seg), spans)):
            gone, protected = False, protected + 1
        heard.setdefault(seg["audio"], []).append(gone)
        if gone:
            off.append([when, round(sim, 3)])
    judged = len(known)
    # 測れない短い行: 同じ音の測れた「自分」の行が 1 つ残らず外れたときだけ、一緒に外す
    short = 0
    for conversation in parsed.get("conversations") or []:
        for line in conversation.get("lines") or []:
            when = line.get("time")
            if line.get("speakerID") != voices.SELF_ID or when in known or when in hand or line.get("media") is not None:
                continue
            marks = heard.get(line.get("audio") or "")
            if marks and all(marks) and not _inside(float(when), spans):
                off.append([when, None])
                short += 1
    return {"judged": judged, "short": short, "protected": protected, "off": sorted(off, key=lambda x: x[0])}


def build_day(home: Path, store, mother: Path | None, day: str, parts: dict[str, dict], cfg: dict) -> dict | None:
    segs, matrix = measure(home, store, day, cfg)
    if matrix is None:
        return None
    pairs, count = frames(parts, day, matrix, cfg)
    if not pairs:
        return None
    got = judge(store.day(day), segs, closeness(matrix, pairs), own_spans(mother, day), hand_times(home, day), cfg)
    sure = sum(1 for _, sim in got["off"] if sim is not None)
    held = got["judged"] >= int(cfg["min_day"]) and sure > float(cfg["max_share"]) * got["judged"]
    return {"version": VERSION, "day": day, "model": voices.MODEL, "cut": float(cfg["cut"]), "center_lines": count,
            "judged": got["judged"], "short": got["short"], "protected": got["protected"], "count": len(got["off"]),
            **({"held": True} if held else {}), "off": [] if held else got["off"]}


# MARK: - 見回り


def run(home: Path, store, mother: Path | None, config: dict | None, log: Callable[[str], None], heavy: bool,
        today: datetime.date | None = None) -> dict:
    """直近 scan_days 日を見る。材料（記録・声の特徴・正本・設定）が変わっていない日は飛ばす"""
    cfg = settings(config)
    if not cfg["enabled"]:
        return {"skipped": "stopped"}
    if not heavy:
        return {"skipped": "not heavy time"}
    today = today or datetime.date.today()
    base = Path(home) / FOLDER
    days = [(today - datetime.timedelta(days=i)).isoformat() for i in range(int(cfg["scan_days"]))]
    saved = _read(base / CENTER_FILE) or {}
    limit = (today - datetime.timedelta(days=int(cfg["center_days"]))).isoformat()
    parts = {d: p for d, p in (saved.get("days") or {}).items() if isinstance(p, dict) and d >= limit}
    rule = json.dumps([VERSION, voices.MODEL] + [cfg[k] for k in sorted(cfg)], ensure_ascii=False)
    stamps = {}
    changed = False
    for day in days:
        source = [Path(home) / "records" / f"{day}.json", voices.folder(home) / f"{day}.npz", _canonical(mother, day)]
        if not source[0].is_file() or not source[1].is_file():
            continue
        stamps[day] = "/".join([rule, *(_stamp(p) for p in source)])
        if (parts.get(day) or {}).get("stamp") == stamps[day]:
            continue
        segs, matrix = measure(home, store, day, cfg)
        parts[day] = {"stamp": stamps[day], "model": voices.MODEL, **day_part(segs, matrix, own_spans(mother, day), cfg)}
        changed = True
    if changed or set(parts) != set(saved.get("days") or {}):
        _write(base / CENTER_FILE, {"version": VERSION, "made_on": today.isoformat(), "days": parts})
    pool = sum(int(p.get("n") or 0) for p in parts.values())
    made = {"days": 0, "judged": 0, "off": 0, "held": 0, "pool": pool}
    for day, stamp in stamps.items():
        path = base / f"{day}.json"
        old = _read(path)
        # 真ん中は毎日少しずつ動くので、材料の数が 1 割より多く変わったときにも作り直す
        if old and old.get("stamp") == stamp and abs(pool - int(old.get("pool") or 0)) <= 0.1 * pool:
            continue
        try:
            built = build_day(home, store, mother, day, parts, cfg)
        except Exception as error:  # noqa: BLE001 — 1 日が失敗しても続ける
            log(f"「自分」の声の確かめ: {day} を作れませんでした: {type(error).__name__}")
            continue
        if built is None:
            continue
        _write(path, {**built, "stamp": stamp, "pool": pool})
        made["days"] += 1
        made["judged"] += built["judged"]
        made["off"] += len(built["off"])
        made["held"] += int(bool(built.get("held")))
    old_limit = (today - datetime.timedelta(days=int(cfg["keep_days"]))).isoformat()
    for path in base.glob("????-??-??.json"):
        if path.stem < old_limit:
            path.unlink(missing_ok=True)
    if made["days"]:
        log(f"「自分」の声の確かめ: {made['days']} 日・見た行 {made['judged']}・外した行 {made['off']}・外さなかった日 {made['held']}"
            f"・本人の見本 {pool}")
    return made


# MARK: - 読む側


def stamp(home: Path, day: str) -> str:
    """一覧が変わったかを見る印（読む側の控え用）"""
    return _stamp(Path(home) / FOLDER / f"{day}.json")


def off_times(home: Path, day: str, config: dict | None = None) -> dict[int, float | None]:
    """その日の「自分」を外して読む行（時刻のミリ秒 → 近さ）。止めてあるとき・無いときは空。config が None なら HOME の設定を読む"""
    if config is None:
        config = _read(Path(home) / "config.json")
    if not settings(config)["enabled"] or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return {}
    data = _read(Path(home) / FOLDER / f"{day}.json") or {}
    out = {}
    for item in data.get("off") or []:
        if isinstance(item, list) and len(item) == 2 and isinstance(item[0], int):
            out[item[0]] = item[1]
    return out


def _ms(value) -> int | None:
    """行の時刻をミリ秒に。Store で読んだ行は数、記録のファイルをそのまま読んだ行は文字（"…Z"）なので、両方を受ける"""
    if isinstance(value, int):
        return value
    import records

    try:
        return records.parse_time(value, "time")
    except ValueError:
        return None


def apply(parsed: dict | None, times: dict[int, float | None]) -> int:
    """読んだ記録（写し）の行の「自分」を外す。元の札は speaker_was に残す。外した数"""
    count = 0
    for conversation in (parsed or {}).get("conversations") or [] if times else []:
        for line in conversation.get("lines") or []:
            if isinstance(line, dict) and line.get("speakerID") == voices.SELF_ID and _ms(line.get("time")) in times:
                line["speaker_was"] = line.get("speaker") or LABEL
                line["speaker"], line["speakerID"] = None, None
                count += 1
    return count
