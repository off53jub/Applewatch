"""LifeLog PC: 夜の聞き直しで、行になっていない短い返事を拾い直す（2026-12-15。外部レビュー 2026-12-14 の後半）。

なぜ
----
「はい」「違います」「うん」のような短い返事が記録から抜ける。前半（端末の文字が空でも PC の文字があれば使う）は
PR #214 で直した。残りは、ふだんの夜の聞き直し（iPhone の runNightly）が「もうある会話の行」からしか選ばないこと。
一度も行にならなかった短い返事は、夜にも聞き直されない。ここは、家の PC の夜の流れ（s26pc.night。00:00〜05:00・
新しい区切りが待っていないとき・1 晩 NIGHT_BUDGET まで）の 1 段として、行の無い短い声を PC のモデルで聞き直す。

選び方（数はどれも仮）
- 見る区切り: 後で受け取る文字起こし（HOME/jobs）で文字にし終えた、きのうと おととい（DAYS）の区切りのうち、
  PC が測った声の合計（voiced_seconds）が VOICE_MAX 秒未満のもの。声を測れていない区切り（voiced_seconds が無い）も見る。
  声が 0 秒の区切り（声の区間が 1 つも無い）は、同じ探し方では何も出ないので開かない。音声が PC に無い区切り・
  PC の答え（.result）が もう無い区切りも見ない。
- 区間: その区切りの声の区間を、ふだんと同じ探し方（find_voice。Silero VAD）で探し直し、SEG_MAX 秒以下のものだけ。
  記録（HOME/records/<日>.json。iPhone が送った会話）に、もうその区間の行があるもの（同じ音声の位置か、ほかの端末でも
  同じ時刻の行）は選ばない。
- 外す決まり（今までの見張りをそのまま使う。弱めない）:
  - 寝ているあいだ・独りの物音: 前後 CONTEXT 秒に「自分」の行（テレビなどの印の無い会話）が無ければ選ばない
    （本人が起きて話している所の返事だけ。PC には睡眠の時刻が無いので、話している所かどうかで見る）。
  - テレビ・動画・放送: 前後 CONTEXT 秒の行に、テレビなどの印（行・会話の media）・GET /media-marks の印
    （s53 の Opus・s58 の音の決まり・s61 の外出中の iPad）・音の印「音楽」「拍手・笑い」（s58sound.SOUNDS）があるか、
    PC で動画・音楽を再生していた時間（s22media.near）なら選ばない。
  - 周りの人の声: 区間の音の大きさが、前後の「自分」の行の大きさ（s22 の levels。無ければその場で測る）より
    s22 の「遠い声」と同じ far_db（12 dB）以上小さければ選ばない。比べられなければ選ばない。
  - 雑音・作り話: 下の「2 つ以上のモデルがそろう」だけを残す。Whisper の決まり文句（s22text.is_extra_junk）・
    言いよどみだけの文（えーと など）・TEXT_MAX 字より長い文は捨てる。
- 聞き直し: 区間の前後を PAD 秒広げ、今読み込んでいるモデル全部（Haas-ja・ReazonSpeech・Whisper・あなた向け など）で
  文字にする（その日の言葉のヒントは渡さない）。区間ごとのモデルの票（votes）のうち、
  **2 つ以上のモデルが同じ文**（judgecheck.norm で同じ）になり、その中に Whisper の仲間（s22text.INVENTING）でない
  モデルが 1 つ以上あるときだけ残す。雑音を除いた票（haas_e・reazon_e）は同じモデルなので数えない。
  そろった組が 2 つあれば（食い違い）残さない。
- 1 晩に文字にし直すのは NIGHT_MAX 区間まで・音声を開くのは SCAN_MAX 区切りまで。新しい区切りが待っていれば
  （jobfirst.busy）、その場でやめて次の夜に回す（PC のふだんの文字起こしが先）。GPU は今のモデルをそのまま使い、
  ほかの道具から GPU を取り上げない（夜の段は s26pc の決まりで、学び直し中・新しい区切りがあるときは動かない）。

置き場所（記録・edits・iPhone の行は変えない。音声は PC の外に出さない。言語モデル・外の API は使わない）
- HOME/short-replies/<日>.json: {"day", "generated_at", "version", "items": [{"id", "day", "audio", "offset", "end",
  "line_time", "text", "engines", "short_reply": true, "source": "night-short-recheck", "at"}]}
- HOME/short-replies/state.json: 聞き直した区間と、見終えた区切り（同じものを二度聞かない）。KEEP_DAYS 日で消す。
- GET /short-replies?day=YYYY-MM-DD（合言葉つき。features の "shortreplies"）→ 上の形（無い日は items が空）。
  アプリ・母艦がこの印（short_reply・source）で、ふだんの行と見分けて取り込む（取り込みはまだ。仮）。
- 記録（log.txt）と s26 の夜の数には数だけ（文・名前は書かない）。
config.json の "short_recheck": false で止まる（書かなければオン）。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs

import numpy as np

import haas15

SWITCH = "short_recheck"
FEATURE = "shortreplies"
GETS = ("/short-replies",)
FOLDER = "short-replies"
STATE = "state.json"
SOURCE = "night-short-recheck"
VERSION = 1
RATE = 16000
DAYS = 2                # きのうと おととい
VOICE_MAX = 3.0         # 仮: 区切りの声の合計がこれ未満（端末の「声が 3 秒未満」と同じ幅）
SEG_MAX = 3.0           # 仮: 1 つの声の区間がこれ以下
PAD = 0.3               # 仮: 言い始め・言い終わりが切れないよう前後を広げる（ふだんは 0.1 秒）
NIGHT_MAX = 20          # 仮: 1 晩に文字にし直す区間の数（直近 3 日の実測で 1 日 1〜3 区間。夜が目に見えて延びない数）
SCAN_MAX = 200          # 仮: 1 晩に音声を開く区切りの数
CONTEXT = 30.0          # 仮: 前後これだけの秒に「自分」の行があること・テレビなどの印が無いこと
COVER_SLACK = 1.0       # 記録の行がこの近さにあれば「もう行がある」
TEXT_MAX = 16           # 仮: これより長い文は短い返事とみなさない
FAR_DB = 12.0           # s22voice.DEFAULTS["far_db"] と同じ（「遠い声」の決まり）
KEEP_DAYS = 14
SELF_NAME = "自分"      # records.SELF_NAME と同じ
SELF_ID = "me"          # records.SELF_ID と同じ
DAY_FORMAT = "%Y-%m-%d"


def on(config: dict | None) -> bool:
    return (config or {}).get(SWITCH) is not False


def features(config: dict | None = None) -> list[str]:
    return [FEATURE] if on(config) else []


def folder(home: Path) -> Path:
    return Path(home) / FOLDER


def _read(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, body) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)


def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def _seconds(value) -> float | None:
    """行の時刻（1970 年からのミリ秒か ISO 8601）→ 1970 年からの秒"""
    if _num(value):
        return float(value) / 1000.0
    try:
        return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def iso_ms(seconds: float) -> str:
    """1970 年からの秒 → "2026-11-07T06:58:25.123Z"（records.iso_ms と同じ書き方）"""
    ms = int(round(seconds * 1000))
    moment = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(milliseconds=ms)
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{ms % 1000:03d}Z"


def job_audio(home: Path, name: str) -> Path | None:
    """区切りの音声（仕事の置き場の .audio → 残してある音声 audio/<日>/<名前>）"""
    mine = Path(home) / "jobs" / (hashlib.sha256(name.encode("utf-8")).hexdigest()[:32] + ".audio")
    if mine.is_file():
        return mine
    kept = Path(home) / "audio" / f"{name[:4]}-{name[4:6]}-{name[6:8]}" / name
    return kept if kept.is_file() else None


def _is_self(line: dict) -> bool:
    return line.get("speakerID") == SELF_ID or line.get("speaker") == SELF_NAME


# MARK: - その日の記録から作る手がかり


def day_context(parsed: dict | None, marked: set[int] | None = None) -> dict | None:
    """記録の 1 日分 → {"lines": [(始まり, 終わり, 音声, 位置)], "self": [(秒, 行)], "bad": [秒], "names": {音声: 仕事}}。
    記録が無ければ None。
    bad はテレビなどの印のある行（行・会話の media・GET /media-marks の印・音の印「音楽」「拍手・笑い」）の時刻"""
    import s58sound

    if not isinstance(parsed, dict) or not isinstance(parsed.get("conversations"), list):
        return None
    names = parsed.get("audio_names") if isinstance(parsed.get("audio_names"), dict) else {}
    marked = marked or set()
    out: dict = {"lines": [], "self": [], "bad": [], "names": names}
    for conversation in parsed["conversations"]:
        if not isinstance(conversation, dict):
            continue
        media_talk = bool(conversation.get("media"))
        for line in conversation.get("lines") or []:
            if not isinstance(line, dict):
                continue
            moment = _seconds(line.get("time"))
            if moment is None:
                continue
            offset, end = line.get("offset"), line.get("end")
            length = float(end) - float(offset) if _num(offset) and _num(end) and end > offset else 1.0
            audio = line.get("audio") if isinstance(line.get("audio"), str) else None
            out["lines"].append((moment, moment + length, names.get(audio, audio) if audio else None,
                                 float(offset) if _num(offset) else None))
            bad = media_talk or line.get("media") is not None or line.get("sound") in s58sound.SOUNDS \
                or int(round(moment * 1000)) in marked
            if bad:
                out["bad"].append(moment)
            elif _is_self(line):
                out["self"].append((moment, line))
    return out


def marked_ms(items: list[dict] | None, day: str) -> set[int]:
    """GET /media-marks の項目（s58sound.merged_feed の items）→ その日の印の付いた行の時刻（ミリ秒）"""
    out = set()
    for item in items or []:
        if not isinstance(item, dict) or item.get("day") != day:
            continue
        moment = _seconds(item.get("line_time"))
        if moment is not None:
            out.add(int(round(moment * 1000)))
    return out


def covered(ctx: dict, name: str, start: float, end: float, begin: float) -> bool:
    """その区間の行がもう記録にあるか（同じ音声の位置か、どの端末でも同じ時刻の行）"""
    a, b = begin + start, begin + end
    for line_start, line_end, audio, offset in ctx["lines"]:
        if audio == name and offset is not None and start - COVER_SLACK <= offset <= end + COVER_SLACK:
            return True
        if line_start <= b + COVER_SLACK and line_end >= a - COVER_SLACK:
            return True
    return False


def guard(ctx: dict, a: float, b: float, media_near: Callable[[int], bool] | None = None) -> str | None:
    """外す理由（無ければ None）。a・b は区間の始まりと終わり（1970 年からの秒）"""
    if any(a - CONTEXT <= t <= b + CONTEXT for t in ctx["bad"]):
        return "media"
    if media_near is not None:
        try:
            if media_near(int(round(a * 1000))):
                return "pc_media"
        except Exception:  # noqa: BLE001 — 読めなければ印は無いとみなす（ほかの見張りは残る）
            pass
    if not any(a - CONTEXT <= t <= b + CONTEXT for t, _ in ctx["self"]):
        return "no_self"
    return None


def level_db(samples: np.ndarray) -> float | None:
    """音の大きさ（dB。s22voice._db と同じ測り方）"""
    if len(samples) == 0:
        return None
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    return round(20 * np.log10(max(rms, 1e-7)), 1)


def clip(audio: np.ndarray, start: float, end: float) -> np.ndarray:
    a, b = max(0, int(start * RATE)), min(len(audio), int(end * RATE))
    return np.ascontiguousarray(audio[a:b], dtype=np.float32) if b > a else np.zeros(0, dtype=np.float32)


def self_level(home: Path, day: str, ctx: dict, a: float, b: float, load_audio, cache: dict) -> float | None:
    """前後 CONTEXT 秒の「自分」の行の大きさの真ん中（s22 の levels。無い行は、その場で音声から測る）"""
    levels = cache.get(("levels", day))
    if levels is None:
        body = _read(Path(home) / "s22" / "levels" / f"{day}.json", {}) or {}
        levels = body.get("lines") if isinstance(body.get("lines"), dict) else {}
        cache[("levels", day)] = levels
    found = []
    for moment, line in ctx["self"]:
        if not a - CONTEXT <= moment <= b + CONTEXT:
            continue
        audio, offset, end = line.get("audio"), line.get("offset"), line.get("end")
        if not isinstance(audio, str) or not _num(offset) or not _num(end) or end <= offset:
            continue
        key = f"{audio}|{float(offset):.2f}|{float(end):.2f}"   # voices.seg_key と同じ形
        db = levels.get(key)
        if not _num(db):
            if ("audio", audio) not in cache:
                path = job_audio(home, (ctx.get("names") or {}).get(audio, audio))
                try:
                    cache[("audio", audio)] = load_audio(path.read_bytes()) if path is not None else None
                except Exception:  # noqa: BLE001
                    cache[("audio", audio)] = None
            samples = cache[("audio", audio)]
            db = level_db(clip(samples, float(offset), float(end))) if samples is not None else None
        if _num(db):
            found.append(float(db))
    return float(np.median(found)) if found else None


# MARK: - 2 つ以上のモデルがそろうか


def agreed_short(votes: dict | None, strip: Callable[[str], str] | None = None) -> tuple[tuple[str, list[str]] | None, str]:
    """((文, [そろったモデル]) か None, 理由)。理由は "ok"・"none"（そろわない）・"split"（そろった組が 2 つ）・
    "whisper_only"（Whisper の仲間どうしだけ）・"junk"（決まり文句・言いよどみだけ）・"long"（短い返事でない）"""
    import judgecheck
    import s22text

    groups: dict[str, list[tuple[str, str]]] = {}
    for engine, text in haas15.without(votes or {}).items():
        if not isinstance(text, str) or not text.strip() or str(engine).endswith("_e"):
            continue
        n = judgecheck.norm(text)
        if n:
            groups.setdefault(n, []).append((str(engine), text.strip()))
    pairs = {n: rows for n, rows in groups.items() if len(rows) >= 2}
    if not pairs:
        return None, "none"
    good = {n: rows for n, rows in pairs.items() if any(e not in s22text.INVENTING for e, _ in rows)}
    if not good:
        return None, "whisper_only"
    if len(good) > 1:
        return None, "split"
    n, rows = next(iter(good.items()))
    rows.sort(key=lambda r: (r[0] in s22text.INVENTING, r[0]))   # 作り話をしにくいモデルの文を先に
    text = rows[0][1]
    if s22text.is_extra_junk(text) or not judgecheck.norm(strip(text) if strip is not None else text):
        return None, "junk"
    if len(n) > TEXT_MAX:
        return None, "long"
    return (text, [r[0] for r in rows]), "ok"


# MARK: - 選ぶ


def _days(today: datetime.date) -> list[str]:
    return [(today - datetime.timedelta(days=i)).isoformat() for i in range(DAYS, 0, -1)]


def candidates(home: Path, today: datetime.date, done: set[str]) -> list[dict]:
    """[{name, begin, day, meta, audio_seconds}]（古い区切りから）。声が VOICE_MAX 秒未満か測れていない・文字にし終えた・
    答えと音声が PC に残っている・まだ見終えていない区切り"""
    import judgecheck

    wanted = set(_days(today))
    out = []
    for path in (Path(home) / "jobs").glob("*.json"):
        meta = _read(path, None)
        if not isinstance(meta, dict) or meta.get("status") != "done":
            continue
        name = str(meta.get("id") or "")
        if not name or name in done:
            continue
        begin = judgecheck.chunk_epoch(name)
        if begin is None:
            continue
        day = datetime.date.fromtimestamp(begin).isoformat()
        if day not in wanted:
            continue
        voiced = meta.get("voiced_seconds")
        if _num(voiced) and not 0 < float(voiced) < VOICE_MAX:
            continue
        if not path.with_suffix(".result").is_file():
            continue
        out.append({"name": name, "begin": begin, "day": day, "meta": meta,
                    "audio_seconds": float(meta.get("audio_seconds") or 0) if _num(meta.get("audio_seconds")) else 0.0})
    out.sort(key=lambda x: (x["begin"], x["name"]))
    return out


def _near_self(ctx: dict, begin: float, seconds: float) -> bool:
    """区切りのどこかが「自分」の行の前後 CONTEXT 秒に入るか（音声を開く前のふるい）"""
    return any(begin - CONTEXT <= t <= begin + max(seconds, 1.0) + CONTEXT for t, _ in ctx["self"])


# MARK: - 夜の段


def run(home: Path, store, today: datetime.date, asr, load_audio, find_voice, config: dict | None = None,
        deadline: float | None = None, busy: Callable[[], bool] | None = None, strip: Callable[[str], str] | None = None,
        media_near: Callable[[int], bool] | None = None, marks: list[dict] | None = None,
        log: Callable[[str], None] | None = None, night_max: int = NIGHT_MAX, scan_max: int = SCAN_MAX) -> dict:
    """1 晩の分。数だけを返す（文は返さない）。
    asr(音声, [(始まり, 終わり)]) は Ensemble.transcribe と同じ形の行（"votes" つき）を返す。
    find_voice(音声) はふだんと同じ声の区間。store.day(日) は記録の 1 日分（無ければ None）"""
    started = time.time()
    out = {"asked": 0, "kept": 0, "disagree": 0, "segments": 0, "chunks": 0, "covered": 0, "guarded": {},
           "rejected": {}, "capped": False, "yielded": False}
    if not on(config):
        return {"off": True}
    state_path = folder(home) / STATE
    state = _read(state_path, {}) or {}
    seen = state.get("segments") if isinstance(state.get("segments"), dict) else {}
    done = state.get("chunks") if isinstance(state.get("chunks"), dict) else {}
    final_day = (today - datetime.timedelta(days=DAYS)).isoformat()
    contexts: dict[str, dict | None] = {}
    cache: dict = {}
    kept: dict[str, list[dict]] = {}

    def count(kind: str, why: str) -> None:
        out[kind][why] = out[kind].get(why, 0) + 1

    for item in candidates(home, today, set(done)):
        if deadline is not None and time.time() > deadline:
            out["capped"] = True
            break
        if busy is not None and busy():
            out["yielded"] = True   # 新しい区切りが待っている。ふだんの文字起こしを先に
            break
        if out["asked"] >= night_max or out["chunks"] >= scan_max:
            out["capped"] = True
            break
        name, day, begin = item["name"], item["day"], item["begin"]
        if day not in contexts:
            parsed = None
            try:
                parsed = store.day(day) if store is not None else None
            except Exception:  # noqa: BLE001
                parsed = None
            contexts[day] = day_context(parsed, marked_ms(marks, day))
        ctx = contexts[day]
        if ctx is None:
            count("guarded", "no_record")   # 記録がまだ無い日は、次の夜にもう一度見る
            continue
        if not _near_self(ctx, begin, item["audio_seconds"]):
            count("guarded", "no_self")
            if day <= final_day:
                done[name] = {"day": day}
            continue
        path = job_audio(home, name)
        if path is None:
            done[name] = {"day": day}
            continue
        try:
            audio = load_audio(path.read_bytes())
        except Exception:  # noqa: BLE001
            done[name] = {"day": day}
            continue
        out["chunks"] += 1
        duration = len(audio) / RATE
        try:
            regions = [(float(a), float(b)) for a, b in find_voice(audio) if b > a]
        except Exception:  # noqa: BLE001
            regions = []
        todo: list[tuple[float, float]] = []
        retry = False
        for start, end in regions:
            if end - start > SEG_MAX:
                continue
            key = f"{name}|{start:.2f}"
            if key in seen:
                continue
            out["segments"] += 1
            if covered(ctx, name, start, end, begin):
                out["covered"] += 1
                continue
            why = guard(ctx, begin + start, begin + end, media_near)
            if why is None:
                ref = self_level(home, day, ctx, begin + start, begin + end, load_audio, cache)
                db = level_db(clip(audio, start, end))
                if ref is None or db is None:
                    why = "no_level"
                elif ref - db >= FAR_DB:
                    why = "far"
            if why is not None:
                count("guarded", why)
                retry = retry or why in ("no_self", "media")   # きのうの分は、記録が増えてからもう一度見る
                continue
            todo.append((start, end))
        room = night_max - out["asked"]
        if len(todo) > room:
            todo, retry = todo[:room], True
            out["capped"] = True
        if todo:
            windows = [(round(max(0.0, a - PAD), 2), round(min(duration, b + PAD), 2)) for a, b in todo]
            try:
                lines = asr(audio, windows)
            except Exception as error:  # noqa: BLE001 — 文字にできなければ、次の夜にもう一度
                count("rejected", type(error).__name__)
                retry = True
                lines = None
            if lines is not None:
                for (start, end), (wa, _wb) in zip(todo, windows):
                    out["asked"] += 1
                    line = next((x for x in lines if isinstance(x, dict) and _num(x.get("start"))
                                 and abs(float(x["start"]) - wa) < 0.06), None)
                    got, why = agreed_short((line or {}).get("votes"), strip) if line is not None else (None, "none")
                    seen[f"{name}|{start:.2f}"] = {"day": day, "verdict": why}
                    if got is None:
                        count("rejected", why)
                        if why in ("none", "split", "whisper_only"):
                            out["disagree"] += 1
                        continue
                    text, engines = got
                    moment = begin + start
                    kept.setdefault(day, []).append({
                        "id": hashlib.sha1(f"{name}|{start:.2f}".encode()).hexdigest()[:16], "day": day, "audio": name,
                        "offset": round(start, 2), "end": round(end, 2), "line_time": iso_ms(moment), "text": text[:100],
                        "engines": engines, "short_reply": True, "source": SOURCE,
                        "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")})
                    out["kept"] += 1
        if day <= final_day or not retry:
            done[name] = {"day": day}
    for day, items in kept.items():
        path = folder(home) / f"{day}.json"
        body = _read(path, {}) or {}
        have = [x for x in body.get("items") or [] if isinstance(x, dict)] if body.get("day") == day else []
        ids = {x.get("id") for x in have}
        _write(path, {"day": day, "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "version": VERSION, "items": have + [x for x in items if x["id"] not in ids]})
    limit = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    seen = {k: v for k, v in seen.items() if isinstance(v, dict) and str(v.get("day") or "") >= limit}
    done = {k: v for k, v in done.items() if isinstance(v, dict) and str(v.get("day") or "") >= limit}
    _write(state_path, {"segments": seen, "chunks": done})
    prune(home, today)
    out["seconds"] = round(time.time() - started, 1)
    if log is not None:
        log(f"短い返事の聞き直し: 文字にし直した区間 {out['asked']}・残した {out['kept']}・そろわない {out['disagree']}・"
            f"開いた区切り {out['chunks']}・もう行がある {out['covered']}・外した "
            + ("・".join(f"{k} {v}" for k, v in out["guarded"].items()) or "0") + f"・{out['seconds']} 秒"
            + ("（上限で止めた）" if out["capped"] else "") + ("（新しい区切りに譲った）" if out["yielded"] else ""))
    return out


def prune(home: Path, today: datetime.date) -> None:
    limit = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    for path in folder(home).glob("????-??-??.json"):
        if path.stem < limit:
            try:
                path.unlink()
            except OSError:
                pass


# MARK: - GET /short-replies


def read(home: Path, day: str) -> tuple[int, dict]:
    """(HTTP の番号, 中身)。読むだけ"""
    try:
        datetime.datetime.strptime(str(day), DAY_FORMAT)
    except ValueError:
        return 400, {"error": "day は YYYY-MM-DD で"}
    empty = {"available": True, "day": day, "generated_at": "", "version": VERSION, "items": []}
    body = _read(folder(home) / f"{day}.json", None)
    if not isinstance(body, dict) or body.get("day") != day or not isinstance(body.get("items"), list):
        return 200, empty
    items = []
    for x in body["items"]:
        if not isinstance(x, dict) or not isinstance(x.get("text"), str) or not isinstance(x.get("audio"), str) \
                or not _num(x.get("offset")) or x.get("short_reply") is not True:
            continue
        items.append({k: x.get(k) for k in ("id", "day", "audio", "offset", "end", "line_time", "text", "engines",
                                             "short_reply", "source")})
    return 200, {**empty, "generated_at": str(body.get("generated_at") or ""), "items": items}


def http_get(handler, query: str, home: Path) -> None:
    """認証は呼ぶ側（lifelog_pc.py）が済ませてから"""
    day = (parse_qs(query or "").get("day") or [""])[0]
    status, body = read(home, day)
    handler.send_json(status, body)
