"""2026-12-16 本人の頼み: 小さい声の持ち上げ（clean_audio の後半）のオン・オフと、正解集の比べ（goldset.score_variant）。

    python pc/v81checks_r1216gain.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・モデル・正解集は使わない（一時のフォルダ・作り物の音声・作り物のモデル）。確かめること:
- clean_audio(gain=False) は低い音を削るだけで、小さい声を持ち上げない。gain=True（今まで）は持ち上げる
- gain_on は config.json の "clean_gain"（既定オン）を読む。gain_override はその糸の中だけ切り替え、抜ければ戻る
- Ensemble の文字起こしは、そのときの切り替えどおりの音をモデルに渡す
- 正解集の比べ: いつもの点数が出た版にだけ、逆の形を 1 回測って variants に書く（いつもの点数は変えない）。
  正解集の数が変われば出し直す。summary.md に 1 行足す。s21 の夜の段は今の形と逆の名前で測る・"goldset_gain_compare": false で止まる
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import wave
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import goldset  # noqa: E402
import lifelog_pc as main  # noqa: E402
import s21pc  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="r1216gain-"))
RATE = main.RATE


def say(ok: bool, text: str) -> int:
    print(("OK  " if ok else "NG  ") + text, flush=True)
    return 0 if ok else 1


def quiet_voice(seconds: float = 2.0, amp: float = 0.005) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def rms(a: np.ndarray) -> float:
    return float(np.sqrt(np.mean(a * a)))


def check_clean() -> int:
    failed = 0
    audio = quiet_voice()
    segs = [(0.0, 2.0)]
    lifted = main.clean_audio(audio, segs, gain=True)
    plain = main.clean_audio(audio, segs, gain=False)
    failed += say(rms(lifted) > rms(audio) * 4, f"持ち上げあり: 小さい声を持ち上げる（{rms(audio):.4f}→{rms(lifted):.4f}）")
    failed += say(abs(rms(plain) - rms(audio)) < rms(audio) * 0.1, f"持ち上げなし: 音量はそのまま（{rms(plain):.4f}）")
    rumble = (0.05 * np.sin(2 * np.pi * 20 * np.arange(2 * RATE) / RATE)).astype(np.float32)
    failed += say(rms(main.clean_audio(rumble, segs, gain=False)) < rms(rumble) * 0.5,
                  "持ち上げなしでも、80Hz より下の揺れは削る")

    keep = main.load_config
    try:
        main.load_config = lambda: {}
        default_on = main.gain_on()
        main.load_config = lambda: {"clean_gain": False}
        off = main.gain_on()
        with main.gain_override(True):
            forced = main.gain_on()
            seen: list[bool] = []
            other = threading.Thread(target=lambda: seen.append(main.gain_on()))
            other.start()
            other.join()
        after = main.gain_on()
        follows_config = rms(main.clean_audio(audio, segs)) < rms(audio) * 1.1
    finally:
        main.load_config = keep
    failed += say(default_on and not off and forced and seen == [False] and not after and follows_config,
                  "gain_on: 既定オン・\"clean_gain\": false で切る・gain_override はその糸の中だけ・抜けると戻る")
    return failed


class FakeEngine:
    name = "haas"
    provider = "cpu"
    label = "作り物"

    def __init__(self) -> None:
        self.levels: list[float] = []

    def run(self, audio, segments, hints, prompt):
        self.levels.append(rms(audio))
        return ["こんにちは" for _ in segments]


def check_ensemble() -> int:
    failed = 0
    eng = FakeEngine()
    ensemble = main.Ensemble([eng])
    audio = quiet_voice()
    keep = main.load_config
    try:
        main.load_config = lambda: {}
        ensemble.transcribe(audio, [(0.0, 2.0)], votes=True)
        with main.gain_override(False):
            ensemble.transcribe(audio, [(0.0, 2.0)], votes=True)
    finally:
        main.load_config = keep
    failed += say(len(eng.levels) == 2 and eng.levels[0] > rms(audio) * 4 and eng.levels[1] < rms(audio) * 1.1,
                  f"Ensemble: 切り替えどおりの音をモデルに渡す（{[round(x, 4) for x in eng.levels]}）")
    return failed


def write_wav(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.zeros(int(seconds * RATE), dtype="<i2").tobytes())


def make_gold(home: Path) -> Path:
    folder = home / "personal" / "data"
    folder.mkdir(parents=True)
    with (folder / "samples.jsonl").open("w", encoding="utf-8") as f:
        for name, seconds, text in (("a.wav", 1.0, "今日は晴れ"), ("b.wav", 2.0, "明日は雨")):
            write_wav(folder / name, seconds)
            f.write(json.dumps({"audio": name, "text": text, "seconds": seconds}, ensure_ascii=False) + "\n")
    return folder


def check_variant() -> int:
    failed = 0
    home = TMP / "home-v"
    folder = make_gold(home)
    good = {1.0: "今日は晴れ", 2.0: "明日は雨"}
    bad = {1.0: "今日は春", 2.0: "明日は雨"}

    def by(table):
        return lambda audio: [{"text": table[round(len(audio) / RATE, 1)],
                               "votes": {"haas": table[round(len(audio) / RATE, 1)]}}]

    logs: list[str] = []
    failed += say(not goldset.due_variant(home, 5, "gain_off", 2) and
                  goldset.score_variant(home, folder, 5, "gain_off", by(bad), lambda: False, logs.append) is None,
                  "いつもの点数が無い版では比べない")
    entry = goldset.score(home, folder, 5, by(good), lambda: False, logs.append)
    failed += say(goldset.due_variant(home, 5, "gain_off", 2) and not goldset.due_variant(home, 6, "gain_off", 2),
                  "いつもの点数が出た版だけ比べる時")
    stopped = goldset.score_variant(home, folder, 5, "gain_off", by(bad), lambda: True, logs.append)
    failed += say(stopped is None and goldset.due_variant(home, 5, "gain_off", 2), "新しい区切りが来たら途中でやめ、書かない")
    result = goldset.score_variant(home, folder, 5, "gain_off", by(bad), lambda: False, logs.append)
    saved = goldset.read_scores(home)["builds"]["5"]
    failed += say(result is not None and result["cer"] == round(2 / 9, 4) and saved["cer"] == entry["cer"] == 0.0
                  and saved["variants"]["gain_off"]["engines"]["haas"] == result["cer"]
                  and not goldset.due_variant(home, 5, "gain_off", 2) and not goldset.due_variant(home, 5, "gain_off", 3),
                  f"variants に書く・いつもの点数は変えない・正解集が増えても、いつもの点数と同じ個数なら出し直さない（{saved}）")
    with (folder / "samples.jsonl").open("a", encoding="utf-8") as f:  # 正解集が 1 つ増えた
        write_wav(folder / "c.wav", 3.0)
        f.write(json.dumps({"audio": "c.wav", "text": "会議です", "seconds": 3.0}, ensure_ascii=False) + "\n")
    keep = goldset.read_scores(home)["builds"]["5"]["variants"]["gain_off"]
    again = goldset.score_variant(home, folder, 5, "gain_off", by(bad), lambda: False, logs.append)
    failed += say(again is not None and again["items"] == 2 == keep["items"],
                  "正解集が増えても、比べはいつもの点数と同じ個数（前から順）にそろえる")
    lines = goldset.lines_for_summary(home)
    failed += say(len(lines) == 2 and "小さい声の持ち上げなし" in lines[1] and "22.2%" in lines[1],
                  f"summary.md に 1 行足す（{lines}）")
    failed += say(any("持ち上げなし" in x and "いつもの形 0.0%" in x for x in logs), "記録に、いつもの形と並べて書く")
    return failed


def check_night() -> int:
    failed = 0
    home = TMP / "home-n"
    folder = make_gold(home)
    seen: list[bool] = []

    class Eng:
        def transcribe(self, audio, segments, votes=False):
            seen.append(fake_main.gain_on())
            return [{"text": "今日は晴れ", "votes": {"haas": "今日は晴れ"}}]

    fake_main = SimpleNamespace(
        RATE=RATE, MAX_SEGMENT=main.MAX_SEGMENT, BUILD=9, PERSONAL_DATA=folder, CLEAN_AUDIO=True,
        Handler=SimpleNamespace(engine=Eng()), log=lambda text: None,
        gain_on=main.gain_on, gain_override=main.gain_override)
    keep_main, keep_home, keep_cfg = s21pc.S.main, s21pc.S.home, main.load_config
    try:
        s21pc.S.main, s21pc.S.home = fake_main, home
        main.load_config = lambda: {}
        none_yet = s21pc.run_goldset_gain()
        goldset.score(home, folder, 9, lambda a: [{"text": "今日は晴れ", "votes": {}}], lambda: False, lambda t: None)
        first = s21pc.run_goldset_gain()
        again = s21pc.run_goldset_gain()
        main.load_config = lambda: {"clean_gain": False}
        flipped = s21pc.run_goldset_gain()
    finally:
        s21pc.S.main, s21pc.S.home, main.load_config = keep_main, keep_home, keep_cfg
    variants = goldset.read_scores(home)["builds"]["9"].get("variants") or {}
    failed += say(none_yet is None and first is not None and again is None and flipped is not None
                  and sorted(variants) == ["gain_off", "gain_on"] and seen[:2] == [False, False] and seen[2:] == [True, True],
                  f"夜の段: 今の形と逆で 1 版 1 回（持ち上げありの版は gain_off・外した版は gain_on）（{sorted(variants)}・{seen}）")
    source = Path(s21pc.__file__).read_text(encoding="utf-8")
    failed += say('config.get("goldset_gain_compare") is not False' in source, "\"goldset_gain_compare\": false で止まる")
    return failed


def make_machine(home: Path, rows: list[tuple[str, str, float, str]]) -> None:
    folder = home / goldset.MACHINE_DIR
    with _new_index(folder) as f:
        for rid, scene, seconds, text in rows:
            (folder / scene).mkdir(parents=True, exist_ok=True)
            write_wav(folder / scene / f"{rid}.wav", seconds)
            f.write(json.dumps({"id": rid, "scene": scene, "text": text}, ensure_ascii=False) + "\n")


def _new_index(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    return (folder / "index.jsonl").open("a", encoding="utf-8")


def check_machine() -> int:
    failed = 0
    home = TMP / "home-m"
    make_machine(home, [("m1", "home", 1.0, "今日は晴れ"), ("m2", "out", 2.0, "明日は雨")])
    good = {1.0: "今日は晴れ", 2.0: "明日は雨", 3.0: "会議です"}
    bad = {1.0: "今日は春", 2.0: "明日は雨", 3.0: "会議でした"}

    def by(table):
        return lambda audio: [{"text": table[round(len(audio) / RATE, 1)],
                               "votes": {"haas": table[round(len(audio) / RATE, 1)]}}]

    logs: list[str] = []
    found = goldset.machine_items(home)
    failed += say(not goldset.due_machine_variant(home, 4, "gain_off", len(found))
                  and goldset.score_machine(home, 4, by(bad), lambda: False, logs.append, variant="gain_off") is None,
                  "機械の正解: いつもの点数が無い版では比べない")
    base = goldset.score_machine(home, 4, by(good), lambda: False, logs.append)
    stopped = goldset.score_machine(home, 4, by(bad), lambda: True, logs.append, variant="gain_off")
    failed += say(base is not None and stopped is None and goldset.machine_run_path(home, "gain_off").exists()
                  and not goldset.machine_run_path(home).exists() and goldset.due_machine_variant(home, 4, "gain_off", 2),
                  "機械の正解: 途中で止めたら、いつもの続きとは別の置き場に残す")
    make_machine(home, [("m3", "home", 3.0, "会議です")])
    result = goldset.score_machine(home, 4, by(bad), lambda: False, logs.append, variant="gain_off")
    saved = goldset.read_machine(home)["4"]
    failed += say(result is not None and result["items"] == 2 and saved["cer"] == 0.0 and saved["items"] == 2
                  and saved["variants"]["gain_off"]["cer"] == round(2 / 9, 4)
                  and "home" in saved["variants"]["gain_off"]["by_scene"]
                  and not goldset.due_machine_variant(home, 4, "gain_off", 3)
                  and not goldset.machine_run_path(home, "gain_off").exists(),
                  f"機械の正解: variants に書く・いつもの点数は変えない・同じ個数にそろえる・場面ごとも出す（{saved.get('variants')}）")
    lines = goldset.machine_lines_for_summary(home)
    failed += say(any("小さい声の持ち上げなし（2 個）" in x and "22.2%" in x for x in lines), f"機械の正解: summary.md に 1 行（{lines}）")
    return failed


def check_machine_night() -> int:
    failed = 0
    home = TMP / "home-mn"
    make_machine(home, [("m1", "home", 1.0, "今日は晴れ")])
    seen: list[bool] = []

    class Eng:
        def transcribe(self, audio, segments, hints=None, votes=False):
            seen.append(fake_main.gain_on())
            return [{"text": "今日は晴れ", "votes": {"haas": "今日は晴れ"}}]

    fake_main = SimpleNamespace(
        RATE=RATE, MAX_SEGMENT=main.MAX_SEGMENT, BUILD=3, CLEAN_AUDIO=True,
        Handler=SimpleNamespace(engine=Eng()), log=lambda text: None,
        gain_on=main.gain_on, gain_override=main.gain_override)
    keep = (s21pc.S.main, s21pc.S.home, main.load_config, s21pc.recent_hints)
    try:
        s21pc.S.main, s21pc.S.home = fake_main, home
        main.load_config = lambda: {}
        s21pc.recent_hints = lambda limit=80: []
        before = s21pc.run_goldset_machine_gain()           # いつもの点数がまだ
        goldset.machine_run_path(home).write_text("{}", encoding="utf-8")
        goldset.score_machine(home, 3, lambda a: [{"text": "今日は晴れ", "votes": {}}], lambda: False, lambda t: None)
        goldset.machine_run_path(home).write_text("{}", encoding="utf-8")
        midway = s21pc.run_goldset_machine_gain()           # いつもの続きが残っている
        goldset.machine_run_path(home).unlink()
        first = s21pc.run_goldset_machine_gain()
        again = s21pc.run_goldset_machine_gain()
    finally:
        s21pc.S.main, s21pc.S.home, main.load_config, s21pc.recent_hints = keep
    failed += say(before is None and midway is None and first is not None and again is None and seen == [False]
                  and "gain_off" in goldset.read_machine(home)["3"].get("variants", {}),
                  f"機械の正解の夜の段: いつもの点数が出終わってから、逆の形で 1 版 1 回（{seen}）")
    return failed


def run_all() -> int:
    return check_clean() + check_ensemble() + check_variant() + check_night() + check_machine() + check_machine_night()


if __name__ == "__main__":
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    sys.exit(1 if failed else 0)
