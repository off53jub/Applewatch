"""LifeLog PC: 品質の記録と夜の流れ（施策 9・10・11。2026-11-13）。

- HOME\\quality-daily.json（母艦の 12「精度の通信簿」が読む。共通の約束の形）:
  {"version": 1, "days": {"YYYY-MM-DD": {"judge_calls": int, "judge_agree_plaud": float|null,
   "night_review_items": int, "same_person_groups": int, "promise_alerts": int}}}
  2026-11-15: 足していく数 "audio_pulled"（iPhone が PC から時計の音声を受け取った数。jobqueue.py）・"cpu_self_s"・
  "cpu_ollama_s"（その日に LifeLog PC と Ollama が使った CPU の秒）・"yield_min"（PC を使っているので母艦の取り込みを譲った分。
  load.py）。add_today で足す（読んでから足して書く。小数は 2 桁に丸める）。
  書くときは必ず読んでから、自分の項目だけを置き換える（ほかの担当の項目・知らない項目は残す）。60 日より古い日は消す。
- 夜の流れ（01:00〜05:00 に1回。重い仕事をしてよい夜の枠の中）: 昨日の分について
  1. judge_calls（帳簿の asr-judge の回数）と judge_agree_plaud（judgecheck.py。昨日〜3日前を測り直す）
  2. 同じ人かも（sameperson.py）→ same_person_groups
  3. 夜の読み直し（nightreview.py）→ night_review_items
  どれが失敗しても、ほかは続ける。済んだ日は HOME\\quality-night.json に覚える（同じ夜に2回しない）。
- GET /same-person（features の "sameperson"。?refresh=1 で今日と昨日を裏で作り直す）・GET /night-review（"nightreview"）。
- 2026-11-15（強化案 56。voices.py）: 夜の流れの頭に「声の特徴を置く」（直近 7 日のまだ測っていない区間。30 分まで）と
  「日をまたぐ組・名前のある人かも」を作る段を足した。昼（08:30〜18:00）と夜の枠の外の 00:00〜01:00・05:00 まででも、
  30 分に 1 回、今日と昨日の新しい区間だけを測り（3 分まで）作り直す。1 日の組（sameperson.py）は置いてある特徴を使い、
  無い区間だけを測る。GET /same-person に "across"・"maybe" を足して返す。quality-daily.json に省ける
  "same_person_across"・"same_person_maybe"（数）を足す。
- 2026-11-22（s21。s21pc.py・plaudmatch.py）: 省ける "plaud_match"（PLAUD と記録の行の文字の合い方 0〜1・null は測れない）・
  "plaud_match_lines"（比べた行の数）・"novoice_sampled"・"novoice_had_voice"（時計が「声が無い」と捨てるはずの区切りの印つきの数と、
  そのうち本当は声があった数。add_today で足す）。新しい区切りが待っているあいだは夜の流れを 1 分おく（jobfirst.py）。
- 2026-12-08（s65 第 2 段。s65night.py）: 夜の流れの最後に「声 → 人の影」（HOME/s65voice/<昨日>.json と登録 enroll.npz）。
  記録・アプリの口は変えない。省ける "s65voice"（会話・単位・固まり・行・決めた・分からない・候補つき・アプリの札との食い違いの数）。
  config.json の "voice_s65_shadow": false で止まる。
- 2026-12-12（s75。ops.py・gpu.py。docs/s75-whisper-gpu-wait.md）: 省ける "whisper_wait_seconds"（whisper が GPU の空きを待っていた秒）・
  "whisper_pending_jobs"（その間に Whisper 抜きで答えた、後で受け取る文字起こしの区切りの数）・"whisper_pending_direct"
  （同じく、その場の聞き取り /transcribe の数）。add_today で足す。
"""

from __future__ import annotations

import datetime
import json
import os
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs

import claude
import jobfirst  # s21 速3: 新しい区切りが待っているあいだは譲る
import judgecheck
import nightreview
import sameperson
import voices

FILE = "quality-daily.json"
NIGHT_FILE = "quality-night.json"
KEEP_DAYS = 60
NIGHT_START, NIGHT_END = 1, 5     # 01:00〜05:00（記録がそろうのを少し待つ）
CHECK_EVERY = 600.0
AGREE_BACK = 3                    # 審判と PLAUD の合い方は、PLAUD が遅れて届くので 3 日前まで測り直す
GETS = ("/same-person", "/night-review", "/speaker-check")
FIELDS = ("judge_calls", "judge_agree_plaud", "night_review_items", "same_person_groups", "promise_alerts")
VOICES_NIGHT_BUDGET = 1800.0      # 夜に声の特徴を測る時間の上限（秒）
VOICES_TICK_BUDGET = 180.0        # 昼の 1 回の上限（秒）
VOICES_REDO_BUDGET = 3000.0       # s39: 型が替わったあとの夜の測り直しの上限（秒。01:00〜05:00 の中・何晩かに分かれてよい）
VOICES_EVERY = 1800.0             # 昼に測り直す間（秒）

