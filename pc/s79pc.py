"""s79（2026-12-13。docs/s79-pc.md）: 追記 33 のうち、家の PC と「時計・iPhone → PC」の受け渡しの分。

どれも config.json で止められる。数はどれも仮（測ってから直す）。言語モデルは呼ばない・0 円。

- 33-13 時計の「生きている」: GET /w/alive（時計の外の道）・GET /watch-alive（家の中）。録音中の時計から 2 回続けて
        届かなければ、急ぎの口（s24pc.send_urgent）で 1 回だけ知らせる。止める: "watch_alive": false
- 33-14 iPhone の様子が昼に 45 分無ければ、静かな知らせ（wake）で起こす。1 日 20 回まで。止める: "wake_idle_minutes": 0
- 33-19 待ちが 100 個を超えたら軽い道（雑音を除いた票を後回し。答えに「まだ」の印を付け、夜の聞き直しに任せる）。
        止める: "queue_light_over": 0
- 33-20 満杯で断るときに「何秒後に来て」（retry_after・Retry-After）を返す。上限 600 秒。止める: "queue_retry_after": false
- 33-21 「この音声はもう持っている？」: GET /w/have・GET /jobs-have（名前を 50 個まで）。持っている名前だけ返す
- 33-24 時計が充電中に録った区切りの印（POST /jobs の省ける wcharge=1）を、仕事の覚えと日ごとの数に残す
- 33-26 待ちが多い間だけ、LifeLog PC の優先度を「通常以上」に上げる。止める: "asr_priority": "normal"
- 33-27 待ちの数と終わる見込み（GET /hello の省ける "queue"）
- 33-32 家での人物N の急増の決まり（1 時間に 5 種類まで。超えた分は「部屋の声」）。数えるだけ（記録は変えない）
- 33-36 昼は軽いモデルだけにする切り替え（既定はオフ）: "whisper_daytime": false
- 33-37 Whisper 抜きで書いた区切りと、夜の聞き直しで Whisper の票が入った答えを、日ごとに数える

置き場所: HOME/s79/（watch-alive.json・wake.json）。日ごとの数は quality-daily.json（省ける項目）。
"""

from __future__ import annotations

import collections
import datetime
import json
import os
import re
import threading
import time
from pathlib import Path

FOLDER = "s79"
FEATURES = ["queueinfo", "retryafter", "jobshave", "watchalive", "wcharge"]

# 33-13
ALIVE_EVERY = 1800.0          # 仮: 時計が「生きている」を送る間（秒。時計が every= で言ってくれば、そちら）
ALIVE_MISSES = 2              # 仮: これだけ続けて届かなければ知らせる
ALIVE_SLACK = 300.0           # 仮: 遅れの余り（秒）
ALIVE_STALE = 12 * 3600.0     # これより古い「生きている」は見張らない（時計のアプリが古い・止めた）
ALIVE_GETS = ("/watch-alive",)
# 33-14
WAKE_IDLE_MIN = 45            # 仮: iPhone から何も来ない分
WAKE_PER_DAY = 20             # 仮: 1 日に起こす回数の上限（apns の wake の上限も 1 日 20 回にそろえた）
WAKE_HOURS = (7, 23)          # 仮: 昼とみなす時間（この PC の時計で 7:00〜22:59）
# 33-19
LIGHT_OVER = 100              # 仮: 待ちがこの数を超えたら軽い道
# 33-20
RETRY_CAP = 600               # 仮: 「何秒後に来て」の上限（10 分）
RETRY_MIN = 60
RETRY_SLOTS = 20              # 仮: 待ちがこれだけ空く見込みの秒を返す
# 33-21
HAVE_MAX = 50
WATCH_BATCH = 30       # 仮: 時計が一度に受け渡しの列へ入れておく数（"watch_batch"。0 で小分けにしない）
HAVE_GETS = ("/jobs-have",)
# 33-26
PRIORITY_OVER = 30            # 仮: 待ちがこの数を超えたら優先度を上げる
ABOVE_NORMAL = 0x00008000
NORMAL = 0x00000020
# 33-27
RATE_WINDOW = 3600.0
RATE_MIN_SPAN = 600.0
# 33-32
ROOM_PER_HOUR = 5             # 仮: 1 時間に新しく出てよい人物N の種類
PERSON = re.compile(r"人物(\d+)")
# 33-37
NIGHT_HOURS = (0, 6)

