"""2026-12-16 本人の相談「冬は袖の音で時計がやられる」: 時計の袖のこすれを PC で見分けて、こすれた行の確からしさを下げる（rubcheck.py）。

    python pc/v82checks_r1216rub.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・モデル・録音は使わない（一時のフォルダ・作り物の音・作り物のモデル）。確かめること:
- 高めの平らな雑音（「シャッシャッ」）はこすれ。声らしい倍音・低いうなり・小さすぎる音はこすれにしない
- こすれた区間の行だけ rubbed を付け、確からしさに 0.85 を掛ける（確からしさの無い行は 0.8 に掛ける）。ほかの行は変えない
- run_job: 時計の区切り（-w.m4a）だけ調べる。"rub_check": false で止まる。記録には数だけ書く（文の中身は書かない）
"""

from __future__ import annotations

import io
import sys
import tempfile
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import jobqueue  # noqa: E402
import lifelog_pc as main  # noqa: E402
import rubcheck  # noqa: E402

RATE = main.RATE
RNG = np.random.default_rng(16)


def say(ok: bool, text: str) -> int:
    print(("OK  " if ok else "NG  ") + text, flush=True)
    return 0 if ok else 1


def voice(seconds: float, amp: float = 0.2) -> np.ndarray:
    """声らしい音（150Hz の倍音を 1kHz くらいまで・高い音は少ない）"""
    t = np.arange(int(seconds * RATE)) / RATE
    out = sum((amp / k) * np.sin(2 * np.pi * 150 * k * t) for k in range(1, 8))
    return out.astype(np.float32)


def rub(seconds: float, amp: float = 0.1) -> np.ndarray:
    """袖のこすれらしい音（平らな雑音。低い所を少し削る）"""
    x = RNG.normal(0, amp, int(seconds * RATE))
    x = x - np.convolve(x, np.ones(8) / 8, mode="same")
    return x.astype(np.float32)


def hum(seconds: float, amp: float = 0.2) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * 50 * t)).astype(np.float32)


def check_flags() -> int:
    failed = 0
    loud, flag = rubcheck.flags(rub(2.0), RATE)
    failed += say(len(flag) == 4 and loud.all() and flag.all(), f"高めの平らな雑音はこすれ（{int(flag.sum())}/4）")
    loud, flag = rubcheck.flags(voice(2.0), RATE)
    failed += say(loud.all() and not flag.any(), "声らしい倍音はこすれにしない")
    loud, flag = rubcheck.flags(hum(2.0), RATE)
    failed += say(not flag.any(), "低いうなりはこすれにしない")
    loud, flag = rubcheck.flags(rub(2.0, amp=0.0005), RATE)
    failed += say(not loud.any() and not flag.any(), "小さすぎる音（-45dBFS より下）は見ない")
    loud, flag = rubcheck.flags(np.zeros(100, dtype=np.float32), RATE)
    failed += say(len(loud) == 0 and len(flag) == 0, "0.5 秒より短い音は空")
    return failed


def check_mark() -> int:
    failed = 0
    audio = np.concatenate([voice(2.0), rub(2.0), voice(2.0)])
    lines = [{"start": 0.0, "end": 2.0, "text": "a", "confidence": 0.9},
             {"start": 2.0, "end": 4.0, "text": "b", "confidence": 0.9},
             {"start": 2.5, "end": 3.5, "text": "c"},
             {"start": 4.0, "end": 6.0, "text": "d", "confidence": 0.7},
             {"start": True, "end": 3.0, "text": "e", "confidence": 0.9}]
    got = rubcheck.mark(lines, audio, RATE)
    ok = got["rubbed"] == 2 and lines[1].get("rubbed") is True and lines[1]["confidence"] == round(0.9 * 0.85, 2) \
        and lines[2].get("rubbed") is True and lines[2]["confidence"] == round(0.8 * 0.85, 2)
    failed += say(ok, f"こすれた区間の行だけ rubbed・確からしさ ×0.85（無い行は 0.8 に掛ける）: {got}")
    ok = "rubbed" not in lines[0] and lines[0]["confidence"] == 0.9 and "rubbed" not in lines[3] \
        and lines[3]["confidence"] == 0.7 and "rubbed" not in lines[4]
    failed += say(ok, "声だけの行・時刻の壊れた行は変えない")
    clean = [{"start": 0.0, "end": 2.0, "text": "a", "confidence": 0.9}]
    got = rubcheck.mark(clean, voice(2.0), RATE)
    failed += say(got["rubbed"] == 0 and got["blocks"] == 0 and clean[0] == {"start": 0.0, "end": 2.0, "text": "a",
                                                                          "confidence": 0.9}, "こすれの無い音では何も変えない")
    ok = rubcheck.is_watch("20261216-081500-w.m4a") and not rubcheck.is_watch("20261216-081500.m4a") \
        and not rubcheck.is_watch(None) and rubcheck.on({}) and rubcheck.on(None) and not rubcheck.on({"rub_check": False})
    failed += say(ok, "時計の区切りだけ・\"rub_check\": false で止まる（既定は使う）")
    return failed