_lock = threading.Lock()


class State:
    home: Path | None = None
    store = None
    jobs = None
    base: Callable[[], Path] | None = None
    embed: Callable | None = None
    vad: Callable | None = None  # s66: 音声のファイル → 声のある区間（Silero VAD）。補った終わりの区間を縮めるのに使う
    log: Callable[[str], None] = staticmethod(lambda _m: None)
    thread: threading.Thread | None = None
    refreshing = False
    voices_at = 0.0          # 昼に最後に声の特徴を測った時刻
    voices_busy = False


# MARK: - quality-daily.json


def path(home: Path) -> Path:
    return Path(home) / FILE


def read_daily(home: Path) -> dict:
    try:
        data = json.loads(path(home).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"version": 1, "days": {}}
    if not isinstance(data, dict) or not isinstance(data.get("days"), dict):
        return {"version": 1, "days": {}}
    return data


def update_day(home: Path, day: str, values: dict, now: datetime.date | None = None, add: bool = False) -> dict:
    """その日の項目を置き換える（読んでから書く。ほかの項目は残す）。書いたあとの全体を返す。
    add=True なら、置き換えずに今ある数へ足す（2026-11-15。audio_pulled・cpu_self_s など、1 日のあいだに増える数）"""
    with _lock:
        data = read_daily(home)
        days = data["days"]
        entry = days.get(day) if isinstance(days.get(day), dict) else {}
        if add:
            for key, value in values.items():
                old = entry.get(key)
                old = old if isinstance(old, (int, float)) and not isinstance(old, bool) else 0
                total = old + value
                entry[key] = round(total, 2) if isinstance(total, float) else total
        else:
            entry.update(values)
        days[day] = entry
        limit = ((now or datetime.date.today()) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
        for old in [d for d in days if isinstance(d, str) and d < limit]:
            days.pop(old, None)
        data["version"] = data.get("version") or 1
        target = path(home)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        part.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(part, target)
        return data


def add_today(values: dict, home: Path | None = None, now: datetime.datetime | None = None) -> bool:
    """今日の分に数を足す（audio_pulled・cpu_self_s・cpu_ollama_s・yield_min）。置き場所が分からない・書けないときは False"""
    target = home if home is not None else State.home
    if target is None or not values:
        return False
    moment = now or datetime.datetime.now()
    try:
        update_day(Path(target), moment.date().isoformat(), values, now=moment.date(), add=True)
    except OSError:
        return False
    return True


# MARK: - 夜の流れ


def _night_done(home: Path) -> dict:
    try:
        data = json.loads((Path(home) / NIGHT_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _mark_done(home: Path, day: str, step: str) -> None:
    with _lock:
        data = _night_done(home)
        data.setdefault(day, {})[step] = int(time.time())
        for old in sorted(data)[:-30]:
            data.pop(old, None)
        target = Path(home) / NIGHT_FILE
        part = target.with_name(target.name + ".part")
        part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(part, target)


def find_audio(name: str) -> Path | None:
    """行の音声（HOME/audio に移したもの。無ければ、まだ後で受け取る文字起こしの所にあるもの）"""
    if State.store is not None:
        found = State.store.audio_file(name)
        if found is not None:
            return found
    if State.jobs is not None:
        try:
            candidate = State.jobs.audio_path(name)
            if candidate.is_file():
                return candidate
        except Exception:  # noqa: BLE001
            return None
    return None


def cached(day: str) -> tuple[Callable, Callable]:
    """その日の (find_audio, embed)。embed は置き場所（voices.py）にある区間を測り直さない"""
    names: dict[str, str] = {}

    def find(name: str) -> Path | None:
        found = find_audio(name)
        if found is not None:
            names[str(found)] = name
        return found

    guessed: set[str] | None = None

    def embed(path: Path, ranges: list[tuple[float, float]]) -> list:
        nonlocal guessed
        if guessed is None:  # s66: 終わりを補った行は、ここでは置かない（update_day が VAD で終わりを合わせて置く）
            guessed = set()
            for s in voices.segments((State.store.day(day) if State.store is not None else None) or {}):
                if s["guessed"]:
                    guessed.add(voices.key_start(s["key"]))
        return voices.cached_embed(State.home, day, names.get(str(path)), path, ranges, State.embed, guessed)

    return find, embed


def run_voices(days: int, budget: float, today: datetime.date | None = None) -> dict | None:
    """直近 days 日のまだ測っていない区間を測り（budget 秒まで）、日をまたぐ組・名前のある人かもを作り直す。数だけを返す"""
    if State.home is None or State.store is None or State.embed is None or State.voices_busy:
        return None
    State.voices_busy = True
    try:
        today = today or datetime.date.today()
        # s66: 終わりを補った区間は VAD で終わりを合わせて測る。文字起こしの仕事が待っていれば音声 1 つごとの切れ目で譲る
        added = voices.update_recent(State.home, State.store, find_audio, State.embed, days, budget, today,
                                     vad=State.vad, yield_to=jobfirst.busy)
        built = voices.run(State.home, State.store, State.log, today)
        update_day(State.home, today.isoformat(), {"same_person_across": len(built["across"]),
                                                   "same_person_maybe": len(built["maybe"])})
        return {"added": added["added"], "across": len(built["across"]), "maybe": len(built["maybe"])}
    finally:
        State.voices_busy = False


def judge_stats(home: Path, day: str, base: Path | None) -> dict:
    values: dict = {"judge_calls": claude.LEDGER.day_calls(day, claude.JUDGE_PURPOSE)}
    if base is not None:
        try:
            values["judge_agree_plaud"] = judgecheck.measure(Path(home), base, [day])[day]["agree"]
        except Exception:  # noqa: BLE001 — 測れなければ null
            values["judge_agree_plaud"] = None
    return values


def run_night(today: datetime.date | None = None,
              steps: tuple = ("judge", "voices", "sameperson", "night", "s65voice")) -> dict:
    """昨日の分の夜の流れ（済んだ段は飛ばす）。数だけを返す"""
    home = State.home
    if home is None:
        return {}
    today = today or datetime.date.today()
    day = (today - datetime.timedelta(days=1)).isoformat()
    done = _night_done(home).get(day, {})
    log = State.log
    out: dict = {}
    if "judge" in steps and "judge" not in done:
        try:
            base = State.base() if State.base else None
            for back in range(1, AGREE_BACK + 1):
                d = (today - datetime.timedelta(days=back)).isoformat()
                values = judge_stats(home, d, base)
                if back > 1:
                    # 前の日は、測れたときだけ合い方を足す（回数は前の夜に書いてある）
                    values = {k: v for k, v in values.items() if k == "judge_agree_plaud" and v is not None}
                if values:
                    update_day(home, d, values)
            out["judge"] = True
            _mark_done(home, day, "judge")
        except Exception as error:  # noqa: BLE001
            log(f"品質の記録（審判）を書けませんでした: {type(error).__name__}")
    if "voices" in steps and "voices" not in done and State.embed is not None:
        try:
            # s39: 型が替わった日が残っていれば、過去 30 日（voices.REDO_DAYS）を新しい日から測り直す（予算は長め）
            redo = voices.night_days(home, State.store, today)
            got = run_voices(redo, VOICES_REDO_BUDGET if redo > voices.WINDOW else VOICES_NIGHT_BUDGET, today)
            if got is not None:
                out["voices"] = got
                _mark_done(home, day, "voices")
        except Exception as error:  # noqa: BLE001
            log(f"声の名寄せを作れませんでした: {type(error).__name__}")
    if "sameperson" in steps and "sameperson" not in done and State.embed is not None:
        try:
            find, embed = cached(day)
            groups = sameperson.run_day(home, State.store, day, find, embed, log)
            if groups is not None:
                update_day(home, day, {"same_person_groups": groups})
                out["sameperson"] = groups
            _mark_done(home, day, "sameperson")
        except Exception as error:  # noqa: BLE001
            log(f"同じ人かもを作れませんでした: {type(error).__name__}")
    if "night" in steps and "night" not in done:
        try:
            items = nightreview.run_day(home, State.store, day, log)
            if items is not None:
                update_day(home, day, {"night_review_items": items})
                out["night"] = items
            _mark_done(home, day, "night")
        except Exception as error:  # noqa: BLE001
            log(f"夜の読み直しをできませんでした: {type(error).__name__}")
    if "s65voice" in steps and "s65voice" not in done:
        # s65 第 2 段（2026-12-08）: 声 → 人の新しい決め方を影で回す（HOME/s65voice/ にだけ書く。記録・アプリの口は変えない。
        # 声の特徴は置いてある分だけ・新しく測らない。config.json の "voice_s65_shadow": false で止まる）。最後の段に置く
        try:
            import s65night

            got = s65night.nightly(home, State.store, today, log, update_day=update_day)
            if got is not None:
                out["s65voice"] = got.get("decided", 0)
            _mark_done(home, day, "s65voice")
        except Exception as error:  # noqa: BLE001 — 影が失敗しても、ほかの夜の段は済んでいる
            log(f"s65 声の影を作れませんでした: {type(error).__name__}")
    return out


def in_window(moment: datetime.datetime) -> bool:
    return NIGHT_START <= moment.hour < NIGHT_END


def voices_tick(moment: datetime.datetime | None = None) -> dict | None:
    """夜の流れの外で、重い仕事をしてよい時間なら 30 分に 1 回、今日と昨日の新しい区間だけを測って作り直す"""
    moment = moment or datetime.datetime.now()
    if in_window(moment) or not voices.heavy_ok(moment) or time.time() - State.voices_at < VOICES_EVERY:
        return None
    State.voices_at = time.time()
    return run_voices(2, VOICES_TICK_BUDGET, moment.date())


def _loop() -> None:
    while True:
        if jobfirst.busy():  # s21 速3: 新しい区切りを先に。1 分おいて見直す
            time.sleep(60)
            continue
        try:
            if in_window(datetime.datetime.now()):
                run_night()
            else:
                voices_tick()
        except Exception as error:  # noqa: BLE001 — 夜の流れが止まっても、受け付けは続ける
            State.log(f"夜の流れ: {type(error).__name__}")
        time.sleep(CHECK_EVERY)


def start(home: Path, store, jobs, base: Callable[[], Path] | None, embed: Callable | None,
          log: Callable[[str], None], vad: Callable | None = None) -> None:
    """夜の流れを始める（lifelog_pc.py の start_v6 から）。store（記録）が無ければ始めない"""
    State.home, State.store, State.jobs, State.base, State.embed, State.log = Path(home), store, jobs, base, embed, log
    State.vad = vad
    if store is None or State.thread is not None:
        return
    State.thread = threading.Thread(target=_loop, name="quality-night", daemon=True)
    State.thread.start()


def features() -> list[str]:
    if State.home is None or State.store is None:
        return []
    found = ["nightreview"]
    if State.embed is not None:
        found.insert(0, "sameperson")
        found.append("spkcheck")  # 2026-11-16: GET /speaker-check（話し手の見比べ。voices.py）
    return found


# MARK: - GET /same-person・/night-review


def refresh_same_person() -> bool:
    """今日と昨日の「同じ人かも」を裏で作り直す（作り直している最中なら何もしない）。始めたら True"""
    if State.refreshing or State.home is None or State.embed is None or State.store is None:
        return False
    State.refreshing = True

    def work() -> None:
        try:
            today = datetime.date.today()
            for back in (0, 1):
                d = (today - datetime.timedelta(days=back)).isoformat()
                find, embed = cached(d)
                groups = sameperson.run_day(State.home, State.store, d, find, embed, State.log)
                if groups is not None:
                    update_day(State.home, d, {"same_person_groups": groups})
            # 日をまたぐ組・名前のある人かも（測ってある分だけで作り直す。測るのは夜と昼の見回り）
            built = voices.run(State.home, State.store, State.log, today)
            update_day(State.home, today.isoformat(), {"same_person_across": len(built["across"]),
                                                       "same_person_maybe": len(built["maybe"])})
        except Exception as error:  # noqa: BLE001
            State.log(f"同じ人かもを作り直せませんでした: {type(error).__name__}")
        finally:
            State.refreshing = False

    threading.Thread(target=work, name="same-person", daemon=True).start()
    return True


def http_get(handler, url) -> None:
    """認証は呼ぶ側（lifelog_pc.py）が済ませてから"""
    if State.home is None:
        handler.send_json(200, {"available": False, "reason": "記録の機能が動いていません"})
        return
    try:
        if url.path == "/same-person":
            query = parse_qs(url.query or "")
            started = (query.get("refresh") or ["0"])[0] == "1" and refresh_same_person()
            body = sameperson.read(State.home)
            # 2026-11-15（強化案 56）: 日をまたぐ組・名前のある人かも（voices.py。無ければ足さない）
            extra = voices.read_extra(State.home)
            if extra.get("across") or extra.get("maybe"):
                if not body.get("available"):
                    body = {"available": True, "generated_at": "", "days": []}
                body.update(extra)
            if started or State.refreshing:
                body["refreshing"] = True
            try:  # s22 確1・確3・確6: s-norm の点・低い組を隠す・区切りをまたぐ組と人数の組（s22voice.py）
                import s22voice

                body = s22voice.adjust_same_person(State.home, body, s22voice.current_config())
            except Exception:  # noqa: BLE001 — 足せなくても今までの答えは返す
                pass
            # s24 当1（取り決め C4）: 「同じ人か」の問いは config.json の "same_person_ask": true のときだけ出す（初めは出さない）
            import s24rules

            body = s24rules.hold_same_person(body)
            handler.send_json(200, body)
        elif url.path == "/speaker-check":
            handler.send_json(200, voices.read_check(State.home))
        else:
            handler.send_json(200, nightreview.read(State.home))
    except Exception as error:  # noqa: BLE001
        handler.send_json(500, {"error": f"読めませんでした: {type(error).__name__}"})
