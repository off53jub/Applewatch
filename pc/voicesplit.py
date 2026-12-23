"""LifeLog PC: 1 つの声（名前の無い人物N）に 2 人が混ざっているのを見つけて、2 つの声に分ける案を出す（2026-12-15）。

なぜ: 同じ机で話していた 2 人（男の人と女の人）が、1 つの人物N にまとめられていた。splitcand.py の決まりは
「両方の群が同じ音声に出る＝同じ人の声の揺れ」とみなして候補にしない（mixed の決まり）。2 人が同じ場面で
かわるがわる話すときは、その決まりが逆に働く。2026-12-15 に本物の 1 件で測ると、声の特徴の 2-means は
2 人をきれいに分けられず（2 群の片方に男女が混ざる）、声の高さ（F0）ははっきり 2 つの山に分かれた。

見つけ方（名前の無い人物N だけ。自分・名前のある人は見ない。直近 window_days 日。しきい値はすべて仮）:
1. 声の特徴のある行が min_items 以上ある人物N だけ。splitcand の 2-means の近さ（centroid_cos）が max_km_cos 以下のものだけ
   （声の特徴にも、ある程度の分かれがあること。軽い下見で、重い高さの測りを減らす）。
2. その人の行の声の高さ（行ごとの中央値。voicetone.pitch_track）を測り、半音の目盛りで 2 つに分ける（いちばん分かれる切れ目）。
3. 次がそろったときだけ「2 人」とみなす:
   ・2 つの山の真ん中の差が min_gap_st 半音以上・分かれ具合（eta）が min_eta 以上
   ・低い山が low_max_hz 以下・高い山が high_min_hz 以上（男の人と女の人くらいの差）
   ・高さで分けた 2 群の声の特徴の真ん中どうしの近さが max_pitch_cos 以下（同じ人の裏返り・高さの取り違えでは近いまま）
   ・どちらの群も min_lines 行以上・小さいほうが min_share 以上
   ・同じ音声に両方の群が出る割合が min_both 以上で、続く行で群が入れ替わる割合が min_turn 以上（かわるがわる話している）
4. 分け方: 高さを測れた行は、切れ目のどちら側かで分ける。行の少ないほうの群を「新しい人物」に移す案にする。
   高さを測れなかった行は、元の人物N のまま（動かさない）。

本人が「2 人以上が混ざっている」を押したとき（POST /voice-split {"speaker_id": "<番号>"}）は、ゆるい決まりで分ける:
高さの差が ask_gap_st 以上なら高さで、そうでなければ声の特徴の 2-means（mixed の決まりなし）で。どちらの群も
ask_min_lines 行以上のときだけ。足りなければ status "too_few"（アプリは元の問いを戻す）。

PC は記録の話し手を書き換えない。分けるのはアプリ（本人の端末）で、アプリが元に戻せる形で直す（新しい人物N を作り、
移す行だけをその人にする。「元に戻す」で行を戻し、作った人物N を消す）。名前は付けない・付け替えない・まとめない。

重い所（音声を読んで高さを測る）は voices.heavy_ok の時間だけ・1 回 budget_s 秒まで。言語モデル・外への通信はない。
置き場所: HOME/speaker-split/voice-split.json（GET /voice-split）・頼み HOME/speaker-split/voice-split-asks.json。
記録（log.txt）には数だけ（人名・文・番号は書かない）。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

import splitcand
import voicetone

FOLDER = splitcand.FOLDER
FILE = "voice-split.json"
ASKS = "voice-split-asks.json"
VERSION = 2  # 2（2026-12-23）: 行の時刻の形を直した。前の版で「見た」声は、1 回だけ見直す
POSTS = ("/voice-split",)
GETS = ("/voice-split",)
FEATURE = "voicesplit"
UNNAMED = re.compile(r"u:(\d{1,12})")

DEFAULTS = {
    "_note": "仮（2026-12-15）。測った数は PR の説明。直すのは本人かまとめ役（config.json の \"voice_split\"）",
    "enabled": True,
    "window_days": 14,
    "min_items": 40,          # 仮: 声の特徴のある行がこれ未満の人物N は見ない
    "max_km_cos": 0.60,       # 仮: 声の特徴の 2-means の真ん中どうしの近さ（下見）
    "pitch_lines": 400,       # 1 人で高さを測る行の上限（多いときは均して選ぶ）
    "min_gap_st": 8.5,        # 仮: 2 つの高さの山の差（半音）。2026-12-15 測り: 2 人の 1 件 9.6・1 人の声は 7.9 まで
    "min_eta": 0.60,          # 仮: 高さの分かれ具合（0〜1。群の間のばらつき÷全体のばらつき）。1 人でも 0.64〜0.71 あり、見分けには弱い
    "low_max_hz": 165.0,      # 仮: 低い山の真ん中
    "high_min_hz": 200.0,     # 仮: 高い山の真ん中（2 人の 1 件 229 Hz・1 人の声は 190 Hz まで）
    "max_pitch_cos": 0.85,    # 仮: 高さで分けた 2 群の声の特徴の近さ
    "min_lines": 15,          # 仮: どちらの群も（高さを測れた行）
    "min_share": 0.15,        # 仮: 小さいほうの群の割合
    "min_both": 0.30,         # 仮: 両方の群が出る音声の割合
    "min_turn": 0.25,         # 仮: 続く行で群が入れ替わる割合
    "min_turn_pairs": 10,
    "ask_gap_st": 5.0,        # 仮: 本人が押したとき、高さで分ける差
    "ask_min_lines": 5,       # 仮: 本人が押したとき、どちらの群もこの行数以上
    "samples": 3,
    "max_items": 20,
    "keep_days": 14,          # 案を置いておく日数（アプリが当てたかどうかは、アプリが id で覚える）
    "budget_s": 120.0,        # 仮: 1 回で音声を読む秒の上限
    "min_gap_hours": 1.0,     # 仮: 自動の見つけ直しの間隔（見た声は行が増えるまで見直さないので、短くてよい）
    "recheck_lines": 20,      # 仮: 見た声は、行がこれだけ増えたら見直す
}
RATE = voicetone.RATE
MIN_SECONDS = 0.5
MAX_SECONDS = 12.0
MIN_FRAMES = 10
TEXT_HEAD = 40
_LOCK = threading.Lock()
_RUN = threading.Lock()


def settings(config: dict | None) -> dict:
    out = dict(DEFAULTS)
    mine = (config or {}).get("voice_split")
    if isinstance(mine, dict):
        out.update({k: v for k, v in mine.items() if k in DEFAULTS and not k.startswith("_")})
    return out


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# MARK: - 声の高さ


def clip_pitch(samples: np.ndarray, start: float, end: float) -> float | None:
    """1 行の声の高さ（Hz。声のある窓の中央値）。短い・声の窓が少ないときは None"""
    a = int(max(0.0, start) * RATE)
    b = int(min(end, start + MAX_SECONDS, samples.size / RATE) * RATE)
    if b - a < int(MIN_SECONDS * RATE):
        return None
    track = voicetone.pitch_track(samples[a:b])
    return float(np.median(track)) if track.size >= MIN_FRAMES else None


def measure_pitch(rows: list[dict], find_audio: Callable[[str], Path | None], load_audio: Callable[[bytes], np.ndarray],
                  limit: int, deadline: float | None = None) -> dict[int, float]:
    """行の番号 → 高さ。行が多いときは均して limit 行まで。音声は 1 つずつ読む（同じ音声の行はまとめて）"""
    order = list(range(len(rows)))
    if len(order) > limit:
        step = len(order) / float(limit)
        order = [order[int(i * step)] for i in range(limit)]
    by_audio: dict[str, list[int]] = {}
    for i in order:
        by_audio.setdefault(rows[i]["audio"], []).append(i)
    out: dict[int, float] = {}
    for audio, idx in by_audio.items():
        if deadline is not None and time.time() > deadline:
            break
        path = find_audio(audio)
        if path is None:
            continue
        try:
            samples = load_audio(Path(path).read_bytes())
        except Exception:  # noqa: BLE001 — 読めない音声は飛ばす
            continue
        for i in idx:
            value = clip_pitch(samples, rows[i]["start"], rows[i]["end"])
            if value is not None and value > 0:
                out[i] = value
    return out


def semitones(hz: float) -> float:
    return 12.0 * math.log2(hz / 100.0)


def split_1d(values: list[float]) -> tuple[float | None, float]:
    """いちばん分かれる切れ目（群の間のばらつきが最大）と、その分かれ具合 eta（0〜1）。各群 3 つ以上"""
    x = np.sort(np.asarray(values, dtype=np.float64))
    if x.size < 8:
        return None, 0.0
    total = float(x.var() * x.size)
    if total <= 0:
        return None, 0.0
    best, cut = -1.0, None
    for i in range(3, x.size - 2):
        a, b = x[:i], x[i:]
        between = total - float(a.var() * a.size + b.var() * b.size)
        if between > best:
            best, cut = between, float((x[i - 1] + x[i]) / 2)
    return cut, max(0.0, best / total)


def _center(vectors: np.ndarray, idx: list[int]) -> np.ndarray:
    c = vectors[idx].mean(axis=0)
    return c / np.linalg.norm(c)


def scene_numbers(rows: list[dict], groups: dict[int, int]) -> dict:
    """同じ音声に両方の群が出る割合（both）と、同じ音声の続く行で群が入れ替わる割合（turn・pairs）"""
    by: dict[str, list[tuple[float, int]]] = {}
    for i, g in groups.items():
        by.setdefault(rows[i]["audio"], []).append((rows[i]["start"], g))
    both = switches = pairs = 0
    for seq in by.values():
        if len({g for _, g in seq}) < 2:
            continue
        both += 1
        seq.sort()
        for x, y in zip(seq, seq[1:]):
            pairs += 1
            switches += x[1] != y[1]
    return {"both": both / len(by) if by else 0.0, "turn": switches / pairs if pairs else 0.0, "pairs": pairs}


def pitch_numbers(entry: dict, f0: dict[int, float]) -> dict | None:
    """高さで 2 つに分けた数。測れた行が少なければ None"""
    idx = sorted(f0)
    cut, eta = split_1d([semitones(f0[i]) for i in idx])
    if cut is None:
        return None
    low = [i for i in idx if semitones(f0[i]) <= cut]
    high = [i for i in idx if semitones(f0[i]) > cut]
    if not low or not high:
        return None
    vectors = np.stack(entry["vecs"])
    low_hz = float(np.median([f0[i] for i in low]))
    high_hz = float(np.median([f0[i] for i in high]))
    groups = {**{i: 0 for i in low}, **{i: 1 for i in high}}
    return {"measured": len(idx), "low": low, "high": high, "low_hz": low_hz, "high_hz": high_hz,
            "gap_st": semitones(high_hz) - semitones(low_hz), "eta": eta,
            "pitch_cos": float(_center(vectors, low) @ _center(vectors, high)), **scene_numbers(entry["rows"], groups)}


def why_not(km: dict | None, pn: dict | None, cfg: dict) -> list[str]:
    """自動で分けない理由（空なら分ける）。理由は数の名前だけ"""
    if km is None or km["centroid_cos"] > cfg["max_km_cos"]:
        return ["km_cos"]
    if pn is None:
        return ["pitch"]
    out = []
    sizes = (len(pn["low"]), len(pn["high"]))
    checks = (("gap_st", pn["gap_st"] >= cfg["min_gap_st"]), ("eta", pn["eta"] >= cfg["min_eta"]),
              ("low_hz", pn["low_hz"] <= cfg["low_max_hz"]), ("high_hz", pn["high_hz"] >= cfg["high_min_hz"]),
              ("pitch_cos", pn["pitch_cos"] <= cfg["max_pitch_cos"]), ("lines", min(sizes) >= cfg["min_lines"]),
              ("share", min(sizes) / pn["measured"] >= cfg["min_share"]), ("both", pn["both"] >= cfg["min_both"]),
              ("turn", pn["turn"] >= cfg["min_turn"] and pn["pairs"] >= cfg["min_turn_pairs"]))
    for name, ok in checks:
        if not ok:
            out.append(name)
    return out


# MARK: - 案の形


def _local(moment) -> datetime.datetime | None:
    if not isinstance(moment, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone() if parsed.tzinfo else parsed


def _samples(rows: list[dict], idx: list[int], count: int) -> list[dict]:
    """代表の行（なるべく違う音声から・時刻の順）: {"day", "time"（この PC の時刻 HH:MM:SS）, "text"（40 字まで）}"""
    picked, seen = [], set()
    for i in idx:
        if rows[i]["audio"] in seen or not (rows[i].get("text") or "").strip():
            continue
        seen.add(rows[i]["audio"])
        picked.append(i)
    step = max(1, len(picked) // max(1, count))
    out = []
    for i in picked[::step][:count]:
        when = _local(rows[i].get("time"))
        out.append({"day": when.date().isoformat() if when else rows[i]["day"],
                    "time": when.strftime("%H:%M:%S") if when else None,
                    "text": re.sub(r"\s+", " ", rows[i]["text"]).strip()[:TEXT_HEAD]})
    return out


def item_id(label: str, rows: list[dict]) -> str:
    """同じ声の同じ始まりなら同じ id（作り直しても変わらない。アプリは id で 1 回だけ当てる）"""
    first = min((r.get("time") or "") for r in rows) if rows else ""
    return "vsplit-" + hashlib.sha256((label + "|" + first).encode("utf-8")).hexdigest()[:12]


def make_item(label: str, entry: dict, keep: list[int], move: list[int], numbers: dict, cfg: dict,
              today: datetime.date, asked: bool, by: str) -> dict:
    rows = entry["rows"]
    move = sorted(move, key=lambda i: rows[i].get("time") or "")
    keep = sorted(keep, key=lambda i: rows[i].get("time") or "")
    lines = [{"day": rows[i]["day"], "time": rows[i]["time"]} for i in move if isinstance(rows[i].get("time"), str)]
    out = {"id": item_id(label, rows), "kind": "voice_split", "status": "split", "speaker_id": label[2:],
           "asked": asked, "by": by, "move": lines, "move_count": len(lines), "keep_count": len(keep),
           "keep_samples": _samples(rows, keep, int(cfg["samples"])),
           "move_samples": _samples(rows, move, int(cfg["samples"])),
           "made_on": today.isoformat(),
           "expires": (today + datetime.timedelta(days=int(cfg["keep_days"]))).isoformat(),
           "label": "見立て（仮）"}
    out["numbers"] = {k: round(float(v), 3) for k, v in numbers.items() if isinstance(v, (int, float))}
    return out


def _round(km: dict | None, pn: dict | None) -> dict:
    out = {}
    if km:
        out.update({"km_cos": km["centroid_cos"], "km_mixed": km["mixed"]})
    if pn:
        out.update({k: pn[k] for k in ("low_hz", "high_hz", "gap_st", "eta", "pitch_cos", "both", "turn", "pairs",
                                       "measured")})
    return out


def auto_plan(label: str, entry: dict, cfg: dict, find_audio, load_audio, deadline: float | None,
              today: datetime.date) -> tuple[dict | None, dict]:
    """自動の見つけ方（名前の無い人物N 1 人）。(案か None, 数)"""
    km = splitcand.measure(entry)
    if km["centroid_cos"] > cfg["max_km_cos"]:
        return None, {"why": ["km_cos"], **_round(km, None)}
    f0 = measure_pitch(entry["rows"], find_audio, load_audio, int(cfg["pitch_lines"]), deadline)
    pn = pitch_numbers(entry, f0) if len(f0) >= 2 * int(cfg["min_lines"]) else None
    reasons = why_not(km, pn, cfg)
    numbers = {"why": reasons, **_round(km, pn)}
    if reasons:
        return None, numbers
    keep, move = (pn["high"], pn["low"]) if len(pn["low"]) < len(pn["high"]) else (pn["low"], pn["high"])
    keep = keep + [i for i in range(len(entry["rows"])) if i not in f0]  # 高さを測れなかった行は元のまま
    return make_item(label, entry, keep, move, _round(km, pn), cfg, today, asked=False, by="pitch"), numbers


def ask_plan(label: str, entry: dict | None, cfg: dict, find_audio, load_audio, deadline: float | None,
             today: datetime.date) -> dict:
    """本人が「2 人以上が混ざっている」を押した声（ゆるい決まり。mixed の決まりは使わない）"""
    least = int(cfg["ask_min_lines"])
    if entry is None or len(entry["vecs"]) < 2 * least:
        return {"status": "too_few"}
    pn = None
    if load_audio is not None:
        f0 = measure_pitch(entry["rows"], find_audio, load_audio, int(cfg["pitch_lines"]), deadline)
        pn = pitch_numbers(entry, f0) if len(f0) >= 2 * least else None
    if pn and pn["gap_st"] >= cfg["ask_gap_st"] and min(len(pn["low"]), len(pn["high"])) >= least:
        keep, move = (pn["high"], pn["low"]) if len(pn["low"]) < len(pn["high"]) else (pn["low"], pn["high"])
        measured = set(pn["low"]) | set(pn["high"])
        keep = keep + [i for i in range(len(entry["rows"])) if i not in measured]
        return make_item(label, entry, keep, move, _round(None, pn), cfg, today, asked=True, by="pitch")
    km = splitcand.measure(entry)
    groups = [[i for i, a in enumerate(km["assign"]) if a == k] for k in (0, 1)]
    if min(len(g) for g in groups) < least:
        return {"status": "too_few"}
    keep, move = (groups[1], groups[0]) if len(groups[0]) < len(groups[1]) else (groups[0], groups[1])
    return make_item(label, entry, keep, move, _round(km, pn), cfg, today, asked=True, by="voice")


# MARK: - 頼み（POST /voice-split）


def valid_number(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 12 and value.isascii() and value.isdigit()


def add_ask(home: Path, number: str, now: datetime.datetime | None = None) -> bool:
    """頼みを足す（同じ番号のまだの頼みがあれば足さない）"""
    path = Path(home) / FOLDER / ASKS
    with _LOCK:
        asks = _read(path)
        asks = asks if isinstance(asks, list) else []
        if any(isinstance(a, dict) and a.get("speaker_id") == number and not a.get("done") for a in asks):
            return False
        at = (now or datetime.datetime.now().astimezone()).isoformat(timespec="seconds")
        asks.append({"speaker_id": number, "at": at})
        _write(path, asks[-50:])
    return True


def http_post(handler, home: Path, log: Callable[[str], None]) -> bool:
    """POST /voice-split {"speaker_id": "<番号>"}。受けたら True（すぐには分けない。重い所の時間に）"""
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0 or length > 2048:
        handler.send_json(400, {"error": "中身の大きさが正しくありません"})
        return False
    try:
        body = json.loads(handler.rfile.read(length).decode("utf-8"))
        number = body["speaker_id"]
        if not valid_number(number):
            raise ValueError
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        handler.send_json(400, {"error": "{speaker_id: \"番号\"} の形で送ってください"})
        return False
    added = add_ask(home, number)
    log(f"声を分ける頼み: 受けた（新しく {int(added)}）")
    handler.send_json(200, {"ok": True, "queued": True})
    return True


# MARK: - 動かす


def _labels(home: Path, store, cfg: dict, today: datetime.date) -> dict[str, dict]:
    days = [(today - datetime.timedelta(days=i)).isoformat() for i in range(int(cfg["window_days"]))]
    return splitcand.gather(home, store, days)


def _keep_items(old: list, today: datetime.date) -> list[dict]:
    return [i for i in old if isinstance(i, dict) and (i.get("expires") or "") >= today.isoformat()]


def run(home: Path, store, config: dict | None, log: Callable[[str], None], heavy: bool,
        find_audio: Callable[[str], Path | None] | None, load_audio: Callable[[bytes], np.ndarray] | None,
        today: datetime.date | None = None, force: bool = False) -> dict:
    """頼みを片付け、重い所の時間なら自動の見つけ方もする。数だけを返す（見回りと頼みの糸が重なったら後のほうは休む）"""
    if not _RUN.acquire(blocking=False):
        return {"skipped": "busy"}
    try:
        return _run(home, store, config, log, heavy, find_audio, load_audio, today, force)
    finally:
        _RUN.release()


def _run(home: Path, store, config: dict | None, log: Callable[[str], None], heavy: bool,
         find_audio, load_audio, today: datetime.date | None, force: bool) -> dict:
    cfg = settings(config)
    if not cfg["enabled"]:
        return {"skipped": "stopped"}
    today = today or datetime.date.today()
    home = Path(home)
    target = home / FOLDER / FILE
    asks_path = home / FOLDER / ASKS
    with _LOCK:
        asks = _read(asks_path)
    asks = asks if isinstance(asks, list) else []
    open_asks = [a for a in asks if isinstance(a, dict) and not a.get("done") and valid_number(a.get("speaker_id"))]
    stale = True
    try:
        # 書いた直後は、時計の刻みでファイルの時刻のほうが先になることがある（間隔 0 のときに休んでしまう）
        age = max(0.0, time.time() - target.stat().st_mtime)
        stale = age >= float(cfg["min_gap_hours"]) * 3600
    except OSError:
        pass
    do_auto = force or (heavy and stale)
    if not (heavy or force) or (not open_asks and not do_auto):
        return {"skipped": "not heavy time" if not (heavy or force) else "nothing"}
    deadline = time.time() + float(cfg["budget_s"])
    labels = _labels(home, store, cfg, today)
    old = _read(target)
    items = _keep_items((old or {}).get("items") or [], today) if isinstance(old, dict) else []
    known = {i.get("id") for i in items}
    answered = 0
    broken: list[str] = []  # つまずいた分（エラーの種類だけ）。1 つの声でつまずいても、ほかの声と頼みは進める
    for ask in open_asks:
        label = "u:" + ask["speaker_id"]
        try:
            got = ask_plan(label, labels.get(label), cfg, find_audio, load_audio, deadline, today)
        except Exception as error:  # noqa: BLE001 — 頼みは残す（次の回にもう一度）
            broken.append(type(error).__name__)
            continue
        # 頼みの答えは頼みごとの id（自動の案を戻したあとに頼まれても、アプリが「もう片付けた」と見ないように）
        ask_id = "vsplit-ask-" + hashlib.sha256((label + "|" + str(ask.get("at", ""))).encode("utf-8")).hexdigest()[:12]
        if got.get("status") == "split":
            got["id"] = ask_id
        else:
            got = {"id": ask_id, "kind": "voice_split", "status": got.get("status", "too_few"),
                   "speaker_id": ask["speaker_id"], "asked": True, "made_on": today.isoformat(),
                   "expires": (today + datetime.timedelta(days=int(cfg["keep_days"]))).isoformat()}
        items = [i for i in items if i.get("id") != got["id"]] + [got]
        known.add(got["id"])
        ask["done"] = today.isoformat()
        answered += 1
    found = checked = 0
    # 見た声と、そのときの行の数（行が増えていなければ見直さない。1 回の時間で見きれない分は次の回に）
    seen = old.get("seen") if isinstance(old, dict) and old.get("version") == VERSION else None
    seen = {k: v for k, v in seen.items() if isinstance(v, int) and k in labels} if isinstance(seen, dict) else {}
    if do_auto and find_audio is not None and load_audio is not None:
        for label, entry in sorted(labels.items(), key=lambda kv: -len(kv[1]["vecs"])):
            if not UNNAMED.fullmatch(label) or len(entry["vecs"]) < int(cfg["min_items"]):
                continue  # 自分・名前のある人は見ない（名前を付け替えない）
            if len(entry["vecs"]) < seen.get(label, 0) + int(cfg["recheck_lines"]):
                continue
            if time.time() > deadline:
                break
            checked += 1
            try:
                plan, _numbers = auto_plan(label, entry, cfg, find_audio, load_audio, deadline, today)
            except Exception as error:  # noqa: BLE001 — その声は、行が増えるまで見直さない
                broken.append(type(error).__name__)
                plan = None
            if time.time() <= deadline:
                seen[label] = len(entry["vecs"])  # 時間切れで測りきれなかった声は、次の回にもう一度
            if plan and plan["id"] not in known:
                items.append(plan)
                known.add(plan["id"])
                found += 1
    items = items[-int(cfg["max_items"]):]
    data = {"version": VERSION, "made_on": today.isoformat(),
            "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "thresholds": {**{k: v for k, v in cfg.items() if not k.startswith("_")}, "仮": True},
            "summary": {"checked": checked, "found": found, "asked": answered, "items": len(items), "broken": len(broken)},
            "items": items,
            "seen": seen}
    _write(target, data)
    if answered:
        with _LOCK:
            latest = _read(asks_path)
            latest = latest if isinstance(latest, list) else []
            done = {(a["speaker_id"], a.get("at")) for a in open_asks if a.get("done")}
            for a in latest:
                if isinstance(a, dict) and (a.get("speaker_id"), a.get("at")) in done:
                    a["done"] = today.isoformat()
            _write(asks_path, latest[-50:])
    log(f"声を分ける: 見た {checked}・自動で分ける案 {found}・頼みに答えた {answered}・置いた案 {len(items)}"
        + (f"・つまずいた {len(broken)}（{'・'.join(sorted(set(broken)))}）" if broken else ""))
    return {"checked": checked, "found": found, "asked": answered, "items": len(items), "broken": len(broken)}


def read(home: Path, today: datetime.date | None = None) -> dict:
    """GET /voice-split（流れた案は出さない）"""
    data = _read(Path(home) / FOLDER / FILE)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"available": False, "reason": "まだありません（重い仕事の時間に作ります）"}
    today = today or datetime.date.today()
    return {"available": True, "version": data.get("version", VERSION), "made_on": data.get("made_on"),
            "items": _keep_items(data["items"], today)}
