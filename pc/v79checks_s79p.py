"""s79（2026-12-13。中身は s79pc.py・gpu.py・updater.py・jobqueue.py・goldset.py・s23gaps.py。docs/s79-pc.md）: 追記 33 の PC の分。

    python pc/v79checks_s79p.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・GPU・モデル・通知は使わない（一時のフォルダ・作り物のモデル・作り物の GPU の空き）。確かめること:
- 33-16: 入れ替え・起動し直しの印があれば「GPU で落ちた」に数えない（古い印・別の番号・設定オフなら数える）。
         GPU を使わない起動は 6 時間で終わる（0 なら起動し直すまで）。その間は GPU の文字起こしのモデルを下ろし、終わったら戻す。
         入れ替えの .cmd は、止める前に印を置く。
- 33-17: 大きい whisper が載らない間は小さい型を載せる・空いたら載せ替える・載せ替えられなければ小さい型に戻す・設定で止まる。
- 33-18: whisper が GPU の空きを待っている間は、この PC の Ollama を CPU だけにする（設定で止まる）。
- 33-23: 自動の入れ替えの「遅れている時の形」は既定オフ（本人の決定待ち）。書けば 300 個で動く。
- 33-13・14・19・20・21・24・26・27・32・37: s79pc.py の決まり（純粋な関数）と、受け口の形。
- 33-34・33-36: 機械の正解の点数（場面ごと・固有名詞・途中から続ける・Whisper の票の効き目）。
- 33-7: 1 日を超える数の日は比べない・新しい版が 2 日そろうまで言わない。
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gpu  # noqa: E402
import s79pc  # noqa: E402


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


class Clock:
    def __init__(self, at: float) -> None:
        self.at = at

    def __call__(self) -> float:
        return self.at


class Fake:
    """作り物のモデル（gpu.free_engine が下ろせる形）"""

    def __init__(self, name: str, provider: str = "cuda", label: str | None = None) -> None:
        self.name, self.provider, self.label = name, provider, label or name
        self.model = object()
        self.lock = threading.Lock()
        self.gpu_lock = None


class Box:
    def __init__(self, engines: list) -> None:
        self.engines = engines
        self.label = ""
        self.provider = "cpu"


# MARK: - 33-16


def check_planned_exit() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        logs: list[str] = []

        def busy(pid: int = 4321) -> None:
            (home / "gpu-busy.json").write_text(json.dumps({"pid": pid, "at": time.time()}), encoding="utf-8")

        # 印なし → 数える
        busy()
        guard = gpu.CrashGuard(home, logs.append)
        guard.startup()
        failed += say(len(guard.crashes) == 1 and any("落ちた疑い" in line for line in logs),
                      "33-16: 印が無ければ、今までどおり「落ちた疑い」に数える")
        (home / "gpu-crashes.json").unlink()
        # .cmd の印（"<番号> cmd"）→ 数えない・印は消える
        busy()
        (home / gpu.PLANNED_FILE).write_text("4321 cmd \r\n", encoding="utf-8")
        logs.clear()
        guard = gpu.CrashGuard(home, logs.append)
        guard.startup()
        ok = guard.crashes == [] and guard.planned == 1 and not (home / gpu.PLANNED_FILE).exists() \
            and not (home / "gpu-busy.json").exists() and any("数には入れません" in line for line in logs)
        failed += say(ok, "33-16: 入れ替えの手順の印があれば数えない（印と gpu-busy.json は消す）")
        # 番号が違う印 → 数える
        busy(4321)
        (home / gpu.PLANNED_FILE).write_text("999 update\n", encoding="utf-8")
        guard = gpu.CrashGuard(home, logs.append)
        guard.startup()
        failed += say(len(guard.crashes) == 1, "33-16: 印の番号が止まった LifeLog PC と違えば数える")
        (home / "gpu-crashes.json").unlink()
        # 古い印: 番号が合えば使う（次の起動が遅れても印は本物。2026-12-14 のレビュー）・番号の無い古い印は使わない
        busy()
        mark = home / gpu.PLANNED_FILE
        mark.write_text("4321 cmd\n", encoding="utf-8")
        old = time.time() - gpu.PLANNED_KEEP - 120
        os.utime(mark, (old, old))
        guard = gpu.CrashGuard(home, logs.append)
        guard.startup()
        failed += say(guard.crashes == [] and guard.planned == 1 and not mark.exists(),
                      "33-16: 古い印（30 分より前・仮）でも、番号が止まった LifeLog PC と合えば数えない")
        busy()
        mark.write_text("cmd\n", encoding="utf-8")
        os.utime(mark, (old, old))
        guard = gpu.CrashGuard(home, logs.append)
        guard.startup()
        failed += say(len(guard.crashes) == 1 and not mark.exists(), "33-16: 番号の無い古い印は使わない（数える）")
        (home / "gpu-crashes.json").unlink()
        # 設定で止める
        busy()
        mark.write_text("4321 cmd\n", encoding="utf-8")
        guard = gpu.CrashGuard(home, logs.append, config={"gpu_planned_exit": False})
        guard.startup()
        failed += say(len(guard.crashes) == 1, "33-16: \"gpu_planned_exit\": false なら前と同じ（印を見ない）")
        mark.unlink(missing_ok=True)
        # 自分で置く印（updater.mark_planned）も同じ形
        import updater

        updater.mark_planned(home, "update")
        got = gpu.take_planned(home, time.time())
        failed += say(updater.PLANNED_FILE == gpu.PLANNED_FILE and got == {"pid": os.getpid(), "fresh": True},
                      f"33-16: 入れ替え・起動し直しの前に置く印を、次の起動が読める（{got}）")
        lines = updater._wait_lines(4321, home / "log.txt")
        kill = next(i for i, line in enumerate(lines) if "taskkill" in line)
        marks = [i for i, line in enumerate(lines) if gpu.PLANNED_FILE in line and "echo 4321 cmd" in line]
        asks = [i for i, line in enumerate(lines) if updater.EXIT_REQUEST in line and "echo 4321 cmd" in line]
        failed += say(bool(marks) and marks[0] < kill and str(home) in lines[marks[0]],
                      "33-16: 入れ替えの .cmd は、止める（taskkill）前に HOME に印を置く")
        ok = bool(asks) and asks[0] < marks[0] and f"EQU {updater.EXIT_ASK_AFTER} " in lines[asks[0]] \
            and f"GEQ {updater.EXIT_FORCE_AFTER} taskkill" in lines[kill] and updater.EXIT_FORCE_AFTER >= 900 \
            and "GEQ 120" not in "\n".join(lines) and lines[-1].startswith("if exist") and updater.EXIT_REQUEST in lines[-1]
        failed += say(ok, f"33-16: .cmd は、まず「区切りで終わって」と頼み（約 {updater.EXIT_ASK_AFTER} 秒後）、"
                          f"約 {updater.EXIT_FORCE_AFTER} 秒待っても終わらないときだけ止める（2 分で止めない）")
        health = "\n".join(updater._health_lines({"port": 1, "build": 2, "seconds": 900, "state": home / "update",
                                                  "failed": home / "x", "image": "LifeLogPC.exe"},
                                                 home / "in", home / "bk", None, ["a"], home, home / "log.txt"))
        failed += say(health.find("echo any cmd") < health.find("taskkill /IM") and "echo any cmd" in health,
                      "33-16: 答えない新しい版を止めるときも、先に印を置く")
        # 頼みを読む（自分あて・新しいものだけ）と、アプリが区切りを終えて自分で終わる
        req = home / updater.EXIT_REQUEST
        req.write_text("4321 cmd \r\n", encoding="utf-8")
        other = updater.take_exit_request(home, pid=999)
        req.write_text("4321 cmd \r\n", encoding="utf-8")
        mine = updater.take_exit_request(home, pid=4321)
        req.write_text("4321 cmd\n", encoding="utf-8")
        stale = updater.take_exit_request(home, now=time.time() + updater.EXIT_KEEP + 120, pid=4321)
        failed += say(not other and mine and not stale and not req.exists() and not updater.take_exit_request(home),
                      "33-16: 「区切りで終わって」の頼みは、自分あての新しいものだけ受ける（読んだら消す）")
        events: list[str] = []
        clock = Clock(1000.0)
        work = [3]

        def busy() -> bool:
            return work[0] > 0

        def sleep(seconds: float) -> None:
            clock.at += seconds
            work[0] -= 1

        up = updater.Updater(home, 400, False, home / "in", lambda: False, busy, lambda: events.append("pause"),
                             lambda: events.append("resume"), logs.append, exit=lambda: events.append("exit"),
                             config=lambda: {}, now=clock, sleep=sleep)
        nothing = up.leave_if_asked()
        req.write_text(f"{os.getpid()} cmd\n", encoding="utf-8")
        asked = up.leave_if_asked()
        deadline = time.time() + 10
        while time.time() < deadline and "exit" not in events:
            time.sleep(0.05)
        mark = gpu.take_planned(home, time.time())
        ok = not nothing and asked and events == ["pause", "exit"] and work[0] <= 0 and mark == {"pid": os.getpid(), "fresh": True} \
            and any("手順から頼まれたので、いったん終わります" in line for line in logs) and up.leave_if_asked()
        failed += say(ok, f"33-16: 頼まれたアプリは、列を止めて今の区切りを終え、印を置いて自分で終わる（{events}）")
        up2 = updater.Updater(home, 400, False, home / "in", lambda: False, busy, lambda: events.append("pause"),
                              lambda: events.append("resume"), logs.append, exit=lambda: events.append("exit"),
                              config=lambda: {"exit_on_request": False}, now=clock, sleep=sleep)
        req.write_text(f"{os.getpid()} cmd\n", encoding="utf-8")
        failed += say(up2.leave_if_asked() is False and req.exists(), "33-16: \"exit_on_request\": false なら頼みを受けない（前と同じ）")
        req.unlink()
    return failed


def check_safe_hours() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        now = time.mktime((2026, 12, 13, 9, 0, 0, 0, 0, -1))   # 朝 9 時（夜の割り当ての時間帯と重ならないように）
        clock = Clock(now)
        logs: list[str] = []
        (home / "gpu-crashes.json").write_text(json.dumps([now - 600, now - 60]), encoding="utf-8")
        guard = gpu.CrashGuard(home, logs.append, clock=clock)
        safe = guard.startup()
        clock.at = now - 60 + 6 * 3600 - 10
        still = guard.is_safe()
        clock.at = now - 60 + 6 * 3600 + 10
        after = guard.is_safe()
        failed += say(safe and still and not after and any("GPU のモデルに戻します" in line for line in logs),
                      "33-16: GPU を使わない起動は、最後に止まってから 6 時間（仮）で終わる")
        clock.at = now
        forever = gpu.CrashGuard(home, logs.append, clock=clock, config={"gpu_safe_hours": 0})
        forever.startup()
        clock.at = now + 30 * 3600
        failed += say(forever.is_safe() and forever.safe_until is None, "33-16: \"gpu_safe_hours\": 0 なら前と同じ（起動し直すまで）")
        # その間は GPU の文字起こしのモデルを下ろし、終わったら戻す
        clock.at = now
        guard = gpu.CrashGuard(home, logs.append, clock=clock)
        guard.startup()
        saved = gpu.GUARD
        gpu.GUARD = guard
        try:
            box = Box([Fake("haas", "cpu"), Fake("whisper")])
            plan = gpu.GpuPlan(lambda: box, lambda name: Fake(name), logs.append, clock, free_mb=lambda: 8000,
                               need_mb=lambda name: 3900)
            plan.night = None
            plan.tick(False, {})
            held = "safe" in plan.holds and [e.name for e in box.engines] == ["haas"] and plan.whisper_down()
            clock.at = now + 7 * 3600
            plan.tick(False, {})
            deadline = time.time() + 10
            while time.time() < deadline and len(box.engines) < 2:
                time.sleep(0.05)
            back = "safe" not in plan.holds and sorted(e.name for e in box.engines) == ["haas", "whisper"]
            failed += say(held and back, f"33-16: GPU を使わない間は whisper を下ろし（「まだ」の印が付く）、終わったら戻す（{held}・{back}）")
            clock.at = now
            guard2 = gpu.CrashGuard(home, logs.append, clock=clock)
            guard2.startup()
            gpu.GUARD = guard2
            box2 = Box([Fake("haas", "cpu"), Fake("whisper")])
            plan2 = gpu.GpuPlan(lambda: box2, lambda name: Fake(name), logs.append, clock, free_mb=lambda: 8000,
                                need_mb=lambda name: 3900)
            plan2.night = None
            plan2.tick(False, {"gpu_safe_unload": False})
            failed += say(len(box2.engines) == 2 and not plan2.holds, "33-16: \"gpu_safe_unload\": false なら載せたまま（前と同じ）")
        finally:
            gpu.GUARD = saved
    return failed


# MARK: - 33-17・33-18


def check_small_whisper() -> int:
    failed = 0
    logs: list[str] = []
    clock = Clock(1_000_000.0)
    free = [3300]
    built: list[str] = []

    def build(name: str):
        built.append(name)
        free[0] -= 2900
        return Fake(name, label="Whisper large-v3")

    def build_small():
        built.append("small")
        free[0] -= 1500
        return Fake("whisper", label="Whisper large-v3-turbo")

    box = Box([Fake("haas", "cpu")])
    plan = gpu.GpuPlan(lambda: box, build, logs.append, clock, free_mb=lambda: free[0], need_mb=lambda name: 3924,
                       build_small=build_small)
    plan.night = None
    plan.settings = {}
    plan.want("whisper")
    plan.restore()
    small_on = plan.small_engine is not None and [e.label for e in box.engines if e.name == "whisper"] == ["Whisper large-v3-turbo"]
    ok = small_on and built == ["small"] and "whisper" in plan.down and not plan.whisper_down() \
        and plan.small_mb == 1500 and plan.status()["whisper_small"] is True
    failed += say(ok, f"33-17: 空きが 3,300 MB（大きい型は 3,924 MB 要る）なら、小さい型を GPU に載せる（「まだ」の印は付けない・{built}）")
    # まだ空かない → 小さい型のまま
    clock.at += gpu.RETRY + 1
    plan.restore()
    failed += say(built == ["small"] and plan.small_engine is not None, "33-17: 空きが増えなければ、小さい型のまま")
    # 空いた（1,800 + 小さい型の 1,500 = 3,300 → まだ足りない）→ そのまま。2,500 + 1,500 = 4,000 → 載せ替える
    free[0] = 2500
    plan.restore()
    labels = [e.label for e in box.engines if e.name == "whisper"]
    ok = built == ["small", "whisper"] and labels == ["Whisper large-v3"] and plan.small_engine is None and plan.down == []
    failed += say(ok, f"33-17: 小さい型を下ろせば載る空きになったら、大きい型に載せ替える（{built}・{labels}）")
    # 載せ替えに失敗 → 小さい型に戻して、しばらく試さない
    built.clear()
    free[0] = 3300
    box = Box([Fake("haas", "cpu")])

    def broken(name: str):
        built.append("boom")
        raise RuntimeError("載りません")

    plan = gpu.GpuPlan(lambda: box, broken, logs.append, clock, free_mb=lambda: free[0], need_mb=lambda name: 3924,
                       build_small=build_small)
    plan.night = None
    plan.want("whisper")
    plan.restore()
    free[0] = 2500
    plan.restore()
    again = len(built)
    plan.restore()
    ok = built[:3] == ["small", "boom", "small"] and plan.small_engine is not None and len(built) == again \
        and plan.small_retry_at > clock()
    failed += say(ok, f"33-17: 載せ替えられなければ小さい型に戻し、30 分（仮）は載せ替えを試さない（{built}）")
    # 設定で止める・小さい型を作れない
    box = Box([Fake("haas", "cpu")])
    built.clear()
    free[0] = 3300
    plan = gpu.GpuPlan(lambda: box, build, logs.append, clock, free_mb=lambda: free[0], need_mb=lambda name: 3924,
                       build_small=build_small)
    plan.night = None
    plan.settings = {"whisper_small_gpu": False}
    plan.want("whisper")
    plan.restore()
    off = built == [] and plan.whisper_down()
    plan.settings = {}

    def no_file():
        raise RuntimeError("この PC にファイルがありません")

    plan.build_small = no_file
    plan.restore()
    missing = plan.small_engine is None and plan.whisper_down() and plan.small_retry_at > clock()
    failed += say(off and missing, "33-17: \"whisper_small_gpu\": false なら使わない・小さい型が無ければ今までどおり待つ")
    failed += say(gpu.small_need_mb({}, "int8_float16") == 2000 and gpu.small_need_mb({"whisper_small_need_mb": 1800}) == 1800
                  and gpu.small_enabled({}) and not gpu.small_enabled({"whisper_small_gpu": "off"}),
                  "33-17: 小さい型に要る空きの見込み（2,000 MB・仮。\"whisper_small_need_mb\" で変えられる）")
    return failed


def check_ollama_yield() -> int:
    failed = 0
    logs: list[str] = []
    clock = Clock(1_000_000.0)
    box = Box([Fake("haas", "cpu")])
    plan = gpu.GpuPlan(lambda: box, lambda name: Fake(name), logs.append, clock, free_mb=lambda: 100, need_mb=lambda name: 3924)
    plan.night = None
    plan.want("whisper")
    plan.retry_at = clock() + 9999   # 戻す動きは別に確かめてある。ここでは印だけ
    try:
        before = gpu.asr_on_gpu()
        plan.tick(False, {})
        waiting = gpu.asr_state()
        options = gpu.ollama_options({})
        plan.tick(False, {"ollama_yield_to_whisper": False})
        off = gpu.asr_state()
        ok = not before and waiting["on"] and waiting["wanted"] == ["whisper"] and options == {"num_gpu": 0} \
            and not off["on"] and off["wanted"] == []
        failed += say(ok, f"33-18: whisper が GPU の空きを待っている間は、この PC の Ollama を CPU だけに（設定で止まる）（{waiting}）")
        plan.tick(False, {})
        plan.hold("train")
        plan.tick(False, {})
        failed += say(gpu.asr_state()["wanted"] == [], "33-18: 学び直しでわざと下ろしている間は、待っているとみなさない")
    finally:
        gpu.set_wanted("whisper", False)
    return failed


# MARK: - s79pc の決まり


class Handler:
    def __init__(self, with_extra: bool = True) -> None:
        self.sent: list = []
        if not with_extra:
            self.send_json = lambda status, body: self.sent.append((status, body, None))  # type: ignore[method-assign]

    def send_json(self, status: int, body: dict, extra: dict | None = None) -> None:
        self.sent.append((status, body, extra))

    def discard_body(self) -> None:
        pass


class Queue:
    limit = 500

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.jobs: dict = {}
        self.receiving: set = set()


def check_queue_rules() -> int:
    import jobqueue

    failed = 0
    now = 2_000_000.0
    done = [now - 30 * k for k in range(1, 61)]   # 30 分で 60 個
    rate = s79pc.per_hour(now, done, started=now - 7200)
    info = s79pc.queue_info(427, 120.0)
    ok = rate == 60.0 and s79pc.per_hour(now, done, started=now - 300) is None and s79pc.per_hour(now, [], started=now - 7200) is None \
        and info == {"queued": 427, "per_hour": 120, "eta_minutes": 214} and s79pc.queue_info(5, None) == {"queued": 5}
    failed += say(ok, f"33-27: 列の進み方（直近 1 時間に終わった数）と終わる見込み（427 個・1 時間 120 個 → 約 {info.get('eta_minutes')} 分）")
    ok = s79pc.retry_after(120.0) == 600 and s79pc.retry_after(1200.0) == 60 and s79pc.retry_after(None) == 600 \
        and s79pc.retry_after(240.0) == 300 and s79pc.retry_after(120.0, cap=180) == 180
    failed += say(ok, "33-20: 「何秒後に来て」は待ちが 20 個空く見込み（60〜600 秒・仮。分からなければ上限）")
    # 満杯の答え
    saved = jobqueue.RETRY_AFTER
    try:
        jobqueue.RETRY_AFTER = lambda queue: 240
        new, old = Handler(), Handler(with_extra=False)
        jobqueue._send_full(new, Queue())
        jobqueue._send_full(old, Queue())
        jobqueue.RETRY_AFTER = None
        plain = Handler()
        jobqueue._send_full(plain, Queue())
        ok = new.sent[0][0] == 503 and new.sent[0][1]["retry_after"] == 240 and new.sent[0][2] == {"Retry-After": "240"} \
            and old.sent[0][1]["retry_after"] == 240 and "retry_after" not in plain.sent[0][1] and plain.sent[0][0] == 503
        failed += say(ok, "33-20: 満杯の 503 に retry_after と Retry-After を付ける（口が無ければ前と同じ答え）")
    finally:
        jobqueue.RETRY_AFTER = saved
    ok = s79pc.light_now({}, 101) and not s79pc.light_now({}, 100) and not s79pc.light_now({"queue_light_over": 0}, 9999) \
        and s79pc.light_now({"queue_light_over": 10}, 11)
    failed += say(ok, "33-19: 待ちが 100 個（仮）を超えたら軽い道（\"queue_light_over\": 0 で止まる）")
    noon = time.mktime((2026, 12, 13, 12, 0, 0, 0, 0, -1))
    night = time.mktime((2026, 12, 13, 2, 0, 0, 0, 0, -1))
    ok = not s79pc.day_light_only({}, noon) and s79pc.day_light_only({"whisper_daytime": False}, noon) \
        and not s79pc.day_light_only({"whisper_daytime": False}, night)
    failed += say(ok, "33-36: 昼は軽いモデルだけにする切り替えは既定オフ（\"whisper_daytime\": false の昼だけ）")
    # 33-21
    names = s79pc.parse_names("20261213-101500-w.m4a, bad name ,20261213-101500-w.m4a,../x,20261213-102000-w.m4a",
                              jobqueue.WATCH_NAME)
    queue = Queue()
    queue.jobs = {"20261213-101500-w.m4a": {"status": "done"}, "20261213-102000-w.m4a": {"status": "failed"}}
    queue.receiving = {"20261213-103000-w.m4a"}
    have = s79pc.have_names(queue, names + ["20261213-103000-w.m4a"])
    many = s79pc.parse_names(",".join(f"n{i}" for i in range(200)))
    handler = Handler()
    s79pc.http_have(handler, queue, "names=20261213-101500-w.m4a,20261213-102000-w.m4a", jobqueue.WATCH_NAME)
    ok = names == ["20261213-101500-w.m4a", "20261213-102000-w.m4a"] \
        and have == ["20261213-101500-w.m4a"] and len(many) == s79pc.HAVE_MAX \
        and handler.sent[0][:2] == (200, {"have": ["20261213-101500-w.m4a"], "asked": 2}) and s79pc.have_names(None, names) == []
    failed += say(ok, "33-21: 「もう持っている？」は、預かっている（失敗していない）名前だけ返す（受け取り途中は「無い」）（50 個まで・形の違う名前は捨てる）")
    # 33-24
    params = jobqueue.parse_params({"wcharge": ["1"]})
    ok = params.get("watch_charging") is True and "watch_charging" not in jobqueue.parse_params({}) \
        and "watch_charging" not in jobqueue.parse_params({"wcharge": ["0"]})
    failed += say(ok, "33-24: 時計が充電中に録った区切りの印（wcharge=1）を仕事の覚えに残す")
    return failed


def check_alive_and_wake() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        saved = (s79pc.S.home, s79pc.S.log)
        s79pc.S.home = home
        logs: list[str] = []
        s79pc.S.log = logs.append
        try:
            now = time.mktime((2026, 12, 13, 18, 3, 0, 0, 0, -1))
            body = s79pc.note_alive("rec=1&hold=1&unsent=12&bat=64&every=1800&x=9", now, home)
            ok = body == {"at": round(now, 1), "rec": True, "hold": True, "notified": False, "unsent": 12, "bat": 64, "every": 1800}
            failed += say(ok, f"33-13: 時計の「生きている」を覚える（{body}）")
            sent: list[dict] = []

            def send(request: dict) -> dict:
                sent.append(request)
                return {"ok": True, "sent": 1}

            early = s79pc.alive_patrol(now + 50 * 60, {}, send, home)          # 1 回ぶん遅れただけ
            late = s79pc.alive_patrol(now + 66 * 60, {}, send, home)           # 2 回続けて無い
            again = s79pc.alive_patrol(now + 80 * 60, {}, send, home)          # 同じ途切れには 2 度送らない
            ok = early is None and late == {"ok": True, "sent": 1} and again is None and len(sent) == 1 \
                and sent[0]["key"].startswith("watch-alive-2026-12-13-18") and "66 分" in sent[0]["body"]
            failed += say(ok, f"33-13: 録音中の時計から 2 回続けて届かなければ、急ぎの口で 1 回だけ知らせる（{[s['key'] for s in sent]}）")
            s79pc.note_alive("rec=0", now + 90 * 60, home)
            stopped = s79pc.alive_patrol(now + 300 * 60, {}, send, home)
            s79pc.note_alive("rec=1", now, home)
            off = s79pc.alive_patrol(now + 70 * 60, {"watch_alive": False}, send, home)
            stale = s79pc.alive_patrol(now + 13 * 3600, {}, send, home)
            ok = stopped is None and off is None and stale is None and len(sent) == 1
            failed += say(ok, "33-13: 録音を止めた時計・設定オフ・半日より古い知らせは見張らない")
            handler = Handler()
            s79pc.http_alive(handler, "rec=1&every=900")
            failed += say(handler.sent[0][:2] == (200, {"ok": True, "watching": True, "every": 900, "batch": 30, "have": True}),
                          "33-13: GET /w/alive・/watch-alive の答え（小分けの数と「持っている？」を聞くかも時計に伝える）")
            saved_config = s79pc._config
            try:
                s79pc._config = lambda: {"watch_alive": False, "watch_batch": 0, "jobs_have": False}
                off, have_off = Handler(), Handler()
                s79pc.http_alive(off, "rec=1")
                s79pc.http_have(have_off, None, "names=20261213-101500-w.m4a")
            finally:
                s79pc._config = saved_config
            failed += say(off.sent[0][1] == {"ok": True, "watching": False, "batch": 0, "have": False}
                          and have_off.sent[0][1] == {"have": [], "asked": 1, "off": True},
                          "33-13・33-21: 家の PC の設定で止める（見張らない・小分けにしない・「持っている？」に答えない）")
            # 33-14
            noon = time.mktime((2026, 12, 13, 12, 0, 0, 0, 0, -1))
            night = time.mktime((2026, 12, 13, 3, 0, 0, 0, 0, -1))
            ok = s79pc.wake_due(noon, noon - 46 * 60, None, 0, {}) and not s79pc.wake_due(noon, noon - 44 * 60, None, 0, {}) \
                and not s79pc.wake_due(noon, noon - 3600, noon - 600, 0, {}) and s79pc.wake_due(noon, noon - 7200, noon - 46 * 60, 0, {}) \
                and not s79pc.wake_due(noon, noon - 3600, None, 20, {}) and not s79pc.wake_due(night, night - 7200, None, 0, {}) \
                and not s79pc.wake_due(noon, noon - 7200, None, 0, {"wake_idle_minutes": 0}) \
                and s79pc.wake_due(noon, noon - 3600, None, 20, {"wake_idle_per_day": 30})
            failed += say(ok, "33-14: 昼に 45 分なにも来なければ起こす（45 分に 1 回・1 日 20 回まで・夜は起こさない・0 で止まる。数は仮）")
            s79pc.note_wake("dev", noon, home)
            s79pc.note_wake("dev", noon + 60, home)
            failed += say(s79pc.wake_count(noon + 120, home) == 2 and s79pc.wake_count(noon + 86400, home) == 0,
                          "33-14: 起こした回数は日ごとに数える")
            # summary
            import quality

            day = time.strftime("%Y-%m-%d", time.localtime(noon))
            quality.update_day(home, day, {"whisper_pending_jobs": 3, "light_jobs": 2, "night_whisper_votes": 1})
            worries, lines = s79pc.summary_lines(noon, home)
            text = "\n".join(lines)
            ok = "Whisper 抜きで書いた答え" in text and "今日 3 個" in text and "軽い道" in text and "今日 2 個" in text \
                and "昼に iPhone を起こした: 今日 2 回" in text and worries == []
            failed += say(ok, "33-37: summary.md に、Whisper 抜きの答えと夜の聞き直しの数・軽い道・起こした回数の行")
        finally:
            s79pc.S.home, s79pc.S.log = saved
            s79pc.S.wake_at.clear()
    return failed


def check_priority_and_room() -> int:
    failed = 0
    ok = s79pc.priority_wanted({}, 31) == s79pc.ABOVE_NORMAL and s79pc.priority_wanted({}, 30) == s79pc.NORMAL \
        and s79pc.priority_wanted({"asr_priority": "normal"}, 999) == s79pc.NORMAL \
        and s79pc.priority_wanted({"asr_priority": "above_normal"}, 0) == s79pc.ABOVE_NORMAL
    failed += say(ok, "33-26: 待ちが 30 個（仮）を超えている間だけ優先度を「通常以上」に（\"asr_priority\": \"normal\" で止まる）")
    saved = (s79pc.S.priority, s79pc.S.log)
    calls: list[int] = []
    logs: list[str] = []
    s79pc.S.priority, s79pc.S.log = s79pc.NORMAL, logs.append
    try:
        setter = lambda level: calls.append(level) or True  # noqa: E731
        up = s79pc.priority_step({}, 200, setter)
        same = s79pc.priority_step({}, 150, setter)
        down = s79pc.priority_step({}, 3, setter)
        ok = up == s79pc.ABOVE_NORMAL and same is None and down == s79pc.NORMAL and calls == [s79pc.ABOVE_NORMAL, s79pc.NORMAL] \
            and len(logs) == 2
        failed += say(ok, "33-26: 上げる・戻すは変わったときだけ（自分の優先度だけ。ほかの道具には触らない）")
    finally:
        s79pc.S.priority, s79pc.S.log = saved
    base = 1_800_000_000 - (1_800_000_000 % 3600)
    lines = [{"t": base + 60 * k, "speaker": f"人物{100 + k}", "home": True} for k in range(9)]
    lines.append({"t": base + 600, "speaker": "人物300", "home": False})            # 家の外
    lines.append({"t": base + 30, "speaker": "人物107", "home": True, "named": True})  # 呼びかけの名前あり
    lines.append({"t": base + 3700, "speaker": "人物400", "home": True})            # 次の 1 時間
    lines.append({"t": base + 90, "speaker": "本人", "home": True})
    got = s79pc.room_voices(lines, 5, known={100})
    ok = got["room"] == [106, 108] and got["hours"] == {base: 2} and got["kept"] == 9
    failed += say(ok, f"33-32: 家で 1 時間に 5 種類（仮）を超えた新しい人物N は「部屋の声」へ（知っている番号・名前のある人・外は外す）（{got}）")
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "records").mkdir()
        rows = [{"time": (base + 60 * k) * 1000, "speaker": f"人物{k + 1}", "audio": "20261212-200000-w.m4a"} for k in range(8)]
        rows += [{"time": (base + 500) * 1000, "speaker": "人物50", "audio": "20261212-210000.m4a"}]
        (home / "records" / "2026-12-12.json").write_text(json.dumps({"conversations": [{"lines": rows}]}), encoding="utf-8")
        day = s79pc.room_voice_day(home, "2026-12-12", {"20261212-200000-w.m4a"}, {})
        off = s79pc.room_voice_day(home, "2026-12-12", {"20261212-200000-w.m4a"}, {"room_voice_per_hour": 0})
        none = s79pc.room_voice_day(home, "2026-12-11", set(), {})
        before = sorted(p.name for p in home.rglob("*"))
        failed += say(day == {"room": 3, "kept": 6, "cap": 5} and off is None and none is None
                      and before == sorted(p.name for p in home.rglob("*")),
                      f"33-32: きのうの記録で数えるだけ（記録は変えない・家かは充電中の印で見る）（{day}）")
    # 本番の records の time は ISO の文字（2026-12-14 に確かめた）。前は数だけを見ていて、いつも 0 だった
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "records").mkdir()

        def iso_at(sec: float) -> str:
            moment = datetime.datetime.fromtimestamp(sec, datetime.timezone.utc)
            return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"

        rows = [{"time": iso_at(base + 60 * k + 0.72), "speaker": f"人物{k + 1}", "audio": "20261212-200000-w.m4a"}
                for k in range(8)]
        rows += [{"time": iso_at(base + 500), "speaker": "人物50", "audio": "20261212-210000.m4a"}]
        rows += [{"time": "読めない", "speaker": "人物60", "audio": "20261212-200000-w.m4a"}]
        (home / "records" / "2026-12-12.json").write_text(json.dumps({"conversations": [{"lines": rows}]}), encoding="utf-8")
        day = s79pc.room_voice_day(home, "2026-12-12", {"20261212-200000-w.m4a"}, {})
        parsed = [s79pc._line_seconds(v) for v in ("2026-12-13T20:00:13.720Z", "2026-12-14T05:00:13.720+09:00",
                                                  1_800_000_000_000, 1_800_000_000, "", None, True, "x")]
        ok = day == {"room": 3, "kept": 6, "cap": 5} \
            and parsed[0] == parsed[1] and parsed[2] == parsed[3] == 1_800_000_000.0 \
            and parsed[4:] == [None, None, None, None]
        failed += say(ok, f"33-32: 本番と同じ ISO の文字の time でも数える（Z・+09:00・ミリ秒の数・秒の数が同じに読める）（{day}）")
    return failed


# MARK: - 33-34・33-36


def check_machine_gold() -> int:
    import goldset

    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        folder = home / goldset.MACHINE_DIR
        rows = []
        for index, (scene, text) in enumerate((("home", "見本の山田さんと話した"), ("home", "今日は晴れです"),
                                               ("other", "見本の会議は三時から"), ("other", "音声の無い行"))):
            ident = f"m{index}"
            (folder / scene).mkdir(parents=True, exist_ok=True)
            if index < 3:
                with wave.open(str(folder / scene / f"{ident}.wav"), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(16000)
                    w.writeframes(b"\x00\x00" * 1600)
            rows.append({"id": ident, "scene": scene, "text": text, "file": f"{scene}/{ident}.wav"})
        (folder / "index.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\nこわれた行\n",
                                            encoding="utf-8")
        found = goldset.machine_items(home)
        failed += say([i["id"] for i in found] == ["m0", "m1", "m2"] and goldset.due_machine(home, 400, len(found)),
                      "33-34: 機械の正解は、音声のファイルがある行だけ使う")
        answers = {"m0": ("見本の山田さんと話した", {"haas": "見本のやまださんと話した", "whisper": "見本の山田さんと話した"}),
                   "m1": ("今日は晴れです", {"haas": "今日は晴れです", "whisper": "今日は晴れです"}),
                   "m2": ("見本の会議は三時", {"haas": "見本の会議は三時から", "whisper": "見本の会議は三時"})}
        order = iter(["m0", "m1", "m2"])
        calls: list[str] = []

        def transcribe(audio):
            ident = next(order)
            calls.append(ident)
            text, votes = answers[ident]
            return [{"text": text, "votes": votes}]

        stops = iter([False, False, True])
        logs: list[str] = []
        first = goldset.score_machine(home, 400, transcribe, lambda: next(stops), logs.append, words=["山田", "会議", "無い言葉"],
                                      found=found)
        run = json.loads((home / goldset.MACHINE_RUN).read_text(encoding="utf-8"))
        partial = first is None and calls == ["m0", "m1"] and sorted(run["rows"]) == ["m0", "m1"] \
            and "text" not in json.dumps(run) and "山田" not in json.dumps(run, ensure_ascii=False)
        failed += say(partial, "33-34: 途中で新しい仕事が来たら止め、済んだ分の数だけ置く（文は置かない）")
        entry = goldset.score_machine(home, 400, transcribe, lambda: False, logs.append, words=["山田", "会議", "無い言葉"],
                                      found=found)
        scores = json.loads((home / goldset.FILE).read_text(encoding="utf-8"))
        ok = entry is not None and calls == ["m0", "m1", "m2"] and entry["items"] == 3 \
            and entry["by_scene"]["home"]["items"] == 2 and entry["by_scene"]["other"]["items"] == 1 \
            and entry["by_scene"]["home"]["cer"] == 0.0 and entry["by_scene"]["other"]["cer"] > 0 \
            and entry["engines"]["haas"] > entry["engines"]["whisper"] > 0 \
            and entry["names"] == {"ref": 2, "vote": 1.0, "engines": {"haas": 0.5, "whisper": 1.0}} \
            and not (home / goldset.MACHINE_RUN).exists() and "400" in scores["machine"] and scores["builds"] == {} \
            and not goldset.due_machine(home, 400, 3) and goldset.due_machine(home, 401, 3)
        failed += say(ok, f"33-34: 続きから終わらせ、場面ごと・モデルごと・固有名詞の数を版ごとに置く（{entry and entry['by_scene']}）")
        effect = goldset.vote_effect(entry)
        lines = goldset.machine_lines_for_summary(home)
        ok = effect is not None and effect["engine"] == "haas" and effect["diff_points"] > 0 and len(lines) == 2 \
            and "場面ごと: home 2 個" in lines[0] and "Whisper の票の効き目" in lines[1] and "固有名詞 2 個" in lines[1] \
            and "山田" not in "".join(lines)
        failed += say(ok, f"33-36: Whisper の票の効き目（多数決と軽いモデルだけの差・固有名詞）を 1 行に（文や言葉は出さない）: 差 {effect and effect['diff_points']}")
        # 人の正解集の点数を書き直しても、機械の正解の点数は消えない
        data = goldset.read_scores(home)
        data["builds"]["400"] = {"at": "2026-12-13T03:00:00", "items": 46, "cer": 0.386, "engines": {}, "seconds": 1}
        (home / goldset.FILE).write_text(json.dumps(data), encoding="utf-8")
        failed += say("400" in goldset.read_machine(home) and goldset.lines_for_summary(home),
                      "33-34: 人の正解集の点数（builds）と機械の正解の点数（machine）は別の入れ物")
    return failed


# MARK: - 33-7


def check_build_drop() -> int:
    import s23gaps

    failed = 0
    days = {"2026-12-08": {"recorded_min": {"watch": 1186.7, "phone": 0}, "builds": {"watch": "574", "app": "580", "pc": "326"}},
            "2026-12-09": {"recorded_min": {"watch": 1822.6, "phone": 0}, "builds": {"watch": "580", "app": "580", "pc": "335"}},
            "2026-12-10": {"recorded_min": {"watch": 1215.7, "phone": 0}, "builds": {"watch": "580", "app": "580", "pc": "335"}},
            "2026-12-11": {"recorded_min": {"watch": 2034.2, "phone": 0}, "builds": {"watch": "580", "app": "580", "pc": "337"}},
            "2026-12-12": {"recorded_min": {"watch": 848.5, "phone": 150.8}, "builds": {"watch": "585", "app": "585", "pc": "343"}}}
    drops = s23gaps.build_drops(days, "2026-12-13")
    ok = drops == [] and s23gaps.day_minutes({"watch": 2034.2, "phone": 0}, "watch") is None \
        and s23gaps.day_minutes({"watch": 800, "phone": 300}, "app") == 800 and s23gaps.day_minutes({"watch": 800, "phone": 300}, "watch") == 800
    failed += say(ok, f"33-7: 1 日（1,440 分）を超える数の日は比べない・新しい版が 2 日そろうまで言わない・時計と iPhone は足さない（{drops}）")
    days["2026-12-13"] = {"recorded_min": {"watch": 300, "phone": 0}, "builds": {"watch": "585", "app": "585", "pc": "343"}}
    real = s23gaps.build_drops(days, "2026-12-14")
    ok = [d["part"] for d in real] == ["app", "watch", "pc"] and real[1]["old_min"] == 1216 and real[1]["new_min"] == 574 \
        and real[2]["old"] == "335" and real[2]["new"] == "343"
    failed += say(ok, f"33-7: 本当に減ったとき（2 日つづけて 3 割以上）は今までどおり知らせる（{[(d['part'], d['old_min'], d['new_min']) for d in real]}）")
    return failed


# MARK: - つなぎ目（文字で確かめる。重い部品は読み込まない）


def check_wiring() -> int:
    failed = 0
    here = Path(__file__).resolve().parent
    main = (here / "lifelog_pc.py").read_text(encoding="utf-8")
    ops = (here / "ops.py").read_text(encoding="utf-8")
    watch = (here / "watchroute.py").read_text(encoding="utf-8")
    import apns
    import updater
    import watchroute

    ok = ("GET", "/w/alive") in watchroute.PATHS and ("GET", "/w/have") in watchroute.PATHS and "s79pc.http_alive" in watch \
        and "s79pc.HAVE_GETS" in main and "s79pc.ALIVE_GETS" in main and "**s79pc.hello_extra()" in main \
        and "found.extend(s79pc.FEATURES)" in main and "s79pc.start(sys.modules[__name__])" in main
    failed += say(ok, "受け口: GET /w/alive・/w/have（時計の外の道）・GET /watch-alive・/jobs-have・/hello の queue・features")
    ok = "s79pc.light_now(load_config(), queued_jobs())" in main and "mark_pending=light or day_light" in main \
        and "local_files_only" in main and "gpu.start_guard(HOME, log, load_config())" in main
    failed += say(ok, "文字起こし: 軽い道・昼は軽いモデルだけ・小さい型は取ってこない・守りに設定を渡す")
    ok = "s79_minute(now, settings)" in ops and "s79_patrol(now, settings)" in ops and "build_small=None if fake else build_small_engine" in ops \
        and "s79pc.note_done()" in ops and "## s79 の数" in ops
    failed += say(ok, "見回り: 1 分ごと・10 分ごとの s79 の仕事と、summary.md の節")
    ok = updater.BACKLOG_JOBS == 0 and updater.read_settings({})["backlog_jobs"] == 0 \
        and updater.read_settings({"update_backlog_jobs": 300})["backlog_jobs"] == 300 and dict(apns.LIMITS["wake"])[86400] == 20
    failed += say(ok, "33-23: 自動の入れ替えの「遅れている時の形」は既定オフ（本人の決定待ち・300 を書けば動く）・33-14: wake は 1 日 20 回まで")
    names = set(re.findall(r'"([a-z_0-9]+)"', (here / "s79pc.py").read_text(encoding="utf-8")))
    wanted = {"queue_light_over", "queue_retry_after", "queue_retry_cap", "watch_alive", "wake_idle_minutes", "wake_idle_per_day",
              "asr_priority", "room_voice_per_hour", "whisper_daytime"}
    failed += say(wanted <= names, f"止める設定の名前がコードにある（{sorted(wanted - names)}）")
    ok = s79pc.tidy_shadow_features({}) == [] and s79pc.tidy_shadow_features(None) == [] \
        and s79pc.tidy_shadow_features({"tidy_shadow": "true"}) == [] \
        and s79pc.tidy_shadow_features({"tidy_shadow": True}) == ["tidyshadow"] \
        and "found.extend(s79pc.tidy_shadow_features(load_config()))" in main
    failed += say(ok, "続きC: 夜の整理の影の試しの合図 tidyshadow は既定で出さない（config の tidy_shadow が true のときだけ）")
    return failed


CHECKS = (check_planned_exit, check_safe_hours, check_small_whisper, check_ollama_yield, check_queue_rules,
          check_alive_and_wake, check_priority_and_room, check_machine_gold, check_build_drop, check_wiring)


def run_all() -> int:
    failed = 0
    for check in CHECKS:
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001 — 1 つが落ちても、ほかは確かめる
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が途中で落ちました: {error!r}")
    return failed


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(main())