DAILY_KEYS = ("light_jobs", "watch_charging_jobs", "night_whisper_votes", "whisper_small_seconds", "retry_after_sent",
              "have_asked", "have_hit", "wake_idle_sent", "watch_alive_seen", "watch_alive_missed")


class S:
    home: Path | None = None
    main = None
    lock = threading.Lock()
    done: collections.deque = collections.deque(maxlen=2000)   # 仕事が終わった時刻（33-20・33-27）
    started = 0.0
    priority = NORMAL
    wake_at: dict = {}            # 端末 → 最後に起こした時刻（33-14）
    log = staticmethod(lambda text: None)


def start(main, home: Path | None = None) -> None:
    """受け付けを始めるときに 1 回（lifelog_pc.serve）。口をつなぐだけで、裏の仕事は増やさない（ops の見回りから呼ばれる）"""
    S.main = main
    S.home = Path(home or main.HOME)
    S.started = time.time()
    S.log = main.log
    S.done.clear()
    try:
        import jobqueue

        jobqueue.RETRY_AFTER = retry_after_for
    except Exception:  # noqa: BLE001
        pass


def _config() -> dict:
    try:
        return S.main.load_config() if S.main is not None else {}
    except Exception:  # noqa: BLE001
        return {}


def _number(config: dict | None, key: str, default: float, low: float, high: float) -> float:
    value = (config or {}).get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(min(high, max(low, value)))


def _on(config: dict | None, key: str) -> bool:
    value = (config or {}).get(key, True)
    return not (value is False or (isinstance(value, str) and value.strip().lower() in ("false", "off", "no")))


def _folder(home: Path | None = None) -> Path:
    return Path(home or S.home) / FOLDER


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, body: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        os.replace(part, path)
    except OSError:
        pass


def add_today(values: dict, now: float | None = None) -> None:
    """日ごとの数に足す（足せなくても、受け付けは続ける）"""
    if S.home is None:
        return
    try:
        import quality

        quality.add_today(values, S.home, datetime.datetime.fromtimestamp(time.time() if now is None else now))
    except Exception:  # noqa: BLE001
        pass


# MARK: - 33-27・33-20: 列の進み方（1 時間に何個終わったか）


def note_done(now: float | None = None) -> None:
    """後で受け取る文字起こしが 1 つ終わった（ops.job_done から）"""
    with S.lock:
        S.done.append(time.time() if now is None else now)


def per_hour(now: float | None = None, done: list[float] | None = None, started: float | None = None) -> float | None:
    """直近 1 時間に終わった数から、1 時間に進む数。起動して間もない（10 分未満）・1 つも終わっていないときは None"""
    now = time.time() if now is None else now
    with S.lock:
        times = list(S.done) if done is None else list(done)
    began = S.started if started is None else started
    span = min(RATE_WINDOW, now - began) if began else RATE_WINDOW
    recent = [t for t in times if 0 <= now - t <= RATE_WINDOW]
    if span < RATE_MIN_SPAN or not recent:
        return None
    return round(len(recent) * 3600.0 / span, 1)


def queue_info(queued: int, rate: float | None) -> dict:
    """GET /hello の "queue": 待ちの数・1 時間に進む数・終わる見込みの分（どれも「約」。進み方が分からなければ見込みは付けない）"""
    info: dict = {"queued": int(max(0, queued))}
    if rate and rate > 0:
        info["per_hour"] = int(round(rate))
        info["eta_minutes"] = int(round(info["queued"] * 60.0 / rate)) if info["queued"] else 0
    return info


def hello_extra(now: float | None = None) -> dict:
    """GET /hello に足すもの（待ちが無くても "queue" は返す。アプリは無ければ何も出さない）"""
    try:
        queued = int(S.main.queued_jobs())
    except Exception:  # noqa: BLE001
        return {}
    return {"queue": queue_info(queued, per_hour(now))}


