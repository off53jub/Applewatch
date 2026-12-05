"""LifeLog PC: s58（2026-12-05）人ごとの「声の見本」で名前の無い声に「たぶん ◯◯さん」と、日をまたぐ組のしきいの測り直し。

0 円・言語モデルなし・新しく声を測らない（HOME/voices/<日>.npz にある今の特徴を読むだけ）。本人に問いも知らせも増やさない。

なぜ作ったか
------------
1 人とだけ会った場面（母艦の state/met_ledger.json で「会った・確か・始まりと終わりあり・その日に会った人は 1 人だけ」）でも、
アプリは同じ 1 人の声を 1 回の場面で 40 前後の「人物N」に割っていた（2026-12-05 の測り）。人物N の札は当てにならないが、
「その時間にその人といた」は当てになる。そこで札ではなく時間で声を集める。

1. 人ごとの声の見本（夜に 1 回・s29pc.light から。重い時間 00:00〜05:00 だけ・作るのは 1 日 1 回）
   - 場面の時間の、自分でもテレビでもない行の声の特徴（日の平均を引いた voices.gather と同じ形から、さらにその日の自分の声の向きを
     抜いたもの。load_day の説明）を集め、外れを落とす:
     短い行（line_min_sec 未満）・文字起こしの確かさが低い行（conf_min 未満）・話し手が怪しい行（speakerDoubt）・
     「音楽」「拍手・笑い」の印の行の近く（sound_near_sec 秒以内）・自分の声の見本（selflines の見本）に近い行（self_cut 以上）・
     ほかの名前の付いた人の行。残りから場面の主なかたまり（近い半分で 3 回取り直した真ん中）を作り、それから遠い行（trim 未満）も落とす。
   - 行が min_lines 以上・min_seconds 秒以上集まった人だけ見本にする。場面が min_windows（2）以上の人だけ「たぶん」に使う
     （1 回だけの人は、ほかの人と比べるとき（2 番目との差）にだけ使う）。
   - 置き場所: HOME/s58v/voiceprints.json（名前と数の並び。この PC の中だけ・リポジトリにも母艦にも置かない）。
     前の見本は history に 5 回ぶん残す（消さない）。
2. 当たりの測り（毎晩・見本を作るのと同じ回）: 場面を 1 つずつ外して見本を作り直し、外した場面の名前の無い人物N（3 区間以上）に当てる。
   - 当たり: その場面の人と当てた。外れ: 別の人と当てた・母艦の帳で「その日は誰とも会っていない」日の人物N に誰かを当てた。
   - しきい（近さ link・2 番目と自分との差 margin）は、当たりの割合が target_precision（0.9・仮）以上で、当たりが min_checks 以上の
     うち、当てた数のいちばん多い組み合わせ。届かなければその晩は「たぶん」を出さない（安全側）。
3. 「たぶん ◯◯さん」（GET /same-person の "s29_groups" に混ぜる。s52 の同行者と同じ口）
   - 直近 guess_days 日の、名前の無い人物N（その日 3 区間以上）の真ん中が、ある人の見本に link 以上・ほかの人より margin 以上
     近いとき。自分の声の見本に label_self_cut 以上近い人物N には当てない。その人の名前の付いた行と同じ区切りに出た人物N には当てない（iPhone が別の声と分けた）。
   - 形: {"id": "s29g-v…", "labels": ["人物12", …, "見本花子"], "score": 1.5, "seconds", "days": 1}。最後の名前は
     記録の名前のある人の名前そのもの（アプリは「まとまりに入っていた名前のある人」として「たぶん 見本花子さん」を出す。理由は
     「家の PC が同じ声のまとまりに入れていた」）。**押すまで何も変えない**（まとめるのはアプリで本人が押したとき）。
   - 記録にその人の名前の行が 1 つも無い人は出さない（アプリが名前を引けないため）。自分の札・名前のある人の札は触らない。
   - s52 の同行者のまとまりに入っている人物N は出さない。重なる声のかたまりは外す（かたまりの id の見本がずれないように）。
4. 日をまたぐ組のしきい（voices.ACROSS_LINK。2026-11-29 の声の特徴の直し（poolfix1）のあと、組が 1 日 4〜8 → 0〜1 に減った）
   - 確かな組で測り直す: (a) 名前のある人の行（本人が名前を付けた）を、人物N と同じくらいの区間数の「仮の人物N」に切ったもの
     （同じ人で別の日＝同じ・別の人＝違う）、(b) 1 人とだけ会った場面で多く話した人物N（自分の声に近いものは除く。同じ人の別の場面＝同じ・
     別の人の場面＝違う）。越えた組のうち同じ人の組の割合（当たり）が target_precision（0.9）以上で、いちばん低い値。
     幅は LINK_RANGE の中・1 晩に MAX_MOVE まで・材料が足りない晩は前の値（無ければ NEW_ACROSS_LINK）。HOME/s58v/links.json。
   - 2026-12-05 の測り: 当たり 0.9 を守れるのは 0.625 まで（0.65→0.625 で直近 14 日の組 25→33）。組を前の 4〜8/日に戻す 0.45 では
     当たり 0.79。つまり減ったのは「しきいが前の特徴向きだったから」だけではない（仮説: 直した特徴では同じ人の人物N どうしも離れる）。
   - 元の値（0.65）は OLD に控える。config.json の "s58_voices": {"thresholds": "old"} で元に戻す。

止める・戻す（どれも config.json）
- "s58_voices": false … 全部止める（見本を作らない・「たぶん」を出さない・しきいは元の 0.65）。
- "s58_voices": {"guess": false} … 「たぶん」だけ止める（見本と測りは続ける）。
- "s58_voices": {"thresholds": "old"} … 日をまたぐ組のしきいだけ元に戻す。
- 戻す: 何も書き換えていないので、止めれば前のまま。HOME/s58v/ を消せば作ったものも消える（次の晩に作り直す）。
数だけを quality-daily の "s58_voices" と log.txt に（名前・文は書かない）。

2026-12-05 の本物の数（11/08〜12/04・1 人と会った場面 6・使える人 1）: 外して測った当たりは 0.29〜0.33（当てた 12〜17）で目安の 0.9 に
届かない → 既定では「たぶん」は 0 件（安全側で止まる）。場面が増えて当たりが届いた晩から、自動で出始める。

試し: python pc/v58checks_voices.py（作りもの）。本物の数を測る（読むだけ・書かない）:
  python pc/s58voices.py measure --home <HOME> --mother <母艦> [--end YYYY-MM-DD]
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

import voices

FOLDER = "s58v"
PRINTS_FILE = "voiceprints.json"
GUESS_FILE = "guesses.json"
LINKS_FILE = "links.json"
VERSION = 1
CONFIG_KEY = "s58_voices"
JST = datetime.timezone(datetime.timedelta(hours=9))
BAD_SOUNDS = ("音楽", "拍手・笑い")
SCORE = 1.5               # 声のかたまり（近さ 0〜1）より先・s52 の同行者（2.0）より後
GROUP_LABELS = 12         # アプリの S29NGroups.decode の上限（名前を入れて）
GROUPS_MAX = 40           # s29pgroups.GROUPS_MAX と同じ
SERVE_STALE_DAYS = 3
HISTORY = 5
LINK_RANGE = (0.45, 0.75)  # 日をまたぐ組のしきいを動かす幅（仮）
LINK_GRID = tuple(round(0.40 + 0.025 * i, 3) for i in range(19))   # 0.40〜0.85
MARGIN_GRID = (0.0, 0.05, 0.10)
OLD = {"across_link": 0.65}  # voices.py の元の値（2026-11-15・直す前の特徴で決めたもの）
# 2026-12-05 に本物の記録（11/21〜12/04 の名前のある人の仮の人物N 2,709 組・1 人と会った場面の人物N 93 組＋違う人の組）で測って
# 決めた値（仮）: 越えた組の当たり 0.933（0.65 は 0.962・0.45 は 0.79）。まだ測っていないときはこれ
NEW_ACROSS_LINK = 0.625
MAX_MOVE = 0.05           # 1 晩に動かすしきいの幅（仮）

DEFAULTS = {
    "_note": "仮（2026-12-05・s58）。数は PR の説明",
    "enabled": True,           # false で全部止める
    "guess": True,             # false で「たぶん」を出さない
    "thresholds": "new",       # "old" で日をまたぐ組のしきいを元の 0.65 に
    "line_min_sec": 2.0,       # 仮: 見本に使う行の長さ
    "conf_min": 0.15,          # 仮: 文字起こしの確かさ（conf）がこれ未満の行は使わない
    "sound_near_sec": 10.0,    # 仮: 「音楽」「拍手・笑い」の印の行からこの秒数の中の行は使わない
    "self_cut": 0.45,          # 仮: 自分の声の見本との近さ（日の平均を引く前）がこれ以上の行は使わない
    "label_self_cut": 0.60,    # 仮: 人物N の真ん中（引く前）が自分の声の見本にこれ以上近ければ当てない（12/5: 自分の行の 6 区間の束は 95% が 0.53 以上・中央 0.74、人物N は中央 0.50）
    "keep_share": 0.5,         # 主なかたまりを取り直すとき残す近い行の割合
    "trim": 0.30,              # 仮: 主なかたまりの真ん中との近さがこれ未満の行は使わない
    "window_max_lines": 200,   # 1 つの場面から見本に使う行の上限（長い場面だけに寄らないように）
    "min_lines": 30,           # 仮: 見本に要る行の数
    "min_seconds": 90.0,       # 仮: 見本に要る秒
    "min_windows": 2,          # 仮: 「たぶん」に使う人の場面の数（1 回だけの人は当たりを測れない）
    "max_age_days": 90,        # 見本に使う場面の古さ
    "min_clips": 3,            # 仮: 当てる人物N のその日の区間の数
    "target_precision": 0.9,   # 仮: 当たりの割合
    "min_checks": 10,          # 仮: 当たりの数（外した場面で）
    "guess_days": 7,           # 「たぶん」を出す日数（アプリの名前付けの山の 7 日）
    "dominant_min": 8,         # 仮: しきいの測りで「場面で多く話した人物N」とみなす区間の数
    "pair_min": 20,            # 仮: しきいを決めるのに要る同じ人の組・違う人の組の数
    "budget_sec": 600.0,       # 1 晩に使う時間の上限
}

_lock = threading.Lock()


class S:
    home: Path | None = None
    built_day: str | None = None
    applied: dict = {}


# MARK: - 設定・置き場所


def settings(config: dict | None) -> dict:
    out = dict(DEFAULTS)
    mine = (config or {}).get(CONFIG_KEY)
    if mine is False:
        out["enabled"] = False
    elif isinstance(mine, dict):
        out.update({k: v for k, v in mine.items() if k in DEFAULTS and not k.startswith("_")})
    return out


def folder(home: Path) -> Path:
    return Path(home) / FOLDER


def _read(path: Path, default=None):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data


def _write(path: Path, body) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(part, path)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _unit_rows(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return m / n


def _unit(v) -> np.ndarray | None:
    return voices._unit(np.asarray(v, dtype=np.float64))


# MARK: - 母艦の帳（読むだけ）


def _bare(name: str) -> str:
    return re.sub(r"[（(].*?[)）]|さん|くん|ちゃん|様|\s", "", name or "").strip()


def _hm(day: str, text: str) -> int | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(text or "").strip())
    if not m:
        return None
    d = datetime.date.fromisoformat(day)
    moment = datetime.datetime(d.year, d.month, d.day, tzinfo=JST) + datetime.timedelta(hours=int(m[1]), minutes=int(m[2]))
    return int(moment.timestamp() * 1000)


def ledger(base: Path | None) -> dict:
    data = _read(Path(base) / "state" / "met_ledger.json", {}) if base is not None else {}
    days = (data or {}).get("days")
    return days if isinstance(days, dict) else {}


def windows_from(days: dict, today: datetime.date, max_age: int) -> list[dict]:
    """1 人とだけ会った場面: [{"day","start","end"(ms),"person"}]。会った・確か・始まりと終わりあり・その日に会った人が 1 人だけ"""
    limit = (today - datetime.timedelta(days=max_age)).isoformat()
    out = []
    for day, entry in sorted(days.items()):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day)) or day < limit or day > today.isoformat():
            continue
        items = [x for x in (entry or {}).get("items") or [] if isinstance(x, dict)]
        met = {str(x.get("person") or "").strip() for x in items if x.get("kind") == "会った"} - {""}
        if len(met) != 1:
            continue
        for x in items:
            if x.get("kind") != "会った" or x.get("sure") != "確か":
                continue
            start, end = _hm(day, x.get("start")), _hm(day, x.get("end"))
            if start is None or end is None:
                continue
            if end <= start:  # 0 時をまたぐ: その日の記録の中だけ（24:00 まで）
                end = _hm(day, "23:59") + 59999
            out.append({"day": day, "start": start, "end": end, "person": str(x["person"]).strip()})
    return out


def no_meet_days(days: dict) -> set[str]:
    """帳で「誰とも会っていない」と分かる日（項目はあるが会ったが 0）"""
    out = set()
    for day, entry in days.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("items"), list):
            continue
        if not any(isinstance(x, dict) and x.get("kind") == "会った" for x in entry["items"]):
            out.add(str(day))
    return out


def name_order(person: str, base: Path | None) -> list[str]:
    """帳の名前の言い方（さん等を取ったもの）を、アプリの名前 → 呼び名 → 帳の名前 → 別名の順に
    （人物の対応表は s52companion.people_rows。母艦の state/people-index.md を読むだけ）"""
    order = []
    try:
        import s52companion

        row = s52companion.find_row(person, s52companion.people_rows(base))
    except Exception:  # noqa: BLE001
        row = None
    if row:
        order += [_bare(row.get("app") or ""), _bare(row.get("call") or "")]
    order.append(_bare(person))
    if row:
        order += sorted(_bare(x) for x in row.get("names") or ())
    out = []
    for k in order:
        if k and k not in out:
            out.append(k)
    return out


def name_keys(person: str, base: Path | None) -> set[str]:
    return set(name_order(person, base))


# MARK: - 1 日ぶんの声の特徴


def _bad_sound(value) -> bool:
    if isinstance(value, str):
        return any(s in value for s in BAD_SOUNDS)
    if isinstance(value, (list, tuple)):
        return any(_bad_sound(x) for x in value)
    if isinstance(value, dict):
        return any(_bad_sound(x) for x in value.values())
    return False


def load_day(home: Path, store, day: str) -> dict | None:
    """{"day", "rows": [...], "U0": 日の平均を引いて長さ 1（voices.gather と同じ）, "U": U0 から自分の声の向きを抜いたもの,
    "R": 引く前に長さ 1, "sounds": 印の行の時刻}（区間が少ない日は None）。
    U: 日の平均は自分の声が大半なので、引いたあとは自分でない声がみな「自分の逆向き」に寄って似て見える（2026-12-05 の測りで、
    人の見本と誰とも会っていない日の人物N の分かれ（AUC）0.72 → 抜くと 0.78）。見本と「たぶん」は U、日をまたぐ組のしきいは U0"""
    parsed = store.day(day) if store is not None else None
    if not parsed:
        return None
    ds = voices.DayStore(home, day).load()
    if not ds.vectors:
        return None
    sounds = []
    for conv in parsed.get("conversations") or []:
        for line in conv.get("lines") or []:
            if isinstance(line.get("time"), int) and _bad_sound(line.get("sound")):
                sounds.append(line["time"])
    segs = [s for s in voices.segments(parsed) if s["key"] in ds.vectors]
    if len(segs) < voices.MEAN_MIN:
        return None
    raw = np.stack([np.asarray(ds.vectors[s["key"]], dtype=np.float64) for s in segs])
    rows = []
    for s in segs:
        line = s["line"]
        conf = line.get("conf", line.get("confidence"))
        rows.append({"label": s["label"], "time": line["time"] if isinstance(line.get("time"), int) else None,
                     "length": s["end"] - s["start"], "audio": s["audio"],
                     "conf": float(conf) if voices._num(conf) else None, "doubt": bool(line.get("speakerDoubt")),
                     "sound": _bad_sound(line.get("sound")), "name": str(line.get("speaker") or "")})
    u0 = _unit_rows(raw - raw.mean(axis=0))
    me = [i for i, r in enumerate(rows) if r["label"] == voices.SELF_LABEL]
    u = u0
    if me:
        s = _unit(u0[me].mean(axis=0))
        if s is not None:
            u = _unit_rows(u0 - np.outer(u0 @ s, s))
    return {"day": day, "rows": rows, "U0": u0, "U": u, "R": _unit_rows(raw),
            "sounds": np.array(sorted(sounds), dtype=np.int64)}


class Days:
    """読んだ日を覚えておく（1 回の測りの中だけ）"""

    def __init__(self, home: Path, store) -> None:
        self.home, self.store, self.cache = Path(home), store, {}

    def get(self, day: str) -> dict | None:
        if day not in self.cache:
            try:
                self.cache[day] = load_day(self.home, self.store, day)
            except Exception:  # noqa: BLE001 — 1 日読めなくても続ける
                self.cache[day] = None
        return self.cache[day]


def self_raw_center(home: Path, base: Path | None, config: dict | None, today: datetime.date) -> np.ndarray | None:
    """自分の声の見本（selflines と同じ: 母艦の確かめた見本が使えればそれ・無ければ HOME/self-lines/center.json）"""
    try:
        import selflines

        cfg = selflines.settings(config)
        own = _read(Path(home) / selflines.FOLDER / selflines.CENTER_FILE, {}) or {}
        vec = _unit(own.get("vec")) if own.get("vec") else None
        dim = len(vec) if vec is not None else 512
        clean, _ = selflines.clean_center(base, cfg, today, dim)
        return clean if clean is not None else vec
    except Exception:  # noqa: BLE001
        return None


def self_ref(data: list[dict]) -> np.ndarray | None:
    """自分の行の真ん中（日の平均を引いた形。名前の無い人物N と比べる側）"""
    parts = []
    for d in data:
        idx = [i for i, r in enumerate(d["rows"]) if r["label"] == voices.SELF_LABEL]
        if idx:
            parts.append(d["U0"][idx[:400]])
    if not parts:
        return None
    return _unit(np.concatenate(parts).mean(axis=0))


# MARK: - 見本


def window_rows(d: dict, w: dict, names: set[str], cfg: dict, self_vec: np.ndarray | None) -> list[int]:
    """場面の時間の、見本に使ってよい行の番号"""
    near = float(cfg["sound_near_sec"]) * 1000
    out = []
    for i, r in enumerate(d["rows"]):
        t = r["time"]
        if t is None or not w["start"] <= t <= w["end"]:
            continue
        label = r["label"]
        if label is None or label == voices.SELF_LABEL:
            continue
        if label.startswith("n:") and _bare(r["name"]) not in names:
            continue  # ほかの名前の付いた人の行
        if r["length"] < float(cfg["line_min_sec"]) or r["doubt"] or r["sound"]:
            continue
        if r["conf"] is not None and r["conf"] < float(cfg["conf_min"]):
            continue
        if len(d["sounds"]):
            k = int(np.searchsorted(d["sounds"], t))
            if any(0 <= j < len(d["sounds"]) and abs(int(d["sounds"][j]) - t) <= near for j in (k - 1, k)):
                continue
        if self_vec is not None and len(self_vec) == d["R"].shape[1] and float(d["R"][i] @ self_vec) >= float(cfg["self_cut"]):
            continue
        out.append(i)
    return out


def main_cluster(m: np.ndarray, cfg: dict) -> tuple[np.ndarray | None, np.ndarray]:
    """場面の主なかたまり: 近い半分で 3 回取り直した真ん中と、trim 以上の行の印"""
    if len(m) == 0:
        return None, np.zeros(0, dtype=bool)
    c = _unit(m.mean(axis=0))
    if c is None:
        return None, np.zeros(len(m), dtype=bool)
    for _ in range(3):
        k = max(3, int(len(m) * float(cfg["keep_share"])))
        order = np.argsort(-(m @ c))[:k]
        c2 = _unit(m[order].mean(axis=0))
        if c2 is None:
            break
        c = c2
    return c, (m @ c) >= float(cfg["trim"])


def window_part(days: Days, w: dict, names: set[str], cfg: dict, self_vec) -> dict | None:
    """1 つの場面から見本に入れる分: {"sum": 足した特徴, "lines", "seconds", "raw", "kept"}"""
    d = days.get(w["day"])
    if d is None:
        return None
    idx = window_rows(d, w, names, cfg, self_vec)
    if not idx:
        return {"sum": None, "lines": 0, "seconds": 0.0, "raw": 0, "kept": 0}
    m = d["U"][idx]
    c, keep = main_cluster(m, cfg)
    if c is None:
        return {"sum": None, "lines": 0, "seconds": 0.0, "raw": len(idx), "kept": 0}
    chosen = [idx[i] for i in np.argsort(-(m @ c)) if keep[i]][: int(cfg["window_max_lines"])]
    if not chosen:
        return {"sum": None, "lines": 0, "seconds": 0.0, "raw": len(idx), "kept": 0}
    return {"sum": d["U"][chosen].sum(axis=0), "lines": len(chosen),
            "seconds": float(sum(d["rows"][i]["length"] for i in chosen)), "raw": len(idx), "kept": int(keep.sum())}


def make_prints(parts: dict[str, list[tuple[dict, dict]]], cfg: dict, skip: dict | None = None) -> dict[str, dict]:
    """人ごとの見本 {帳の名前: {"vec", "lines", "seconds", "windows"}}。skip={"day","start"} の場面は入れない（外して測る）"""
    out = {}
    for person, rows in parts.items():
        total, lines, secs, wins = None, 0, 0.0, 0
        for w, p in rows:
            if skip is not None and w["day"] == skip["day"] and w["start"] == skip["start"]:
                continue
            if not p or p["sum"] is None:
                continue
            total = p["sum"] if total is None else total + p["sum"]
            lines += p["lines"]
            secs += p["seconds"]
            wins += 1
        if total is None or lines < int(cfg["min_lines"]) or secs < float(cfg["min_seconds"]):
            continue
        vec = _unit(total)
        if vec is not None:
            out[person] = {"vec": vec, "lines": lines, "seconds": round(secs, 1), "windows": wins}
    return out


# MARK: - 当てる


def label_centers(d: dict, cfg: dict, start: int | None = None, end: int | None = None, key: str = "U") -> dict[str, dict]:
    """その日（か時間の中）の名前の無い人物N ごとの真ん中（長い区間から voices.CENTER_CLIPS 個・min_clips 以上）"""
    by: dict[str, list[int]] = {}
    for i, r in enumerate(d["rows"]):
        lab = r["label"]
        if not lab or not lab.startswith("u:"):
            continue
        if start is not None and (r["time"] is None or not start <= r["time"] <= end):
            continue
        by.setdefault(lab, []).append(i)
    out = {}
    for lab, idx in by.items():
        if len(idx) < int(cfg["min_clips"]):
            continue
        idx = sorted(idx, key=lambda i: -d["rows"][i]["length"])[: voices.CENTER_CLIPS]
        vec = _unit(d[key][idx].mean(axis=0))
        if vec is not None:
            out[lab] = {"vec": vec, "raw": _unit(d["R"][idx].mean(axis=0)), "clips": len(idx), "audios": {d["rows"][i]["audio"] for i in by[lab]},
                        "seconds": float(sum(d["rows"][i]["length"] for i in by[lab]))}
    return out


def score(c: dict, prints: dict[str, dict], selfvec: np.ndarray | None, cfg: dict) -> tuple[str | None, float, float]:
    """(いちばん近い人, 近さ, 2 番目の人との差)。自分の声の見本（引く前の特徴）に label_self_cut 以上近い人物N は当てない"""
    if selfvec is not None and c.get("raw") is not None and len(selfvec) == len(c["raw"])             and float(c["raw"] @ selfvec) >= float(cfg["label_self_cut"]):
        return None, -1.0, 0.0
    scored = sorted(((float(c["vec"] @ p["vec"]), name) for name, p in prints.items()), reverse=True)
    if not scored:
        return None, -1.0, 0.0
    best, who = scored[0]
    rival = scored[1][0] if len(scored) > 1 else -1.0
    return who, best, best - rival


# MARK: - 外して測る（当たり）


def holdout(days: Days, windows: list[dict], parts: dict, cfg: dict, selfvec, quiet_days: list[str],
            servable: set[str]) -> list[dict]:
    """[{"truth": 帳の名前か None（誰とも会っていない日）, "who", "best", "gap", "usable": 「たぶん」に出す人か}]
    servable は全部の場面で作った見本で「たぶん」に使える人（場面 min_windows 以上・記録に名前あり）"""
    checks = []
    for w in windows:
        prints = make_prints(parts, cfg, skip=w)
        if not prints:
            continue
        d = days.get(w["day"])
        if d is None:
            continue
        for lab, c in label_centers(d, cfg, w["start"], w["end"]).items():
            who, best, gap = score(c, prints, selfvec, cfg)
            checks.append({"truth": w["person"], "who": who, "best": best, "gap": gap, "usable": who in servable})
    prints = make_prints(parts, cfg)
    for day in quiet_days:
        d = days.get(day)
        if d is None or not prints:
            continue
        for lab, c in label_centers(d, cfg).items():
            who, best, gap = score(c, prints, selfvec, cfg)
            checks.append({"truth": None, "who": who, "best": best, "gap": gap, "usable": who in servable})
    return checks


def pick_link(checks: list[dict], cfg: dict) -> dict:
    """当たりの割合が target 以上・当たりが min_checks 以上で、当てた数がいちばん多い (link, margin)。無ければ use false"""
    table = []
    best = None
    for link in LINK_GRID:
        for margin in MARGIN_GRID:
            hit = [c for c in checks if c["usable"] and c["best"] >= link and c["gap"] >= margin]
            right = sum(1 for c in hit if c["truth"] is not None and c["who"] == c["truth"])
            wrong = len(hit) - right
            prec = right / len(hit) if hit else None
            table.append({"link": link, "margin": margin, "right": right, "wrong": wrong,
                          "precision": round(prec, 3) if prec is not None else None})
            if prec is not None and prec >= float(cfg["target_precision"]) and right >= int(cfg["min_checks"]):
                if best is None or right > best["right"] or (right == best["right"] and link > best["link"]):
                    best = table[-1]
    labels_in_windows = sum(1 for c in checks if c["truth"] is not None)
    out = {"checks": len(checks), "in_windows": labels_in_windows, "quiet": len(checks) - labels_in_windows}
    if best is None:
        return {**out, "use": False, "why": "当たりが目安に届かない（たぶんは出さない）", "table": table}
    return {**out, "use": True, "link": best["link"], "margin": best["margin"], "right": best["right"],
            "wrong": best["wrong"], "precision": best["precision"], "table": table}


# MARK: - 日をまたぐ組のしきい


def named_pseudo(d: dict, cfg: dict, size: int) -> list[tuple[str, np.ndarray]]:
    """名前のある人（自分を除く）の行を、size 区間ずつの「仮の人物N」に（同じ区切りの中で時刻の順）"""
    by: dict[str, list[int]] = {}
    for i, r in enumerate(d["rows"]):
        if r["label"] and r["label"].startswith("n:"):
            by.setdefault(r["label"], []).append(i)
    out = []
    for lab, idx in by.items():
        idx.sort(key=lambda i: (d["rows"][i]["audio"], d["rows"][i]["time"] or 0))
        for k in range(0, min(len(idx) - size + 1, size * 10), size):  # 1 日 1 人 10 個まで
            vec = _unit(d["U0"][idx[k:k + size]].mean(axis=0))
            if vec is not None:
                out.append((lab, vec))
    return out


def confirmed_pairs(days: Days, day_list: list[str], windows: list[dict], cfg: dict, selfv, size: int = 3) -> dict:
    """{"named": [(cos, same)], "ledger": [(cos, same)]}（日をまたぐ組だけ）"""
    pts = []  # (日, 人, vec)
    for day in day_list:
        d = days.get(day)
        if d is None:
            continue
        for lab, vec in named_pseudo(d, cfg, size):
            pts.append((day, lab, vec))
    dom = []  # (日, 人, vec)
    for w in windows:
        d = days.get(w["day"])
        if d is None:
            continue
        for lab, c in label_centers(d, {**cfg, "min_clips": cfg["dominant_min"]}, w["start"], w["end"], key="U0").items():
            if selfv is not None and float(c["vec"] @ selfv) >= 0.5:
                continue  # 自分の声に近い人物N は入れない
            dom.append((w["day"], "w:" + w["person"], c["vec"]))
    return {"named": _cross_day(pts), "ledger": _cross_day(dom)}


def _cross_day(pts: list[tuple]) -> tuple[np.ndarray, np.ndarray]:
    """別の日の 2 つの組すべての (近さ, 同じ人か)"""
    if len(pts) < 2:
        return np.zeros(0), np.zeros(0, dtype=bool)
    m = np.stack([p[2] for p in pts])
    day = np.array([p[0] for p in pts])
    who = np.array([p[1] for p in pts])
    sims = m @ m.T
    upper = np.triu(np.ones(sims.shape, dtype=bool), k=1) & (day[:, None] != day[None, :])
    return sims[upper], (who[:, None] == who[None, :])[upper]


def pick_across(pairs: dict, cfg: dict, before: float | None) -> dict:
    """違う人の組の当たり（越えたもののうち同じ人の割合）が target 以上で、同じ人の組がいちばん多く越える値（幅の中）"""
    sims = np.concatenate([pairs["named"][0], pairs["ledger"][0]])
    oks = np.concatenate([pairs["named"][1], pairs["ledger"][1]]).astype(bool)
    same, diff = sims[oks], sims[~oks]
    out = {"same_pairs": int(len(same)), "diff_pairs": int(len(diff)),
           "ledger_same": int(pairs["ledger"][1].sum()), "ledger_diff": int((~pairs["ledger"][1].astype(bool)).sum())}
    table = []
    for t in LINK_GRID:
        s = int((same >= t).sum())
        f = int((diff >= t).sum())
        # 当たり＝越えた組のうち同じ人の組の割合（組の数のまま。違う人の組のほうがずっと多いのは本物の人物N も同じ）
        tpr = s / len(same) if len(same) else 0.0
        fpr = f / len(diff) if len(diff) else 0.0
        prec = s / (s + f) if s + f > 0 else None
        table.append({"link": t, "same_over": s, "diff_over": f, "recall": round(tpr, 3), "fpr": round(fpr, 4),
                      "precision": round(prec, 3) if prec is not None else None})
    out["table"] = table
    if len(same) < int(cfg["pair_min"]) or len(diff) < int(cfg["pair_min"]):
        keep = before if before is not None else NEW_ACROSS_LINK
        return {**out, "link": keep, "moved": False, "why": f"材料が足りない（同じ {len(same)}・違う {len(diff)}）。前の値のまま"}
    lo, hi = LINK_RANGE
    ok = [r for r in table if lo <= r["link"] <= hi and r["precision"] is not None
          and r["precision"] >= float(cfg["target_precision"]) and r["same_over"] > 0]
    if not ok:
        link = hi if before is None else round(min(hi, before + MAX_MOVE), 3)
        return {**out, "link": link, "moved": True, "why": "どの値も当たりが目安に届かない。上へ"}
    best = min(ok, key=lambda r: r["link"])
    link = best["link"]
    if before is not None:  # 1 晩に動かすのは MAX_MOVE まで
        link = round(min(before + MAX_MOVE, max(before - MAX_MOVE, link)), 3)
    return {**out, "link": link, "moved": True, "precision": best["precision"], "recall": best["recall"],
            "why": f"当たり {best['precision']}・同じ人の組の {best['recall']} が越える"}


def apply_links(home: Path | None, config: dict | None) -> float:
    """voices.ACROSS_LINK を当てる（止めた・old なら元の値）。当てた値を返す"""
    cfg = settings(config)
    value = OLD["across_link"]
    if cfg["enabled"] and cfg["thresholds"] != "old" and home is not None:
        body = _read(folder(home) / LINKS_FILE, {}) or {}
        got = body.get("across_link")
        if isinstance(got, (int, float)) and not isinstance(got, bool):
            value = min(LINK_RANGE[1], max(LINK_RANGE[0], float(got)))
        else:
            value = NEW_ACROSS_LINK
    voices.ACROSS_LINK = value
    S.applied = {"across_link": value}
    return value


# MARK: - 夜に 1 回


def _rel_names(data: list[dict]) -> dict[str, str]:
    """記録の名前のある人の名前（さん等を取ったもの → 記録の書き方・新しい日が勝つ）"""
    out = {}
    for d in data:
        for r in d["rows"]:
            if r["label"] and r["label"].startswith("n:") and r["name"]:
                out[_bare(r["name"])] = r["name"]
    return out


def build(home: Path, base: Path | None, store, config: dict | None, today: datetime.date,
          deadline: float | None = None, days: Days | None = None) -> dict:
    """見本・当たり・「たぶん」・しきいを作る（書かない）。名前は返す中身にだけ"""
    cfg = settings(config)
    days = days or Days(home, store)
    led = ledger(base)
    all_wins = windows_from(led, today, int(cfg["max_age_days"]))
    end = today - datetime.timedelta(days=1)
    scan = [(end - datetime.timedelta(days=k)).isoformat() for k in range(int(cfg["max_age_days"]))]
    have = [x for x in scan if (Path(home) / voices.FOLDER / f"{x}.npz").exists()]
    wins = [w for w in all_wins if w["day"] in have]
    selfvec = self_raw_center(home, base, config, today)
    orders = {w["person"]: name_order(w["person"], base) for w in all_wins}
    names = {k: set(v) for k, v in orders.items()}
    # 声の特徴の置き場所は 30 日で消えるので、前の回に置いた場面ごとの足し算を使う（同じ型のときだけ）
    saved = _read(folder(home) / PRINTS_FILE, {}) or {}
    old_parts = saved.get("parts") if saved.get("model") == voices.MODEL and isinstance(saved.get("parts"), dict) else {}
    parts: dict[str, list] = {}
    for w in all_wins:
        if w["day"] in have:
            if deadline is not None and time.time() > deadline:
                continue
            parts.setdefault(w["person"], []).append((w, window_part(days, w, names[w["person"]], cfg, selfvec)))
            continue
        old = old_parts.get(f"{w['day']}|{w['start']}")
        if isinstance(old, dict) and old.get("person") == w["person"] and isinstance(old.get("sum"), list):
            try:
                vec = np.asarray(old["sum"], dtype=np.float64)
            except (TypeError, ValueError):
                continue
            parts.setdefault(w["person"], []).append(
                (w, {"sum": vec, "lines": int(old.get("lines") or 0), "seconds": float(old.get("seconds") or 0.0),
                     "raw": None, "kept": None, "kept_from_before": True}))
    recent = [x for x in have if x >= (end - datetime.timedelta(days=13)).isoformat()]
    loaded = [d for d in (days.get(x) for x in recent) if d is not None]
    selfv = self_ref(loaded)
    quiet = sorted(no_meet_days(led) & set(have))
    prints = make_prints(parts, cfg)
    rel = _rel_names([d for d in days.cache.values() if d is not None])
    for person, p in prints.items():
        p["app"] = next((rel[k] for k in orders.get(person) or () if k in rel), None)
        p["usable"] = p["windows"] >= int(cfg["min_windows"]) and p["app"] is not None
    checks = holdout(days, wins, parts, cfg, selfvec, quiet, {k for k, p in prints.items() if p["usable"]})
    match = pick_link(checks, cfg)
    guesses = make_guesses(days, prints, selfvec, match, cfg, end) if match.get("use") and cfg["guess"] else {}
    before = (_read(folder(home) / LINKS_FILE, {}) or {}).get("across_link")
    pairs = confirmed_pairs(days, recent, wins, cfg, selfv)
    across = pick_across(pairs, cfg, before if isinstance(before, (int, float)) else None)
    return {"windows": wins, "parts": parts, "prints": prints, "checks": checks, "match": match, "guesses": guesses,
            "across": across, "quiet_days": len(quiet), "days_read": len(have)}


def make_guesses(days: Days, prints: dict, selfvec, match: dict, cfg: dict, end: datetime.date) -> dict[str, list[dict]]:
    """{日: [{"person","app","labels":[(人物N, 近さ)], "seconds"}]}（1 つの人物N は近さのいちばん高い日の 1 回だけ）"""
    usable = {k: v for k, v in prints.items() if v.get("usable")}
    if not usable:
        return {}
    best: dict[str, tuple] = {}
    for k in range(int(cfg["guess_days"])):
        day = (end - datetime.timedelta(days=k)).isoformat()
        d = days.get(day)
        if d is None:
            continue
        named_audios: dict[str, set] = {}
        for r in d["rows"]:
            if r["label"] and r["label"].startswith("n:"):
                named_audios.setdefault(_bare(r["name"]), set()).add(r["audio"])
        for lab, c in label_centers(d, cfg).items():
            who, sim, gap = score(c, prints, selfvec, cfg)
            if who not in usable or sim < match["link"] or gap < match["margin"]:
                continue
            if c["audios"] & named_audios.get(_bare(usable[who]["app"]), set()):
                continue  # その人の名前の行と同じ区切りに出た（iPhone が別の声と分けた）
            if lab not in best or sim > best[lab][2]:
                best[lab] = (day, who, sim, c["seconds"])
    out: dict[str, list[dict]] = {}
    by: dict[tuple, list] = {}
    for lab, (day, who, sim, secs) in best.items():
        by.setdefault((day, who), []).append((lab, sim, secs))
    for (day, who), rows in sorted(by.items()):
        rows.sort(key=lambda x: -x[1])
        for k in range(0, len(rows), GROUP_LABELS - 1):
            chunk = rows[k:k + GROUP_LABELS - 1]
            out.setdefault(day, []).append({"person": who, "app": usable[who]["app"],
                                            "labels": [("人物" + lab[2:], round(sim, 3)) for lab, sim, _ in chunk],
                                            "seconds": round(sum(s for _, _, s in chunk), 1)})
    return out


def counts_of(built: dict) -> dict:
    """数だけ（名前は入れない）"""
    m = built["match"]
    g = built["guesses"]
    kinds = {day: sum(len(x["labels"]) for x in rows) for day, rows in g.items()}
    return {"windows": len(built["windows"]), "persons": len(built["prints"]),
            "usable": sum(1 for p in built["prints"].values() if p.get("usable")),
            "lines": sum(p["lines"] for p in built["prints"].values()),
            "checks": m.get("checks"), "use": bool(m.get("use")), "link": m.get("link"), "margin": m.get("margin"),
            "right": m.get("right"), "wrong": m.get("wrong"), "precision": m.get("precision"),
            "guess_kinds": sum(kinds.values()), "guess_days": len(kinds),
            "guess_per_day": {d[5:]: n for d, n in sorted(kinds.items())},
            "across_link": built["across"]["link"], "across_moved": built["across"].get("moved"),
            "across_pairs": [built["across"]["same_pairs"], built["across"]["diff_pairs"]]}


def save(home: Path, built: dict, today: datetime.date) -> None:
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    path = folder(home) / PRINTS_FILE
    old = _read(path, {}) or {}
    history = list(old.get("history") or [])
    if old.get("persons"):
        history = ([{"made_at": old.get("made_at"), "persons": old["persons"]}] + history)[:HISTORY]
    persons = {k: {"vec": [round(float(x), 6) for x in v["vec"]], "lines": v["lines"], "seconds": v["seconds"],
                   "windows": v["windows"], "app": v.get("app"), "usable": v.get("usable", False)}
               for k, v in built["prints"].items()}
    m = {k: v for k, v in built["match"].items() if k != "table"}
    parts = {f"{w['day']}|{w['start']}": {"person": person, "lines": p["lines"], "seconds": round(p["seconds"], 1),
                                          "sum": [round(float(x), 5) for x in p["sum"]]}
             for person, rows in built["parts"].items() for w, p in rows if p and p.get("sum") is not None}
    _write(path, {"version": VERSION, "made_at": now, "day": today.isoformat(), "model": voices.MODEL, "persons": persons,
                  "match": m, "parts": parts, "history": history})
    groups = []
    for day, rows in sorted(built["guesses"].items(), reverse=True):
        for g in rows:
            labels = [x for x, _ in g["labels"]] + [g["app"]]
            groups.append({"id": "s29g-v" + _hash(day + "|" + "|".join(labels)), "day": day, "labels": labels,
                           "score": SCORE, "seconds": g["seconds"], "days": 1,
                           "sims": [s for _, s in g["labels"]]})
    _write(folder(home) / GUESS_FILE, {"version": VERSION, "generated_at": now, "groups": groups})
    a = {k: v for k, v in built["across"].items() if k != "table"}
    _write(folder(home) / LINKS_FILE, {"version": VERSION, "generated_at": now, "across_link": built["across"]["link"],
                                       "old": OLD["across_link"], "measure": a,
                                       "table": [r for r in built["across"]["table"] if LINK_RANGE[0] <= r["link"] <= LINK_RANGE[1]]})


def tick(home: Path, base: Path | None, store, config: dict | None, today: datetime.date | None = None,
         moment: datetime.datetime | None = None, log: Callable[[str], None] | None = None, update_day=None) -> dict | str:
    """s29pc.light から 30 分ごと（軽い）: しきいを当て・受け口を入れる。00:00〜05:00 に 1 日 1 回だけ作り直す（重い）。
    つまずいても s29 の見回りは止めない"""
    try:
        return _tick(home, base, store, config, today, moment, log, update_day)
    except Exception as error:  # noqa: BLE001
        if log is not None:
            log(f"s58 声の見本でつまずきました: {type(error).__name__}")
        return {"error": type(error).__name__}


def _tick(home, base, store, config, today, moment, log, update_day):
    S.home = Path(home)
    install(lambda: S.home)
    apply_links(home, config)
    cfg = settings(config)
    if not cfg["enabled"]:
        return "止めてある"
    moment = moment or datetime.datetime.now()
    today = today or moment.date()
    if not moment.hour < 5 or S.built_day == today.isoformat():
        return {"across_link": S.applied.get("across_link")}
    if (_read(folder(home) / PRINTS_FILE, {}) or {}).get("day") == today.isoformat():
        S.built_day = today.isoformat()
        return {"across_link": S.applied.get("across_link")}
    S.built_day = today.isoformat()
    started = time.time()
    with _lock:
        built = build(home, base, store, config, today, deadline=started + float(cfg["budget_sec"]))
        save(home, built, today)
    apply_links(home, config)
    c = counts_of(built)
    c["sec"] = round(time.time() - started, 1)
    if log is not None:
        log(f"s58 声の見本: 場面 {c['windows']}・人 {c['persons']}（たぶんに使える {c['usable']}）・当たり "
            f"{c['precision']}（{c['right']}/{(c['right'] or 0) + (c['wrong'] or 0)}・しきい {c['link']}）・たぶん {c['guess_kinds']} 種"
            f"（{c['guess_days']} 日）・日をまたぐ組のしきい {c['across_link']}、{c['sec']} 秒")
    if update_day is not None:
        try:
            update_day(home, (today - datetime.timedelta(days=1)).isoformat(), {"s58_voices": c})
        except OSError:
            pass
    return {k: c[k] for k in ("windows", "usable", "guess_kinds", "across_link")}


# MARK: - GET /same-person の "s29_groups" に混ぜる


def read_groups(home: Path, today: datetime.date | None = None, now: float | None = None) -> list[dict]:
    path = folder(home) / GUESS_FILE
    try:
        if (now or time.time()) - path.stat().st_mtime > SERVE_STALE_DAYS * 86400:
            return []
    except OSError:
        return []
    body = _read(path, {}) or {}
    today = today or datetime.date.today()
    limit = (today - datetime.timedelta(days=int(DEFAULTS["guess_days"]))).isoformat()
    out = []
    for g in body.get("groups") or []:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or str(g.get("day") or "") < limit:
            continue
        labels = [x for x in g.get("labels") or [] if isinstance(x, str) and 0 < len(x) <= 40]
        unnamed = [x for x in labels if voices.UNNAMED.fullmatch(x)]
        named = [x for x in labels if not voices.UNNAMED.fullmatch(x)]
        if not unnamed or len(named) != 1 or len(labels) > GROUP_LABELS:
            continue
        out.append({"id": g["id"], "labels": unnamed + named, "score": SCORE, "seconds": float(g.get("seconds") or 0.0),
                    "days": 1})
    return out


def mix(mine: list[dict], groups: list[dict], limit: int = GROUPS_MAX) -> list[dict]:
    """s52 の同行者（guess あり）を先に・次に「たぶん」（同行者に入った人物N は抜く）・声のかたまりは重ならないものだけ"""
    companion = [g for g in groups if g.get("guess")]
    rest = [g for g in groups if not g.get("guess")]
    used = {x for g in companion for x in g.get("labels") or []}
    out = list(companion)
    for g in mine:
        unnamed = [x for x in g["labels"][:-1] if x not in used]
        if not unnamed:
            continue
        if len(unnamed) != len(g["labels"]) - 1:
            g = {**g, "id": g["id"] + "-" + _hash("|".join(unnamed))[:4], "labels": unnamed + g["labels"][-1:]}
        out.append(g)
        used.update(unnamed)
    for g in rest:
        if not used.intersection(g.get("labels") or []):
            out.append(g)
    return out[:limit]


def wrap_hold(original, home_of):
    def hold(body: dict, config: dict | None = None) -> dict:
        out = original(body, config) if config is not None else original(body)
        home = home_of()
        if home is None or not isinstance(out, dict):
            return out
        try:
            cfg_all = config
            if cfg_all is None:
                import s24rules

                cfg_all = s24rules._config(None)
            cfg = settings(cfg_all)
            if not cfg["enabled"] or not cfg["guess"]:
                return out
            mine = read_groups(home)
            if mine:
                out = {**out, "s29_groups": mix(mine, list(out.get("s29_groups") or []))}
        except Exception:  # noqa: BLE001 — 読めなくても前の答えのまま
            pass
        return out

    hold.s58v_wrapped = True  # type: ignore[attr-defined]
    return hold


def install(home_of) -> None:
    """s24rules.hold_same_person の包み（何度呼んでも 1 回だけ。s29pc.install の包みの外側）"""
    import s24rules

    if not getattr(s24rules.hold_same_person, "s58v_wrapped", False):
        s24rules.hold_same_person = wrap_hold(s24rules.hold_same_person, home_of)


# MARK: - 本物の数を測る（読むだけ・書かない。名前は出さない）


class _FileStore:
    def __init__(self, home: Path) -> None:
        self.home = Path(home)

    def day(self, day: str):
        import records

        try:
            return records.parse_record(json.loads((self.home / "records" / f"{day}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None


def measure(home: Path, base: Path, end: datetime.date, config: dict | None = None) -> dict:
    """本物の記録で数える（名前は P0, P1… に置き換える）"""
    today = end + datetime.timedelta(days=1)
    store = _FileStore(home)
    days = Days(home, store)
    built = build(home, base, store, config or {}, today, days=days)
    alias: dict[str, str] = {}

    def a(name):
        if name is None:
            return None
        alias.setdefault(name, f"P{len(alias)}")
        return alias[name]

    cfg = settings(config)
    out = {"counts": counts_of(built),
           "windows": [{"day": w["day"], "who": a(w["person"]),
                        **{k: v for k, v in (p or {}).items() if k != "sum"}}
                       for person, rows in built["parts"].items() for w, p in rows],
           "prints": {a(k): {x: v[x] for x in ("lines", "seconds", "windows", "usable")} | {"named_in_records": v.get("app") is not None}
                      for k, v in built["prints"].items()},
           "match_table": [r for r in built["match"]["table"] if r["margin"] in (0.0, 0.05, 0.10)],
           "checks_by_truth": {}}
    for c in built["checks"]:
        key = (a(c["truth"]) if c["truth"] else "誰とも会っていない日") + " → " + (a(c["who"]) or "-")
        out["checks_by_truth"][key] = out["checks_by_truth"].get(key, 0) + 1
    out["across"] = {k: v for k, v in built["across"].items() if k != "table"}
    out["across_table"] = built["across"]["table"]
    # 人物N の種類（1 日）: 場面ごとの名前の無い札の数（当てる前）
    kinds = []
    for w in built["windows"]:
        d = days.get(w["day"])
        if d is None:
            continue
        labs = {r["label"] for r in d["rows"] if r["label"] and r["label"].startswith("u:") and r["time"] is not None
                and w["start"] <= r["time"] <= w["end"]}
        kinds.append({"day": w["day"], "who": a(w["person"]), "unnamed_kinds": len(labs)})
    out["window_unnamed_kinds"] = kinds
    # 日をまたぐ組: 直近 14 日、元のしきいと新しいしきいで voices.build を作り直した数
    before_after = []
    saved = voices.ACROSS_LINK
    try:
        for k in range(13, -1, -1):
            day = end - datetime.timedelta(days=k)
            row = {"day": day.isoformat()}
            for name, link in (("old", OLD["across_link"]), ("new", built["across"]["link"])):
                voices.ACROSS_LINK = link
                got = voices.build(home, _Cached(store, days), day)
                row[name] = len(got["across"])
                row[name + "_pairs"] = sum(len(g["people"]) * (len(g["people"]) - 1) // 2 for g in got["across"])
            before_after.append(row)
    finally:
        voices.ACROSS_LINK = saved
    out["across_before_after"] = before_after
    out["settings"] = {k: v for k, v in cfg.items() if not k.startswith("_")}
    return out


class _Cached:
    """voices.build に渡す store（読んだ記録を覚える）"""

    def __init__(self, store, days: Days) -> None:
        self.store, self.days = store, days
        if not hasattr(days, "parsed"):
            days.parsed = {}

    def day(self, day: str):
        if day not in self.days.parsed:
            self.days.parsed[day] = self.store.day(day)
        return self.days.parsed[day]


def _main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["measure"])
    ap.add_argument("--home", required=True)
    ap.add_argument("--mother", required=True)
    ap.add_argument("--end", default=None)
    ap.add_argument("--config", default=None, help="s58_voices に重ねる JSON（試し）")
    args = ap.parse_args(argv)
    end = datetime.date.fromisoformat(args.end) if args.end else datetime.date.today() - datetime.timedelta(days=1)
    config = {CONFIG_KEY: json.loads(args.config)} if args.config else {}
    if not voices.heavy_ok(datetime.datetime.now()):
        print("重い時間（00:00〜05:00・08:30〜18:00）の外なので測りません", flush=True)
        return 2
    # 型の名前は動いている PC が起動のときに決める（直した型なら "+poolfix1"）。置き場所のいちばん新しい日の名前に合わせる
    for npz in sorted((Path(args.home) / voices.FOLDER).glob("????-??-??.npz"), reverse=True):
        try:
            with np.load(npz, allow_pickle=False) as data:
                voices.MODEL = str(data["model"])
            break
        except (OSError, KeyError, ValueError):
            continue
    started = time.time()
    got = measure(Path(args.home), Path(args.mother), end, config)
    got["sec"] = round(time.time() - started, 1)
    print(json.dumps(got, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
