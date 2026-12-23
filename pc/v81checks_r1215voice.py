"""2026-12-15 1 つの声に 2 人が混ざっているのを分ける（中身は voicesplit.py と knowme.py の口）。

    python pc/v81checks_r1215voice.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・音声・モデルは使わない（一時のフォルダ・作り物の記録・作り物の声の特徴・作り物の音）。確かめること:
- 声の高さ: 120 Hz と 230 Hz の作り物の声の高さを、だいたい合って測る。短すぎる行は測らない。
- 高さの切れ目: 2 つの山の間で切る・分かれ具合が大きい。1 つの山では分かれ具合が小さい。
- 自動: 同じ場面でかわるがわる話す 2 人（低い声と高い声・声の特徴が少し違う）は分ける案になる。少ないほうを移す・
  高さを測れなかった行は元のまま。1 人の声（高さが 1 つの山）・声の特徴がとても近いものは分けない。
- 自分・名前のある人は、2 人が混ざっていても自動では分けない（名前を付け替えない）。
- 作り物の記録も、本物と同じ読み方（records.parse_record）を通す。行の時刻は 1970 年からのミリ秒の数になる（2026-12-16〜23 は、
  ここが ISO の文のままだったので、本物の記録でだけ TypeError になるのに気づけなかった）。案の時刻は ISO の文。
- 1 つの声でつまずいても、ほかの声と頼みは進む。記録（log.txt）にはエラーの種類だけ。
- 本人の頼み（POST /voice-split）: 形の違う頼みは 400。同じ番号のまだの頼みは 1 つ。重い所の時間でなければ待つ・
  時間になったら答える（ゆるい決まり。音声が無ければ声の特徴の 2-means）。少なすぎる声は too_few。
- GET /voice-split: 流れた案は出さない。案に名前（話し手の名前）を入れない。knowme の口と features に乗っている。
"""

from __future__ import annotations

import datetime
import io
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import knowme  # noqa: E402
import records  # noqa: E402
import voices  # noqa: E402
import voicesplit  # noqa: E402

RATE = voicesplit.RATE
TODAY = datetime.date(2026, 12, 15)
DAY = "2026-12-14"


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


def tone(hz: float, seconds: float) -> np.ndarray:
    """作り物の声（倍音のある周期の音）"""
    t = np.arange(int(seconds * RATE), dtype=np.float64) / RATE
    wave = sum(np.sin(2 * np.pi * hz * k * t) / k for k in (1, 2, 3))
    return (0.3 * wave).astype(np.float32)


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


class FakeStore:
    def __init__(self, days: dict[str, dict]) -> None:
        self.days = days

    def day(self, day: str):
        return self.days.get(day)


class FakeHandler:
    def __init__(self, body: bytes) -> None:
        self.headers = {"Content-Length": str(len(body))}
        self.rfile = io.BytesIO(body)
        self.status = None
        self.json = None

    def send_json(self, status: int, data: dict) -> None:
        self.status, self.json = status, data


def make_world(home: Path, people: dict[str, dict], audios: int = 6, per_audio: int = 12, seed: int = 1, hour: int = 10):
    """people: 印 → {"speaker", "speakerID", "voices": [(高さ Hz, 特徴の向き), ...]}。
    同じ音声の中で、その人の行を voices の順にかわるがわる置く。音（音声の名前 → 作り物の波）と記録を作る"""
    rng = np.random.default_rng(seed)
    sounds: dict[str, np.ndarray] = {}
    truth: dict[str, float] = {}
    lines: list[dict] = []
    store = voices.DayStore(home, DAY)
    for a in range(audios):
        name = f"20261214-{hour:02d}{a:02d}00-w.m4a"
        pieces = []
        at = 0.0
        for n in range(per_audio):
            for label, who in people.items():
                hz, direction = who["voices"][n % len(who["voices"])]
                seconds = 2.0
                pieces.append(tone(hz, seconds))
                pieces.append(np.zeros(int(0.2 * RATE), dtype=np.float32))
                moment = datetime.datetime(2026, 12, 14, 1, a, 0, tzinfo=datetime.timezone.utc) + datetime.timedelta(
                    seconds=at)
                stamp = records.iso_ms(records.parse_time(moment.isoformat(), "time"))
                truth[label + "|" + stamp] = hz
                lines.append({"time": stamp, "audio": name, "offset": at,
                              "end": at + seconds, "speaker": who["speaker"], "speakerID": who["speakerID"],
                              "text": f"作り物の行 {a}-{n}"})
                store.vectors[voices.seg_key(name, at, at + seconds)] = unit(direction + rng.normal(0, 0.05, 64)
                                                                              ).astype(np.float32)
                at += seconds + 0.2
        sounds[name] = np.concatenate(pieces)
    store.save()
    parsed = records.parse_record({"conversations": [{"start": "2026-12-14T01:00:00Z", "lines": lines}]})
    return FakeStore({DAY: parsed}), sounds, truth