def retry_after(rate: float | None, cap: int = RETRY_CAP, slots: int = RETRY_SLOTS) -> int:
    """満杯で断るときの「何秒後に来て」。待ちが slots 個空く見込みの秒（進み方が分からなければ上限）。RETRY_MIN〜cap"""
    cap = int(max(RETRY_MIN, cap))
    if not rate or rate <= 0:
        return cap
    return int(min(cap, max(RETRY_MIN, round(slots * 3600.0 / rate))))


def retry_after_for(queue=None) -> int | None:
    """jobqueue.http_post が満杯のときに呼ぶ。止めてあれば None（前と同じ答え）"""
    config = _config()
    if not _on(config, "queue_retry_after"):
        return None
    seconds = retry_after(per_hour(), int(_number(config, "queue_retry_cap", RETRY_CAP, RETRY_MIN, 3600)))
    add_today({"retry_after_sent": 1})
    return seconds


# MARK: - 33-19: 軽い道 / 33-36: 昼は軽いモデルだけ


def light_now(config: dict | None, queued: int) -> bool:
    """待ちが "queue_light_over"（既定 100・仮）を超えているか（0 で止める）"""
    over = int(_number(config, "queue_light_over", LIGHT_OVER, 0, 100000))
    return over > 0 and queued > over


def day_light_only(config: dict | None, now: float | None = None) -> bool:
    """33-36: 昼（夜の聞き直しの時間 0〜6 時の外）は Whisper を使わず、軽いモデルだけで書くか。
    既定はオフ（"whisper_daytime": false のときだけ）。効き目を測ってから本人が決める"""
    if (config or {}).get("whisper_daytime", True) is not False:
        return False
    hour = time.localtime(time.time() if now is None else now).tm_hour
    return not NIGHT_HOURS[0] <= hour < NIGHT_HOURS[1]


def note_light() -> None:
    add_today({"light_jobs": 1})


def note_reply(kind: str, used: list[str], pending: bool, now: float | None = None) -> None:
    """33-37: 夜（0〜6 時）のその場の文字起こし（iPhone の夜の聞き直しがほとんど）で、Whisper の票が入った答えを数える"""
    hour = time.localtime(time.time() if now is None else now).tm_hour
    if kind == "transcribe" and not pending and "whisper" in used and NIGHT_HOURS[0] <= hour < NIGHT_HOURS[1]:
        add_today({"night_whisper_votes": 1}, now)


# MARK: - 33-21: もう持っている名前


def parse_names(text: str | None, pattern: re.Pattern | None = None, limit: int = HAVE_MAX) -> list[str]:
    """names=a,b,c → 名前の並び（形の違うもの・重なりは捨てる。limit 個まで）"""
    out: list[str] = []
    for raw in str(text or "").split(","):
        name = raw.strip()
        if not name or name in out or len(name) > 80:
            continue
        if pattern is not None and pattern.fullmatch(name) is None:
            continue
        out.append(name)
        if len(out) >= limit:
            break
    return out


def have_names(queue, names: list[str]) -> list[str]:
    """預かっている（失敗していない）名前だけ。受け取っている途中の名前は「無い」と答える（2026-12-14 のレビュー:
    途中で切れると、時計は届いたと覚えたままになるため。重なって送られても、PC は同じ名前を 2 回文字にしない）"""
    if queue is None:
        return []
    out = []
    with queue.lock:
        for name in names:
            meta = queue.jobs.get(name)
            if meta is not None and meta.get("status") != "failed":
                out.append(name)
    return out


def http_have(handler, queue, query_text: str, pattern: re.Pattern | None = None) -> None:
    from urllib.parse import parse_qs

    names = parse_names((parse_qs(query_text).get("names") or [""])[0], pattern)
    if not _on(_config(), "jobs_have"):   # 止めてあれば「何も持っていない」と答える（時計は今までどおり全部送る）
        handler.send_json(200, {"have": [], "asked": len(names), "off": True})
        return
    found = have_names(queue, names)
    add_today({"have_asked": len(names), "have_hit": len(found)})
    handler.send_json(200, {"have": found, "asked": len(names)})