class Fake:
    provider = "cpu"

    def __init__(self, name: str, text: str) -> None:
        self.name = self.label = name
        self.text = text

    def run(self, audio, segments, hints, prompt):
        return [self.text for _ in segments]


def wav_bytes(audio: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def run_one(folder: Path, name: str, config: dict) -> tuple[list[dict], list[str]]:
    logged: list[str] = []
    # Handler.engine が無かったなら、終わったら消す（あとの試しは hasattr で作り物を入れるため。None を残さない）
    had_engine = "engine" in vars(main.Handler)
    saved = (getattr(main.Handler, "engine", None), main._vad_failed, main.log, main.load_config)
    try:
        main.log = logged.append
        main._vad_failed = time.time()  # Silero VAD を取ってこないで、音の大きさで声の区間を探す
        main.load_config = lambda: dict(config)
        main.Handler.engine = main.Ensemble([Fake("haas", "秘密の話です"), Fake("reazon", "秘密の話です")])
        queue = jobqueue.JobQueue(folder, main.run_job, logged.append)
        audio = np.concatenate([np.zeros(RATE, np.float32), voice(2.0), np.zeros(RATE, np.float32),
                                rub(2.0), np.zeros(RATE, np.float32)])
        data = wav_bytes(audio)
        assert queue.begin(name)[0] == "ok"
        queue.part_path(name).write_bytes(data)
        queue.commit(name, {"hints": []}, len(data), None)
        queue.step()
        done = queue.get(name) or {}
        return list((done.get("result") or {}).get("lines") or []), logged
    finally:
        main.Handler.engine, main._vad_failed, main.log, main.load_config = saved
        if not had_engine and "engine" in vars(main.Handler):
            del main.Handler.engine


def check_run_job() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        lines, logged = run_one(Path(folder) / "a", "20261216-081500-w.m4a", {})
        rubbed = [line for line in lines if line.get("rubbed")]
        ok = len(lines) >= 2 and len(rubbed) == 1 and rubbed[0]["start"] >= 3.5 \
            and any("袖のこすれ: 1 行" in m for m in logged) and not any("秘密" in m for m in logged)
        failed += say(ok, f"run_job: 時計の区切りはこすれた行だけ印（{len(rubbed)}/{len(lines)} 行）・記録は数だけ")
        lines, logged = run_one(Path(folder) / "b", "20261216-081500-w.m4a", {"rub_check": False})
        failed += say(len(lines) >= 2 and not any(line.get("rubbed") for line in lines)
                      and not any("袖のこすれ" in m for m in logged), "run_job: \"rub_check\": false で調べない")
        lines, logged = run_one(Path(folder) / "c", "20261216-081500.m4a", {})
        failed += say(len(lines) >= 2 and not any(line.get("rubbed") for line in lines),
                      "run_job: iPhone の区切りは調べない（測ったのは時計の音だけ）")
    return failed


def run_all() -> int:
    return check_flags() + check_mark() + check_run_job()


if __name__ == "__main__":
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    sys.exit(1 if failed else 0)