def audio_tools(folder: Path, sounds: dict[str, np.ndarray]):
    """作り物の音声のファイル（中身は音声の名前だけ）と、その名前から作り物の波を返す読み方"""
    folder.mkdir(parents=True, exist_ok=True)

    def find_audio(name: str):
        if name not in sounds:
            return None
        path = folder / name
        path.write_bytes(name.encode("utf-8"))
        return path

    return find_audio, (lambda data: sounds[data.decode("utf-8")])


def directions(seed: int = 7, cos: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """近さが cos くらいの 2 つの向き"""
    rng = np.random.default_rng(seed)
    a = unit(rng.normal(0, 1, 64))
    b = unit(rng.normal(0, 1, 64))
    b = unit(b - (b @ a) * a)
    return a, unit(cos * a + np.sqrt(1 - cos * cos) * b)


def check_pitch() -> int:
    failed = 0
    low = voicesplit.clip_pitch(tone(120, 2.0), 0.0, 2.0)
    high = voicesplit.clip_pitch(tone(230, 2.0), 0.0, 2.0)
    failed += say(low is not None and abs(low - 120) < 8 and high is not None and abs(high - 230) < 12,
                  f"声の高さ: 作り物の 120 Hz と 230 Hz をだいたい合って測る（{low and round(low)}・{high and round(high)}）")
    failed += say(voicesplit.clip_pitch(tone(120, 0.3), 0.0, 0.3) is None, "短すぎる行（0.5 秒未満）は測らない")
    cut, eta = voicesplit.split_1d([voicesplit.semitones(h) for h in [118, 120, 125, 122, 119, 228, 232, 235, 230, 226]])
    failed += say(cut is not None and voicesplit.semitones(125) < cut < voicesplit.semitones(226) and eta > 0.9,
                  f"高さの切れ目: 2 つの山の間で切る・分かれ具合が大きい（{eta:.2f}）")
    _cut, flat = voicesplit.split_1d([voicesplit.semitones(h) for h in [180, 185, 190, 195, 200, 205, 210, 215, 220, 225]])
    failed += say(flat < 0.9, f"1 つの山（一様）では分かれ具合が 2 つの山より小さい（{flat:.2f}）")
    return failed


def check_auto() -> int:
    failed = 0
    a, b = directions(cos=0.5)
    near_a, near_b = directions(seed=9, cos=0.97)
    with tempfile.TemporaryDirectory(prefix="v81r1215-") as tmp:
        home = Path(tmp)
        # 名前の無い 1 つの声に、低い声（少ない）と高い声（多い）。同じ音声でかわるがわる
        people = {
            "u:1": {"speaker": "人物1", "speakerID": "1", "voices": [(120.0, a), (230.0, b), (230.0, b)]},
            "u:2": {"speaker": "人物2", "speakerID": "2", "voices": [(200.0, near_a), (202.0, near_b)]},
            "me": {"speaker": "自分", "speakerID": "me", "voices": [(120.0, a), (230.0, b), (230.0, b)]},
            "n:5": {"speaker": "見本 太郎", "speakerID": "5", "voices": [(120.0, a), (230.0, b), (230.0, b)]},
        }
        store, sounds, truth = make_world(home, people)
        find_audio, load_audio = audio_tools(home / "snd", sounds)
        labels = voicesplit._labels(home, store, voicesplit.settings({}), TODAY)
        failed += say(all(isinstance(line["time"], int) for c in store.day(DAY)["conversations"] for line in c["lines"])
                      and all(isinstance(r["time"], str) and r["time"].endswith("Z") for e in labels.values() for r in e["rows"]),
                      "本物と同じ形の記録（行の時刻は数）から、時刻を ISO の文にそろえて集める")
        failed += say(set(labels) >= {"u:1", "u:2", "me", "n:5"} and len(labels["u:1"]["vecs"]) == 72,
                      f"作り物の記録と声の特徴が読める（{ {k: len(v['vecs']) for k, v in labels.items()} }）")
        plan, numbers = voicesplit.auto_plan("u:1", labels["u:1"], voicesplit.settings({}), find_audio, load_audio,
                                             None, TODAY)
        failed += say(plan is not None and plan["status"] == "split" and plan["speaker_id"] == "1"
                      and plan["move_count"] == 24 and plan["keep_count"] == 48 and plan["by"] == "pitch",
                      f"自動: かわるがわる話す低い声と高い声は分ける案（少ないほうの 24 行を移す）。数 {numbers}")
        if plan:
            text = json.dumps(plan, ensure_ascii=False)
            failed += say("見本 太郎" not in text and "人物1" not in text and plan["label"] == "見立て（仮）"
                          and len(plan["move_samples"]) >= 1 and len(plan["keep_samples"]) >= 1
                          and all(len(s["time"]) == 8 for s in plan["move_samples"]),
                          "案に話し手の名前を入れない・代表の行（日・時刻 HH:MM:SS・40 字まで）がある")
            moved = {m["time"] for m in plan["move"]}
            lows = {key.split("|", 1)[1] for key, hz in truth.items() if key.startswith("u:1|") and hz < 150}
            failed += say(moved == lows, "移す行は、その人物N の低い声の行だけ（時刻は ISO のまま）")
            again, _ = voicesplit.auto_plan("u:1", labels["u:1"], voicesplit.settings({}), find_audio, load_audio,
                                            None, TODAY)
            failed += say(again is not None and again["id"] == plan["id"], "作り直しても同じ id（アプリは 1 回だけ当てる）")
        single, why = voicesplit.auto_plan("u:2", labels["u:2"], voicesplit.settings({}), find_audio, load_audio,
                                           None, TODAY)
        failed += say(single is None and why["why"], f"1 人の声（高さ 1 つの山・特徴が近い）は分けない（{why['why']}）")
        # 高さは 2 つの山でも、高さで分けた群の声の特徴がとても近い（同じ人の裏返り・取り違え）は分けない
        pn_people = {"u:3": {"speaker": "人物3", "speakerID": "3", "voices": [(120.0, near_a), (230.0, near_a)]}}
        with tempfile.TemporaryDirectory(prefix="v81r1215b-") as tmp2:
            store2, sounds2, _truth2 = make_world(Path(tmp2), pn_people, seed=3, hour=11)
            sounds.update(sounds2)
            labels2 = voicesplit._labels(Path(tmp2), store2, voicesplit.settings({}), TODAY)
            entry = labels2["u:3"]
            km = voicesplit.splitcand.measure(entry)
            f0 = voicesplit.measure_pitch(entry["rows"], find_audio, load_audio, 400)
            pn = voicesplit.pitch_numbers(entry, f0)
            reasons = voicesplit.why_not({**km, "centroid_cos": 0.5}, pn, voicesplit.settings({}))
            failed += say("pitch_cos" in reasons, f"高さが 2 つでも、声の特徴がとても近ければ分けない（{reasons}）")
        # 見回り: 重い所の時間でなければ何もしない。時間なら、名前の無い声だけ見て案を置く
        cfg = {"voice_split": {"min_gap_hours": 0}}
        got = voicesplit.run(home, store, cfg, lambda _t: None, False, find_audio, load_audio, today=TODAY)
        failed += say(got.get("skipped") == "not heavy time" and not (home / voicesplit.FOLDER / voicesplit.FILE).exists(),
                      "重い所の時間でなければ、音声を読まない・何も置かない")
        logs: list[str] = []
        got = voicesplit.run(home, store, cfg, logs.append, True, find_audio, load_audio, today=TODAY)
        data = voicesplit.read(home, today=TODAY)
        ids = [i["speaker_id"] for i in data.get("items", [])]
        failed += say(got.get("found") == 1 and ids == ["1"] and got.get("checked") == 2,
                      f"自動: 名前の無い声だけ見て（自分・名前のある人は見ない）、2 人の声だけ案にする（{got}・{ids}）")
        failed += say(logs and all("人物" not in t and "見本" not in t for t in logs), "記録（log）には数だけ")
        again = voicesplit.run(home, store, cfg, lambda _t: None, True, find_audio, load_audio, today=TODAY)
        failed += say(again.get("checked") == 0 and len(voicesplit.read(home, today=TODAY)["items"]) == 1
                      and "seen" not in voicesplit.read(home, today=TODAY),
                      f"見た声は、行が増えるまで見直さない（{again}）・見た声の控えは GET に出さない")
        placed_file = home / voicesplit.FOLDER / voicesplit.FILE
        older = json.loads(placed_file.read_text(encoding="utf-8"))
        older["version"] = voicesplit.VERSION - 1
        placed_file.write_text(json.dumps(older, ensure_ascii=False), encoding="utf-8")
        redo = voicesplit.run(home, store, cfg, lambda _t: None, True, find_audio, load_audio, today=TODAY)
        failed += say(redo.get("checked") == 2 and redo.get("found") == 0
                      and len(voicesplit.read(home, today=TODAY)["items"]) == 1,
                      f"前の版の「見た」控えは使わず、1 回だけ見直す。同じ案は増えない（{redo}）")
        later = voicesplit.read(home, today=TODAY + datetime.timedelta(days=30))
        failed += say(later.get("available") is True and later.get("items") == [], "流れた案（14 日）は出さない")

        # 1 つの声でつまずいても、ほかの声は見る（つまずいた声は、行が増えるまで見直さない）
        real, logs2 = voicesplit.auto_plan, []
        with tempfile.TemporaryDirectory(prefix="v81r1215c-") as tmp3:
            store3, sounds3, _truth3 = make_world(Path(tmp3), {k: people[k] for k in ("u:1", "u:2")}, hour=12)
            sounds.update(sounds3)

            def trip(label, *rest):
                if label == "u:2":
                    raise TypeError("作り物の中身")
                return real(label, *rest)

            voicesplit.auto_plan = trip
            try:
                got = voicesplit.run(Path(tmp3), store3, cfg, logs2.append, True, find_audio, load_audio, today=TODAY)
            finally:
                voicesplit.auto_plan = real
            placed = [i["speaker_id"] for i in voicesplit.read(Path(tmp3), today=TODAY).get("items", [])]
        failed += say(got.get("broken") == 1 and got.get("found") == 1 and placed == ["1"]
                      and "TypeError" in " ".join(logs2) and "作り物の中身" not in " ".join(logs2),
                      f"1 つの声でつまずいても、ほかの声の案は置く・記録にはエラーの種類だけ（{got}）")

        # 本人の頼み
        bad = FakeHandler(json.dumps({"speaker_id": "人物1"}).encode("utf-8"))
        voicesplit.http_post(bad, home, lambda _t: None)
        failed += say(bad.status == 400, "頼みの形が違う（番号でない）と 400")
        ok = FakeHandler(json.dumps({"speaker_id": "1"}).encode("utf-8"))
        voicesplit.http_post(ok, home, lambda _t: None)
        twice = voicesplit.add_ask(home, "1")
        failed += say(ok.status == 200 and ok.json.get("queued") is True and twice is False,
                      "頼みを受ける（200 queued）・同じ番号のまだの頼みは 1 つ")
        voicesplit.add_ask(home, "9")  # 記録に無い声
        got = voicesplit.run(home, store, cfg, lambda _t: None, False, find_audio, load_audio, today=TODAY)
        failed += say(got.get("skipped") == "not heavy time", "頼みも、重い所の時間まで待つ")
        got = voicesplit.run(home, store, {"voice_split": {"min_gap_hours": 99}}, lambda _t: None, True, find_audio,
                             None, today=TODAY)
        items = {i["speaker_id"]: i for i in voicesplit.read(home, today=TODAY)["items"] if i.get("asked")}
        failed += say(got.get("asked") == 2 and items.get("1", {}).get("status") == "split"
                      and items["1"].get("by") == "voice" and items.get("9", {}).get("status") == "too_few",
                      f"頼みに答える: 音声が無ければ声の特徴の 2-means で分ける・記録に無い声は too_few（{got}）")
        asks = json.loads((home / voicesplit.FOLDER / voicesplit.ASKS).read_text(encoding="utf-8"))
        failed += say(all(a.get("done") for a in asks), "答えた頼みには済みの印")
    return failed


def check_wiring() -> int:
    failed = 0
    failed += say("/voice-split" in knowme.GETS and "/voice-split" in knowme.POSTS and "voicesplit" in knowme.FEATURES,
                  "GET・POST /voice-split が knowme の口に乗っている・features に voicesplit")
    cfg = voicesplit.settings({"voice_split": {"min_gap_st": 9.0, "unknown": 1}})
    failed += say(cfg["min_gap_st"] == 9.0 and "unknown" not in cfg and "仮" in voicesplit.DEFAULTS["_note"],
                  "config.json の voice_split で上書きできる（知らない鍵は無視）・しきい値の説明に「仮」")
    return failed


def run_all() -> int:
    return check_pitch() + check_auto() + check_wiring()


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