# MARK: - 33-24: 時計が充電中に録った区切り


def note_params(params: dict) -> None:
    if params.get("watch_charging"):
        add_today({"watch_charging_jobs": 1})


# MARK: - 33-13: 時計の「生きている」


def parse_alive(query_text: str, now: float) -> dict:
    """rec=0|1（録音中か）・hold=0|1（わざと溜めているか）・unsent（まだ送っていない数）・bat（電池 0〜100）・every（次までの秒）"""
    from urllib.parse import parse_qs

    query = parse_qs(query_text)

    def number(name: str, low: float, high: float) -> float | None:
        try:
            value = float((query.get(name) or [""])[0])
        except ValueError:
            return None
        return value if low <= value <= high else None

    def flag(name: str) -> bool:
        return (query.get(name) or [""])[0] in ("1", "true", "yes")

    body = {"at": round(now, 1), "rec": flag("rec"), "hold": flag("hold"), "notified": False}
    for name, low, high in (("unsent", 0, 100000), ("bat", 0, 100), ("every", 300, 4 * 3600)):
        value = number(name, low, high)
        if value is not None:
            body[name] = int(value)
    return body


def note_alive(query_text: str, now: float | None = None, home: Path | None = None) -> dict:
    now = time.time() if now is None else now
    body = parse_alive(query_text, now)
    with S.lock:
        _write(_folder(home) / "watch-alive.json", body)
    add_today({"watch_alive_seen": 1}, now)
    return body


def http_alive(handler, query_text: str) -> None:
    # 時計に設定の画面は無いので、小分けの数（"watch_batch"。0 で小分けにしない）と「持っている？」を聞くか（"jobs_have"）を
    # この答えで時計に伝える（時計は次の送りから従う）
    config = _config()
    extra = {"batch": int(_number(config, "watch_batch", WATCH_BATCH, 0, 1000)), "have": _on(config, "jobs_have")}
    if not _on(config, "watch_alive"):
        handler.send_json(200, {"ok": True, "watching": False, **extra})
        return
    body = note_alive(query_text)
    handler.send_json(200, {"ok": True, "watching": True, "every": int(body.get("every") or ALIVE_EVERY), **extra})


def alive_missing(last: dict, now: float, misses: int = ALIVE_MISSES) -> bool:
    """録音中と言っていた時計から、misses 回続けて「生きている」が届いていないか（純粋な関数）"""
    at = last.get("at")
    if not isinstance(at, (int, float)) or last.get("rec") is not True or last.get("notified") is True:
        return False
    every = last.get("every") if isinstance(last.get("every"), (int, float)) else ALIVE_EVERY
    gap = now - float(at)
    return every * misses + ALIVE_SLACK <= gap <= ALIVE_STALE


