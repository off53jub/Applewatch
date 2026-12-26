"""LifeLog PC: 名前の無い声（人物N）に、声の近さで「たぶん〇〇さん」を添える（2026-12-26。docs/voice-names.md）。

iPhone は、声の帳の見本に近い声にだけ名前を付ける。見本の少ない人（月に数回しか会わない人・見本を渡していない人）は、
会うたびに新しい番号になり、名前では探せなかった。家の PC は別のモデルで声の特徴を測っているが、30 日で捨てるので、
しばらく名前の付かなかった人の見本は、こちらにも残らなかった。

- 記録（records）も番号も書き換えない。「この日の人物N は、たぶんこの人」という一覧を HOME/voice-names/<日>.json に置くだけ。
  読む側（記録を探す道具 lifelog_mcp.py・母艦の正本）が「たぶん」として添える。本人が付けた名前がいつも上（名前の付いた行には添えない）。
  config.json の "voice_names": {"enabled": false} で、どこにも出なくなる。
- 声の見本の帳（book-<声の型>.npz）: 話し手ごと・日ごとの声の真ん中（その日の平均を引いたもの）だけを長く残す。音と文は入れない。
  この PC の中だけに置く。声の特徴の置き場（voices/<日>.npz）に無い日は、母艦の控え（SPARE）にあれば、それを使う。
  「時間を選んで消す」（forget.py）を使った日の見本は、帳からも外す（drop_day。残った声の特徴があれば、その分だけで作り直す）。
- 決め方: その日の人物N の区間が min_clips 以上あるとき、その真ん中を、ほかの日の見本から作った人ごとの真ん中と比べる。
  いちばん近い人との近さが min_near 以上で、2 番目との差が min_gap 以上なら「たぶん」。いちばん近いのが本人なら付けない。
  同じ日の見本は使わない（その日の録れ方が似ているだけの別の人を当てないため。測ったのもこの形）。
  職場でだけ会う人を、職場でない会話の声に当てない（逆も。scene_gap）。
- 自分で確かめる: 名前のある声を隠して、同じやり方で当て直す（prove）。当たりが proof_min より下がったら、一覧を空にする（held）。
- 重い所の時間（voices.heavy_ok）だけ。音は開かない・言語モデルは使わない（0 円）。記録（log.txt）には数だけ。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import threading
import zipfile
from collections import Counter
from pathlib import Path
from typing import Callable

import numpy as np

import voices

FOLDER = "voice-names"
STATE = "state.json"         # いまの一覧が、どの帳から作ったものか（無ければ、全部の日を見直す）
VERSION = 1
SPARE = r"C:\LifelogVoice\s39v"   # 母艦が同じ型・同じ計算で測った控え（<日>.npz の keys・vecs・model）。無ければ使わない

DEFAULTS = {
    "enabled": True,
    "min_near": 0.55,       # 仮: 人の見本の真ん中との近さ（11/26〜12/11 で選び、12/12〜26 で確かめた）
    "min_gap": 0.15,        # 仮: 2 番目に近い人との差（0.20・0.15・0.10 を比べた。0.10 は、会っていない日にも出た）
    "min_clips": 5,         # 1 日の真ん中を作るのに要る区間の数
    "min_ref_clips": 10,    # 人の見本に要る区間の数（ほかの日の分の合計）
    "scene_gap": 0.6,       # 仮: 職場の会話の割合（0〜1）が、これより離れた人は当てない
    "scan_days": 60,        # さかのぼる日数（声の特徴か控えがある日だけ）
    "book_days": 400,       # 見本の帳に残す日数
    "keep_days": 400,       # 一覧を残す日数
    "proof_min": 0.90,      # 名前のある声を隠して当てたときの当たりが、これより低ければ一覧を出さない
    "proof_need": 20,       # 当たりを見るのに要る数（足りないうちは、そのまま出す）
    "spare": SPARE,
}


_LOCK = threading.Lock()    # 見回りと「時間を選んで消す」が、帳を同時に書かないように
_UNREADABLE = (OSError, EOFError, KeyError, ValueError, TypeError, IndexError, AttributeError, zipfile.BadZipFile)   # 無い・壊れた npz


def settings(config: dict | None) -> dict:
    out = dict(DEFAULTS)
    mine = (config or {}).get("voice_names")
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
    part = path.with_suffix(path.suffix + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(part, path)


def _stamp(path: Path | None) -> str:
    try:
        stat = path.stat() if path is not None else None
    except OSError:
        stat = None
    return f"{stat.st_mtime_ns}|{stat.st_size}" if stat else "-"


# MARK: - 1 日の声の真ん中


def spare_vectors(folder: str | Path | None, parsed: dict, day: str) -> dict[str, np.ndarray]:
    """母艦の控えから、その日の区間の鍵 → 日の平均を引いて長さ 1 にした声の特徴（s26pvoice.day_vectors と同じ形）"""
    if not folder:
        return {}
    try:
        with np.load(Path(folder) / f"{day}.npz", allow_pickle=False) as data:
            if str(data["model"]) != voices.MODEL:
                return {}
            have = dict(zip((str(k) for k in data["keys"]), np.asarray(data["vecs"], dtype=np.float64)))
    except _UNREADABLE:
        return {}
    found = {}
    for s in voices.segments(parsed):
        vector = have.get(s["key"])
        if vector is None:
            vector = have.get(voices.seg_key(s["audio"], s["start"], s["end"]))   # 終わりを補った印の無い鍵
        if vector is not None:
            found[s["key"]] = vector
    if len(found) < voices.MEAN_MIN:
        return {}
    mean = np.mean(np.stack(list(found.values())), axis=0)
    out = {key: voices._unit(vector - mean) for key, vector in found.items()}
    return {key: vector for key, vector in out.items() if vector is not None}


def day_rows(parsed: dict, vectors: dict[str, np.ndarray], cfg: dict) -> dict[str, dict]:
    """その日の話し手の印（voices.label_of）→ {"n": 区間の数, "work": 職場の会話の割合（分からなければ None）, "name", "vec": 声の真ん中}"""
    at_work = {line.get("time"): c.get("work") for c in parsed.get("conversations") or [] for line in c.get("lines") or []}
    parts: dict[str, dict] = {}
    for s in voices.segments(parsed):
        vector = vectors.get(s["key"])
        if vector is None or not s["label"]:
            continue
        part = parts.setdefault(s["label"], {"vecs": [], "work": [], "name": ""})
        part["vecs"].append(vector)
        work = at_work.get(s["line"].get("time"))
        if work is not None:
            part["work"].append(bool(work))
        if s["label"].startswith("n:"):
            part["name"] = str(s["line"].get("speaker") or "")
    out = {}
    for label, part in parts.items():
        if len(part["vecs"]) < int(cfg["min_clips"]):
            continue
        center = voices._unit(np.mean(np.stack(part["vecs"]), axis=0))
        if center is not None:
            out[label] = {"n": len(part["vecs"]), "work": float(np.mean(part["work"])) if part["work"] else None,
                          "name": part["name"], "vec": center}
    return out


# MARK: - 見本の帳（{日: {"stamp": 材料の印, "rows": day_rows の形}}）


def book_path(home: Path) -> Path:
    """声の型ごとに 1 つ（型の名前が一時的に違っても、前の型の帳を上書きしない）"""
    return Path(home) / FOLDER / f"book-{re.sub(r'[^0-9A-Za-z._+-]', '_', voices.MODEL)}.npz"


def _save(path: Path, parts: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name("part.npz")
    np.savez(part, **parts)
    os.replace(part, path)


def read_book(home: Path) -> dict[str, dict]:
    try:
        with np.load(book_path(home), allow_pickle=False) as data:
            if int(data["version"]) != VERSION or str(data["model"]) != voices.MODEL:
                return {}          # 前の型の声の特徴とは比べられない
            book = {day: {"stamp": stamp, "rows": {}} for day, stamp in json.loads(str(data["stamps"])).items()}
            vecs = np.asarray(data["vecs"], dtype=np.float64)
            for i, (day, label) in enumerate(zip(data["days"], data["labels"])):
                vector = voices._unit(vecs[i])
                if vector is None or str(day) not in book:
                    continue
                work = float(data["works"][i])
                book[str(day)]["rows"][str(label)] = {"n": int(data["counts"][i]), "work": None if work < 0 else work,
                                                      "name": str(data["names"][i]), "vec": vector}
            return book
    except _UNREADABLE:
        return {}


def write_book(home: Path, book: dict[str, dict]) -> None:
    flat = [(day, label, row) for day in sorted(book) for label, row in sorted(book[day]["rows"].items())]
    _save(book_path(home), {
        "version": np.array(VERSION), "model": np.array(voices.MODEL),
        "stamps": np.array(json.dumps({day: one["stamp"] for day, one in book.items()})),
        "days": np.array([x[0] for x in flat], dtype=str), "labels": np.array([x[1] for x in flat], dtype=str),
        "names": np.array([x[2]["name"] for x in flat], dtype=str), "counts": np.array([x[2]["n"] for x in flat], dtype=np.int64),
        "works": np.array([-1.0 if x[2]["work"] is None else x[2]["work"] for x in flat], dtype=np.float32),
        "vecs": np.stack([x[2]["vec"] for x in flat]).astype(np.float16) if flat else np.zeros((0, 1), np.float16)})


def drop_day(home: Path, day: str) -> int:
    """「時間を選んで消す」のあと: その日の見本と一覧を外す（声の特徴が残っていれば、次の見回りで残った分から作り直す）。直した帳の数"""
    count = 0
    with _LOCK:
        for path in (Path(home) / FOLDER).glob("book-*.npz"):
            try:
                with np.load(path, allow_pickle=False) as data:
                    parts = {name: data[name] for name in data.files}
                stamps = json.loads(str(parts["stamps"]))
                if stamps.pop(day, None) is None:
                    continue
                keep = np.array([str(d) != day for d in parts["days"]], dtype=bool)
                parts.update({name: parts[name][keep] for name in ("days", "labels", "names", "counts", "works", "vecs")})
                _save(path, dict(parts, stamps=np.array(json.dumps(stamps))))
                count += 1
            except _UNREADABLE:
                continue        # 読めない帳は使われない（read_book も空を返す）
        for name in (f"{day}.json", STATE):      # 印を消すと、次の見回りで、その見本から名前を付けた日も全部見直す
            try:
                (Path(home) / FOLDER / name).unlink(missing_ok=True)
            except OSError:
                pass
    return count


def _still(parsed: dict, rows: dict[str, dict]) -> dict[str, dict]:
    """声の特徴がもう無い日の見本を、いまの記録に合わせる。本人が直してその人の区間が減った日の見本は、
    ほかの人の声が混ざったままなので外す"""
    have: Counter = Counter()
    names = {}
    for s in voices.segments(parsed):
        if s["label"]:
            have[s["label"]] += 1
            names[s["label"]] = str(s["line"].get("speaker") or "")
    return {label: dict(row, name=names[label] if label.startswith("n:") else row["name"])
            for label, row in rows.items() if have[label] >= row["n"]}


def update_book(home: Path, store, book: dict[str, dict], today: datetime.date, cfg: dict) -> int:
    """材料（記録・声の特徴）の変わった日だけ作り直す。変えた日の数"""
    changed = 0
    limit = (today - datetime.timedelta(days=int(cfg["book_days"]))).isoformat()
    for day in [d for d in book if d < limit]:
        del book[day]
        changed += 1
    scan = {(today - datetime.timedelta(days=i)).isoformat() for i in range(int(cfg["scan_days"]))}
    for day in sorted(scan | set(book)):
        record = Path(home) / "records" / f"{day}.json"
        saved = voices.folder(home) / f"{day}.npz"
        spare = Path(cfg["spare"]) / f"{day}.npz" if cfg.get("spare") else None
        source = saved if saved.is_file() else spare if spare is not None and spare.is_file() else None
        if not record.is_file() or (source is None and day not in book):
            continue
        stamp = f"{_stamp(record)}/{_stamp(source)}"
        old = book.get(day)
        if old is not None and old["stamp"] == stamp:
            continue
        parsed = store.day(day)
        if not parsed:
            continue
        if source is None:
            rows = _still(parsed, old["rows"])
        else:
            if source is saved:
                import s26pvoice

                try:
                    vectors = s26pvoice.day_vectors(home, parsed, day)
                except _UNREADABLE:
                    vectors = {}
            else:
                vectors = spare_vectors(cfg["spare"], parsed, day)
            rows = day_rows(parsed, vectors, cfg) if vectors or old is None else _still(parsed, old["rows"])   # 読めなかった日は前のまま
        book[day] = {"stamp": stamp, "rows": rows}
        changed += 1
    return changed


# MARK: - 当てる


def references(book: dict[str, dict], day: str, cfg: dict) -> dict[str, dict]:
    """人ごと（と本人）の見本: その日を除いた、日ごとの真ん中の平均 → {印: {"vec", "n", "work", "name"}}"""
    parts: dict[str, list[tuple[str, dict]]] = {}
    for other in sorted(book):
        if other == day:
            continue
        for label, row in book[other]["rows"].items():
            if not label.startswith("u:"):
                parts.setdefault(label, []).append((other, row))
    out = {}
    for label, rows in parts.items():
        count = sum(row["n"] for _, row in rows)
        center = voices._unit(np.mean(np.stack([row["vec"] for _, row in rows]), axis=0))
        if count < int(cfg["min_ref_clips"]) or center is None:
            continue
        works = [(row["work"], row["n"]) for _, row in rows if row["work"] is not None]
        out[label] = {"vec": center, "n": count, "name": rows[-1][1]["name"],
                      "work": sum(w * n for w, n in works) / sum(n for _, n in works) if works else None}
    return out


def guess(row: dict, refs: dict[str, dict], cfg: dict) -> tuple[str, float, float] | None:
    """1 つの声の真ん中 → (人の印, 近さ, 2 番目との差)。はっきりしない・いちばん近いのが本人・場面が違うときは None"""
    if voices.SELF_LABEL not in refs or len(refs) < 2:
        return None          # 本人の見本が無いうちは、本人の声をほかの人に当ててしまう
    near = sorted(((float(np.dot(ref["vec"], row["vec"])), label) for label, ref in refs.items()), reverse=True)
    top, label = near[0]
    gap = top - near[1][0]
    if label == voices.SELF_LABEL or top < float(cfg["min_near"]) or gap < float(cfg["min_gap"]):
        return None
    ours, theirs = row["work"], refs[label]["work"]
    if ours is not None and theirs is not None and abs(ours - theirs) > float(cfg["scene_gap"]):
        return None
    return label, round(top, 3), round(gap, 3)


def name_day(book: dict[str, dict], day: str, cfg: dict) -> dict[str, dict]:
    """その日の番号 → {"id", "name", "near", "gap", "lines"}（たぶんこの人）"""
    refs = references(book, day, cfg)
    out = {}
    for label, row in (book.get(day) or {"rows": {}})["rows"].items():
        got = guess(row, refs, cfg) if label.startswith("u:") else None
        if got and refs[got[0]]["name"]:
            out[label[2:]] = {"id": got[0][2:], "name": refs[got[0]]["name"], "near": got[1], "gap": got[2], "lines": row["n"]}
    return out


def prove(book: dict[str, dict], cfg: dict) -> tuple[int, int]:
    """名前のある声を隠して、同じやり方で当て直す（名前を付けた数, 合っていた数）"""
    tested = right = 0
    for day, one in book.items():
        named = [label for label in one["rows"] if label.startswith("n:")]
        refs = references(book, day, cfg) if named else {}
        for label in named:
            got = guess(one["rows"][label], refs, cfg)
            if got:
                tested += 1
                right += got[0] == label
    return tested, right


# MARK: - 見回り


def _who(names: dict[str, dict]) -> dict[str, tuple]:
    return {number: (one.get("id"), one.get("name")) for number, one in names.items()}


def run(home: Path, store, config: dict | None, log: Callable[[str], None], heavy: bool,
        today: datetime.date | None = None) -> dict:
    """見本の帳を新しくして、一覧を作り直す。古い日（3 日より前）の一覧は 1 日に 1 回だけ"""
    cfg = settings(config)
    if not cfg["enabled"]:
        return {"skipped": "stopped"}
    if not heavy:
        return {"skipped": "not heavy time"}
    today = today or datetime.date.today()
    base = Path(home) / FOLDER
    with _LOCK:
        book = read_book(home)
        changed = update_book(home, store, book, today, cfg)
        if not any(one["rows"] for one in book.values()):
            return {"skipped": "no voices"}      # まだ測っていない・声の型の名前が違う。前の帳と一覧はそのまま
        if changed:
            write_book(home, book)
    rule = json.dumps([VERSION, voices.MODEL] + [cfg[k] for k in sorted(cfg)], ensure_ascii=False)
    fresh = (today - datetime.timedelta(days=2)).isoformat()
    first = (today - datetime.timedelta(days=int(cfg["scan_days"]) - 1)).isoformat()
    made = {"days": 0, "changed": changed, "voices": 0, "lines": 0}
    digest = hashlib.md5(json.dumps(sorted((day, one["stamp"]) for day, one in book.items())).encode()).hexdigest()
    state = _read(base / STATE)
    current = bool(state) and state.get("book") == digest
    todo = []
    for day in sorted(d for d in book if d >= first):
        old = _read(base / f"{day}.json")
        if state and old and old.get("rule") == rule and (current or (day < fresh and old.get("checked_on") == today.isoformat())):
            continue
        todo.append((day, old))
    if not todo:
        if not current:
            _write(base / STATE, {"book": digest})
        return made
    tested, right = prove(book, cfg)
    held = tested >= int(cfg["proof_need"]) and right < float(cfg["proof_min"]) * tested
    for day, old in todo:
        names = {} if held else name_day(book, day, cfg)
        same = old and _who(old.get("names") or {}) == _who(names)
        if same and old.get("rule") == rule and day >= fresh:
            continue            # 近さの細かい動きだけでは書き直さない（読む側が作り直さないように）
        _write(base / f"{day}.json", {"version": VERSION, "day": day, "checked_on": today.isoformat(), "rule": rule,
                                      "proof": [tested, right], **({"held": True} if held else {}),
                                      "names": old["names"] if same else names})
        made["days"] += not same
        made["voices"] += len(names)
        made["lines"] += sum(v["lines"] for v in names.values())
    _write(base / STATE, {"book": digest})
    limit = (today - datetime.timedelta(days=int(cfg["keep_days"]))).isoformat()
    for path in base.glob("????-??-??.json"):
        if path.stem < limit:
            path.unlink(missing_ok=True)
    if made["days"] or held:
        log(f"声の名前: {made['days']} 日を作り直し・たぶんの声 {made['voices']}（区間 {made['lines']}）・確かめ {right}/{tested}"
            f"{'・当たりが低いので出していません' if held else ''}")
    return dict(made, tested=tested, right=right, held=held)


# MARK: - 読む側


def stamp(home: Path, day: str) -> str:
    """一覧が変わったかを見る印（読む側の控え用）"""
    return _stamp(Path(home) / FOLDER / f"{day}.json")


def names(home: Path, day: str, config: dict | None = None) -> dict[str, dict]:
    """その日の番号 → {"id", "name", "near", …}。止めてあるとき・無いときは空。config が None なら HOME の設定を読む"""
    if config is None:
        config = _read(Path(home) / "config.json")
    if not settings(config)["enabled"] or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return {}
    found = (_read(Path(home) / FOLDER / f"{day}.json") or {}).get("names")
    return {k: v for k, v in found.items() if isinstance(v, dict) and v.get("name")} if isinstance(found, dict) else {}


def apply(parsed: dict | None, got: dict[str, dict]) -> int:
    """読んだ記録（写し）の「人物N」の行に speaker_maybe（たぶんの名前）を添える。話し手の名前は変えない。添えた数"""
    count = 0
    for conversation in (parsed or {}).get("conversations") or [] if got else []:
        if conversation.get("media"):
            continue
        for line in conversation.get("lines") or []:
            label = voices.label_of(line)
            if label and label.startswith("u:") and label[2:] in got and line.get("media") is None:
                line["speaker_maybe"] = got[label[2:]]["name"]
                count += 1
    return count


def maybe_people(conversation: dict) -> list[str]:
    """その会話の「たぶん」の人（出た順）"""
    return list(dict.fromkeys(line["speaker_maybe"] for line in conversation.get("lines") or [] if line.get("speaker_maybe")))