def alive_patrol(now: float, config: dict | None, send, home: Path | None = None) -> dict | None:
    """10 分ごとの見回りから。途切れていれば send({"key","title","body"}) で 1 回だけ知らせる（同じ途切れには 2 度送らない）。
    send の答え（s24pc.send_urgent と同じ形）を返す。何もしなければ None"""
    if not _on(config, "watch_alive"):
        return None
    path = _folder(home) / "watch-alive.json"
    with S.lock:
        last = _read(path)
    if not alive_missing(last, now, int(_number(config, "watch_alive_misses", ALIVE_MISSES, 1, 10))):
        return None
    minutes = int((now - float(last["at"])) // 60)
    stamp = time.strftime("%Y-%m-%d-%H", time.localtime(float(last["at"])))
    request = {"key": f"watch-alive-{stamp}", "title": "時計の録音が届いていません（家の PC）",
               "body": f"録音中の時計から {minutes} 分、家の PC に何も届いていません。時計で LifeLog が録音中かを見てください。"}
    try:
        result = send(request)
    except Exception as error:  # noqa: BLE001 — 知らせられなくても見回りは続ける
        result = {"ok": False, "reason": type(error).__name__}
    with S.lock:
        again = _read(path)
        if again.get("at") == last.get("at"):
            again["notified"] = True
            _write(path, again)
    add_today({"watch_alive_missed": 1}, now)
    S.log(f"時計の「生きている」が {minutes} 分届いていないので、急ぎの口で知らせました"
          f"（{'送れた' if result.get('ok') else '送れなかった: ' + str(result.get('reason') or '')}）")
    return result


# MARK: - 33-14: 昼に iPhone から 45 分なにも来なければ起こす


def wake_due(now: float, last_contact: float, last_wake: float | None, sent_today: int, config: dict | None) -> bool:
    """純粋な関数。昼（WAKE_HOURS）で、最後に何か来てから "wake_idle_minutes" 分たち、前に起こしてからも同じだけたち、
    今日の回数が "wake_idle_per_day" より少ないとき"""
    minutes = _number(config, "wake_idle_minutes", WAKE_IDLE_MIN, 0, 24 * 60)
    if minutes <= 0:
        return False
    hour = time.localtime(now).tm_hour
    if not WAKE_HOURS[0] <= hour < WAKE_HOURS[1]:
        return False
    if sent_today >= int(_number(config, "wake_idle_per_day", WAKE_PER_DAY, 0, 200)):
        return False
    if now - last_contact < minutes * 60:
        return False
    return last_wake is None or now - last_wake >= minutes * 60


def wake_count(now: float, home: Path | None = None) -> int:
    data = _read(_folder(home) / "wake.json")
    return int(data.get("count") or 0) if data.get("day") == time.strftime("%Y-%m-%d", time.localtime(now)) else 0


def note_wake(device: str, now: float, home: Path | None = None) -> None:
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    with S.lock:
        S.wake_at[device] = now
        _write(_folder(home) / "wake.json", {"day": day, "count": wake_count(now, home) + 1})
    add_today({"wake_idle_sent": 1}, now)


# MARK: - 33-26: 文字起こしに CPU の席を（待ちが多い間だけ、自分の優先度を上げる）


def priority_wanted(config: dict | None, queued: int) -> int:
    """"asr_priority": "auto"（既定。待ちが 30 個を超えている間だけ「通常以上」）・"above_normal"（いつも）・"normal"（上げない）"""
    value = (config or {}).get("asr_priority", "auto")
    mode = value.strip().lower() if isinstance(value, str) else "auto"
    if mode in ("normal", "off", "false") or value is False:
        return NORMAL
    if mode in ("above_normal", "always"):
        return ABOVE_NORMAL
    return ABOVE_NORMAL if queued > PRIORITY_OVER else NORMAL


def set_priority(level: int) -> bool:
    """自分（LifeLog PC）の優先度を変える。Windows だけ（ほかでは何もしない）。ほかの道具の優先度には触らない"""
    if os.name != "nt":
        return False
    try:
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        return bool(kernel.SetPriorityClass(kernel.GetCurrentProcess(), level))
    except Exception:  # noqa: BLE001
        return False


def priority_step(config: dict | None, queued: int, setter=set_priority) -> int | None:
    """見回りから（1 分ごと）。変えたら新しい段、変えなければ None"""
    wanted = priority_wanted(config, queued)
    if wanted == S.priority:
        return None
    if not setter(wanted):
        return None
    S.priority = wanted
    S.log("文字起こしの優先度: 待ちが多いので「通常以上」に上げました（ほかの道具は急がない仕事なので。"
          "止める: config.json の \"asr_priority\": \"normal\"）" if wanted == ABOVE_NORMAL
          else "文字起こしの優先度: 待ちが減ったので「通常」に戻しました")
    return wanted


# MARK: - 33-32: 家での人物N の急増（数えるだけ。記録は変えない）


def room_voices(lines: list[dict], per_hour_cap: int = ROOM_PER_HOUR, known: set[int] | None = None) -> dict:
    """純粋な関数。lines は [{"t": 秒, "speaker": "人物12", "home": bool, "named": bool}]（時刻の順でなくてよい）。
    家（home）で、1 時間（時計の 1 時間ごと）に新しく出た人物N が per_hour_cap を超えたら、超えた分を「部屋の声」に入れる。
    呼びかけの名前があった人（named が 1 行でもある）と、前から知っている番号（known）は外す。
    {"room": [番号…], "kept": 数, "hours": {時間の始まり: 入れた数}}"""
    known = set(known or ())
    first: dict[int, float] = {}
    named: set[int] = set()
    at_home: set[int] = set()
    for line in lines:
        match = PERSON.fullmatch(str(line.get("speaker") or ""))
        t = line.get("t")
        if not match or not isinstance(t, (int, float)):
            continue
        number = int(match[1])
        if number not in first or t < first[number]:
            first[number] = float(t)
            if line.get("home"):
                at_home.add(number)
            else:
                at_home.discard(number)
        if line.get("named"):
            named.add(number)
    room: list[int] = []
    hours: dict[int, int] = {}
    seen: dict[int, int] = {}
    kept = 0
    for number in sorted(first, key=lambda n: (first[n], n)):
        if number in known or number in named or number not in at_home:
            kept += 1
            continue
        hour = int(first[number] // 3600) * 3600
        seen[hour] = seen.get(hour, 0) + 1
        if seen[hour] > per_hour_cap:
            room.append(number)
            hours[hour] = hours.get(hour, 0) + 1
        else:
            kept += 1
    return {"room": room, "kept": kept, "hours": hours}


def _line_seconds(value) -> float | None:
    """記録の行の time を 1970 年からの秒にする。読めなければ None。
    本番の records の time は "2026-12-13T20:00:13.720Z" のような文字（2026-12-14 に確かめた）。
    前は数だけを見ていて、文字の time を全部落とし、部屋の声がいつも 0 だった（33-32 の直し）。
    数なら秒（大きければミリ秒）として読む。時差の無い文字は UTC とみなす（diag.parse_time と同じ）。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if number != number or number <= 0 or number == float("inf"):
            return None
        return number / 1000.0 if number > 1e11 else number   # ミリ秒なら秒に
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text[-1] in "Zz":
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.timestamp()


def room_voice_day(home: Path, day: str, charging_names: set[str] | None = None, config: dict | None = None) -> dict | None:
    """その日の記録で、room_voices の決まりだと「部屋の声」に入る人物N の数（数えるだけ）。
    家かどうかは、時計が充電中に録った区切り（33-24 の印）で見る（印が無い日は 0 になる）。止める: "room_voice_per_hour": 0"""
    cap = int(_number(config, "room_voice_per_hour", ROOM_PER_HOUR, 0, 1000))
    if cap <= 0:
        return None
    try:
        data = json.loads((Path(home) / "records" / f"{day}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    charging = charging_names or set()
    lines = []
    for conv in (data.get("conversations") or []) if isinstance(data, dict) else []:
        for line in (conv.get("lines") or []) if isinstance(conv, dict) else []:
            if not isinstance(line, dict):
                continue
            t = _line_seconds(line.get("time"))
            # 呼びかけの名前があったかは、PC の記録からは分からない（named は付けない。アプリが決めるときに使う）
            lines.append({"t": t, "speaker": line.get("speaker"), "home": str(line.get("audio") or "") in charging})
    got = room_voices(lines, cap)
    return {"room": len(got["room"]), "kept": got["kept"], "cap": cap}


def charging_names(queue, day: str) -> set[str]:
    """その日の、時計が充電中に録った区切りの名前（仕事の覚えから）"""
    if queue is None:
        return set()
    prefix = day.replace("-", "")
    with queue.lock:
        return {name for name, meta in queue.jobs.items()
                if name.startswith(prefix) and ((meta.get("params") or {}).get("watch_charging") is True)}


# MARK: - summary.md の行


def summary_lines(now: float | None = None, home: Path | None = None) -> tuple[list[str], list[str]]:
    """（気になる所, s79 の数）。数は quality-daily.json の今日と昨日"""
    now = time.time() if now is None else now
    home = Path(home or S.home) if (home or S.home) else None
    if home is None:
        return [], []
    try:
        import quality

        days = quality.read_daily(home).get("days") or {}
    except Exception:  # noqa: BLE001
        days = {}
    today = datetime.datetime.fromtimestamp(now).date()

    def entry(back: int) -> dict:
        got = days.get((today - datetime.timedelta(days=back)).isoformat())
        return got if isinstance(got, dict) else {}

    def n(body: dict, key: str) -> int:
        value = body.get(key)
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0

    t, y = entry(0), entry(1)
    lines = []
    owed_y = n(y, "whisper_pending_jobs") + n(y, "whisper_pending_direct")
    owed_t = n(t, "whisper_pending_jobs") + n(t, "whisper_pending_direct")
    # 33-37
    lines.append(f"- Whisper 抜きで書いた答え: きのう {owed_y} 個・今日 {owed_t} 個／夜（0〜6 時）の聞き直しで Whisper の票が入った答え: "
                 f"けさ {n(t, 'night_whisper_votes')} 個・きのうの朝 {n(y, 'night_whisper_votes')} 個"
                 "（同じ区切りかは PC からは分からないので、数どうしを比べるだけ）")
    lines.append(f"- 軽い道（待ちが多いので雑音を除いた票を後回し）: 今日 {n(t, 'light_jobs')} 個・きのう {n(y, 'light_jobs')} 個／"
                 f"小さい Whisper で受けた時間: 今日 {n(t, 'whisper_small_seconds') // 60} 分・きのう {n(y, 'whisper_small_seconds') // 60} 分")
    lines.append(f"- 満杯で「あとで来て」と答えた数: 今日 {n(t, 'retry_after_sent')}・きのう {n(y, 'retry_after_sent')}／"
                 f"「もう持っている？」: 聞かれた {n(t, 'have_asked')} 個のうち持っていた {n(t, 'have_hit')} 個（今日）")
    lines.append(f"- 時計の「生きている」: 今日 {n(t, 'watch_alive_seen')} 回・途切れて知らせた {n(t, 'watch_alive_missed')} 回／"
                 f"昼に iPhone を起こした: 今日 {n(t, 'wake_idle_sent')} 回・きのう {n(y, 'wake_idle_sent')} 回／"
                 f"時計が充電中に録った区切り: 今日 {n(t, 'watch_charging_jobs')} 個・きのう {n(y, 'watch_charging_jobs')} 個")
    room = y.get("room_voice") if isinstance(y.get("room_voice"), dict) else None
    if room:
        lines.append(f"- 家での人物N の急増（1 時間に {room.get('cap')} 種類まで・仮）: きのうは {room.get('room')} 種類が「部屋の声」に入る見立て"
                     "（数えるだけ。記録は変えていない）")
    worries = []
    if owed_y >= 50 and n(t, "night_whisper_votes") < owed_y // 2 and datetime.datetime.fromtimestamp(now).hour >= 7:
        worries.append(f"きのう Whisper 抜きで書いた答えが {owed_y} 個あり、けさの聞き直しで Whisper の票が入ったのは "
                       f"{n(t, 'night_whisper_votes')} 個です（取り戻せていないかもしれません。しきい値は仮）")
    return worries, lines


def nightly(now: float | None = None) -> dict | None:
    """1 日 1 回（ops の見回りから。3 時台）: きのうの「部屋の声」の見立てを日ごとの数に置く（記録を読むだけ・軽い）"""
    now = time.time() if now is None else now
    if S.home is None or S.main is None:
        return None
    day = (datetime.datetime.fromtimestamp(now).date() - datetime.timedelta(days=1)).isoformat()
    queue = getattr(getattr(S.main, "App", None), "jobs", None)
    got = room_voice_day(S.home, day, charging_names(queue, day), _config())
    if got is None:
        return None
    try:
        import quality

        quality.update_day(S.home, day, {"room_voice": got})
    except Exception:  # noqa: BLE001
        pass
    return got


# MARK: - 続きC（2026-12-17）: 夜の整理の影の試しの合図


TIDY_SHADOW_FEATURE = "tidyshadow"


def tidy_shadow_features(config: dict | None = None) -> list[str]:
    """アプリの夜の整理の「影の試し」（R1217TShadow.swift・数えるだけ）を動かす合図。
    config.json の "tidy_shadow": true のときだけ "tidyshadow" を出す。既定は出さない（＝アプリの影の試しは動かない）"""
    return [TIDY_SHADOW_FEATURE] if isinstance(config, dict) and config.get("tidy_shadow") is True else []
