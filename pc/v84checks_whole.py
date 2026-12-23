"""2026-12-23 本人「すすめる」: 声の判定で落とさないように、Haas-ja v1.5 に区切りをまるごと読ませる（haas15.py）。

    python pc/v84checks_whole.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・モデル・録音は使わない（作り物の音・作り物のモデル）。確かめること:
- 窓: 15〜28 秒の間の、いちばん静かな所で切る。短い区切りは 1 つの窓
- 読む: 声かもしれない所に掛からない窓は読まない・そこから離れた言葉は捨てる・時刻の作れない窓があれば区間ごとの読み方に戻す
- 置く: 区間の中の言葉・すぐ続く言葉（その行に足す）・離れた言葉（別の行。長すぎれば分ける・1 字だけなら作らない）
- 行の文は v1.5。確からしさはほかのモデルの近さから。裏付けの無い分・v1.5 が黙った行は 0.4 まで
- Ensemble: ほかのモデルには今の区間だけを渡す・行は時間の順・下書きは変わらない・まるごと読めなければ区間ごとの 1 票に戻る
- 口: 後で受け取る文字起こしと vad=union だけ。"haas15_whole": false・v1.5 が無い・声の判定のモデルが使えないときは今までどおり
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import haas15  # noqa: E402
import lifelog_pc as main  # noqa: E402

RATE = main.RATE
SAME = main.SURFACE_SIMILAR


def say(ok: bool, text: str) -> int:
    print(("OK  " if ok else "NG  ") + text, flush=True)
    return 0 if ok else 1


def words(*items: tuple[float, str]) -> list[list]:
    """（始まり, 言葉）を 0.2 秒ずつの言葉にする"""
    return [[start, round(start + 0.2, 2), text] for start, text in items]


class Fake:
    provider = "cpu"

    def __init__(self, name: str, text: str | None) -> None:
        self.name = self.label = name
        self.text = text
        self.asked: list = []

    def run(self, audio, segments, hints, prompt) -> list[str]:
        self.asked.append(list(segments))
        if self.text is None:
            raise RuntimeError("作り物の失敗")
        return [self.text for _ in segments]


class FakeReader(Fake):
    """v1.5 の代わり。read は決めた言葉を返す（None なら失敗）"""

    def __init__(self, found: list | None, text: str = "区間ごとの文") -> None:
        super().__init__(haas15.NAME, text)
        self.found = found
        self.regions = None

    def read(self, audio, regions, clean=None) -> list:
        self.regions = regions
        if self.found is None:
            raise ValueError("作り物の失敗")
        return self.found


def check_windows() -> int:
    failed = 0
    rng = np.random.default_rng(3)
    audio = rng.normal(0, 0.1, 70 * RATE).astype(np.float32)
    for quiet in (20.0, 41.0):
        audio[int(quiet * RATE):int((quiet + 0.6) * RATE)] = 0
    got = haas15.windows(audio, RATE)
    sizes = [round(b - a, 2) for a, b in got]
    failed += say(got[0][0] == 0.0 and got[-1][1] == 70.0 and all(x[1] == y[0] for x, y in zip(got, got[1:]))
                  and all(haas15.WINDOW_MIN <= s <= haas15.WINDOW_MAX for s in sizes[:-1]) and sizes[-1] <= haas15.WINDOW_MAX,
                  f"窓: すき間なく、15〜28 秒に分ける（{sizes}）")
    failed += say(20.0 <= got[0][1] <= 20.6 and 41.0 <= got[1][1] <= 41.6, "窓: いちばん静かな所で切る")
    failed += say(haas15.windows(audio[:28 * RATE], RATE) == [(0.0, 28.0)] and haas15.windows(audio[:0], RATE) == [(0.0, 0.0)],
                  "窓: 28 秒までは切らない・空でも落ちない")
    return failed


def check_read() -> int:
    failed = 0
    engine = haas15.Haas15Engine.__new__(haas15.Haas15Engine)
    engine.rate, engine.lock = RATE, threading.Lock()
    seen: list = []
    cleaned: list = []

    def run_timed(_audio, spans, _hints, _prompt):
        seen.append(spans)
        return [("。あい", [[a + 0.8, a + 0.9, "。"], [a + 1, a + 1.2, "あ"], [a + 6, a + 6.2, "い"]]) for a, _ in spans]

    engine.run_timed = run_timed
    audio = np.random.default_rng(1).normal(0, 0.1, 80 * RATE).astype(np.float32)
    spans = haas15.windows(audio, RATE)
    start = spans[1][0]
    got = engine.read(audio, [(start + 0.5, start + 2.0)], lambda a, s: cleaned.append(s) or a)
    failed += say(seen == [[spans[1]]] and cleaned == [[spans[1]]],
                  f"読む: 声かもしれない所に掛かる窓だけを、窓ごとに音をそろえて読む（{len(spans)} つのうち 1 つ）")
    failed += say([w[2] for w in got] == ["あ"], "読む: 声かもしれない所から離れた言葉と、記号だけの言葉は捨てる")
    failed += say(engine.read(audio, []) == [] and len(seen) == 1, "読む: 声かもしれない所が無ければ読まない")
    engine.run_timed = lambda *_: [("あい", None)] * len(spans)
    try:
        engine.read(audio, [(0.0, 80.0)])
        raised = False
    except ValueError:
        raised = True
    failed += say(raised, "読む: 言葉の時刻が作れない窓があれば、まるごと読むのをやめる")
    return failed


def check_place() -> int:
    failed = 0
    segments = [(2.0, 4.0), (10.0, 12.0)]
    found = words((9.6, "え"), (2.1, "明日"), (1.7, "あの"), (2.5, "の"), (4.3, "予算"), (4.6, "です"), (7.0, "うん"), (10.2, "はい"))
    rows, left = haas15.place(found, segments)
    text = ["".join(w[2] for w in r["words"]) for r in rows]
    failed += say(text == ["あの明日の予算です", "えはい"] and [r["core"] for r in rows] == ["明日の", "はい"],
                  f"置く: 区間の外でも、すぐ続く言葉はその行に足す（{text}）")
    failed += say([[w[2] for w in run] for run in left] == [["うん"]], "置く: 離れた言葉は別にする")
    rows, left = haas15.place(words((5.0, "近い")), [(2.0, 4.0)])
    failed += say(rows[0]["words"] == [] and len(left) == 1, "置く: 区間に言葉が無ければ、近くても足さない（自分の行にする）")
    rows, _ = haas15.place(words((4.02, "端")), [(2.0, 4.0)])
    failed += say(rows[0]["core"] == "端", "置く: 言葉の真ん中が 0.15 秒までのはみ出しなら、その区間の言葉")
    long = words(*[(i * 0.5, "あ") for i in range(100)])
    _, left = haas15.place(long, [])
    failed += say(sum(len(run) for run in left) == 100 and all(run[-1][1] - run[0][0] <= haas15.LINE_MAX for run in left),
                  f"置く: 区間の外だけで続く長い話は 20 秒までの行に分ける（{len(left)} 行・言葉は減らない）")
    failed += say(haas15.place([], segments)[1] == [] and haas15.place([], []) == ([], []), "置く: 言葉も区間も無ければ空")
    lines = haas15.extras([words((7.0, "うん")), words((8.0, "あ")), words((9.0, "え。"))])
    failed += say(len(lines) == 1 and lines[0]["text"] == "うん" and lines[0]["extra"] is True and lines[0]["confidence"] == 0.4
                  and lines[0]["votes"] == {"haas15": "うん"} and main.words_fit(lines[0]["words"], "うん"),
                  "離れた言葉の行: extra の印・確からしさ 0.4。1 字だけの行は作らない")
    return failed


def check_lead() -> int:
    failed = 0
    said, other = "明日の予算の件で話す", "昨日は家で寝ていました"

    def lead(votes, core=said, more="", picked=None):
        row = {"core": core, "words": words((1.0, core), (3.0, more)) if more else words((1.0, core)) if core else []}
        return haas15.lead(picked, {**votes, "haas15": core}, row, main.similarity, SAME)

    both = lead({"haas": said, "whisper": said})
    one = lead({"haas": said, "whisper": other})
    none = lead({"haas": "", "whisper": ""})
    failed += say(both["text"] == said and both["confidence"] == 1.0 and both["alternatives"] == [], "ほかの 2 つと同じなら確か（1.0）")
    failed += say(0.5 <= one["confidence"] < 0.8 and one["alternatives"] == [other], f"片方だけ同じなら半分くらい（{one['confidence']}）・違う文は候補に残す")
    failed += say(none["text"] == said and none["confidence"] == 0.0, "ほかの 2 つが黙っていても、行は残す（確からしさは 0）")
    longer = lead({"haas": said, "whisper": said}, more="そのあとの長い話もここに続く")
    failed += say(longer["text"].startswith(said) and 0.4 < longer["confidence"] < 1.0,
                  f"区間の外から足した分は裏付けが無いので、そのぶん下げる（{longer['confidence']}）")
    old = {"text": other, "engine": "haas", "confidence": 1.0, "alternatives": []}
    failed += say(lead({"haas": other, "whisper": other}, core="", picked=old) == {**old, "confidence": 0.4}
                  and lead({}, core="", picked=None) is None and lead({}, core="", picked={**old, "confidence": 0.2})["confidence"] == 0.2,
                  "v1.5 が黙った行は、今までの文を残して 0.4 まで")
    failed += say(lead({})["confidence"] == 0.4, "ほかのモデルが無ければ 0.4")
    return failed


def check_ensemble() -> int:
    failed = 0
    audio = np.zeros(RATE * 14, np.float32)
    segments = [(2.0, 4.0), (10.0, 12.0)]
    found = words((2.1, "明日の予算の件"), (4.3, "です"), (7.0, "うんうん"))
    saved, logged = main.load_config, []
    said_log = main.log
    main.load_config, main.log = (lambda: {}), logged.append
    try:
        haas, whisper, reader = Fake("haas", "明日の予算の件"), Fake("whisper", "別の話"), FakeReader(found)
        stats: dict = {}
        drafts: list = []
        ensemble = main.Ensemble([haas, whisper, reader])
        lines = ensemble.transcribe(audio, segments, weights={"haas": 2.0}, stats=stats, whole=[(0.0, 14.0)],
                                    on_draft=lambda rows, names: drafts.append((rows, names)))
        failed += say(haas.asked == [segments] and whisper.asked == [segments] and reader.asked == [] and reader.regions == [(0.0, 14.0)],
                      "ほかのモデルには今の区間だけ・v1.5 には区切りをまるごと")
        failed += say([line["text"] for line in lines] == ["明日の予算の件です", "うんうん", lines[2]["text"]]
                      and [line.get("extra") for line in lines] == [None, True, None] and lines[2]["votes"]["haas15"] == "",
                      f"行は時間の順。v1.5 の文・声の判定の外の行・v1.5 が黙った行（{[line['start'] for line in lines]}）")
        failed += say(lines[0]["start"] == 2.0 and lines[0]["end"] == 4.5 and main.words_fit(lines[0]["words"], lines[0]["text"])
                      and lines[0]["votes"]["haas15"] == "明日の予算の件" and lines[2]["confidence"] <= 0.4,
                      "行の終わりは続いていた言葉までのびる・言葉ごとの時刻も合う")
        failed += say(stats["whole"] == {"lines": 1, "seconds": 0.2, "led": 1, "segments": 2} and stats["heard_lines"] == 2,
                      f"数だけを残す（{stats['whole']}）")
        failed += say(len(drafts) == 1 and drafts[0][1] == ["haas"] and len(drafts[0][0]) == 2, "下書きは今までどおり v1.0 だけ・区間の行だけ")
        plain = ensemble.transcribe(audio, segments, weights=None)
        failed += say(reader.asked == [segments] and len(plain) == 2 and "whole" not in (plain[0].get("votes") or {}),
                      "whole を渡さなければ、今までどおり区間ごとの 1 票")
        broken = FakeReader(None, "明日の予算の件")
        lines = main.Ensemble([haas, whisper, broken]).transcribe(audio, segments, whole=[(0.0, 14.0)])
        failed += say(broken.asked == [segments] and len(lines) == 2 and lines[0]["votes"]["haas15"] == "明日の予算の件"
                      and any("まるごと読めませんでした" in text for text in logged) and not any("作り物" in text for text in logged),
                      "まるごと読めなければ、区間ごとの 1 票に戻る（記録には種類だけ）")
        lines = main.Ensemble([haas, whisper]).transcribe(audio, segments, whole=[(0.0, 14.0)])
        failed += say(len(lines) == 2 and "haas15" not in lines[0]["votes"], "v1.5 が無ければ、whole を渡しても今までどおり")
        only = main.Ensemble([haas, whisper, FakeReader(words((7.0, "うんうん")))]).transcribe(audio, [], whole=[(6.0, 8.0)])
        failed += say([line["text"] for line in only] == ["うんうん"], "声の判定が 0 秒の区切りでも、v1.5 が聞いた言葉は行になる")
        failed += say(not any("予算" in text or "うんうん" in text for text in logged), "記録に文の中身を書かない")
    finally:
        main.load_config, main.log = saved, said_log
    return failed


def check_reply() -> int:
    failed = 0
    audio = np.zeros(RATE * 14, np.float32)
    saved = (main.load_config, main.log, main.find_loose, main.find_extra, main._vad_failed)
    logged: list[str] = []
    asked: list = []
    config: dict = {}
    main.load_config, main.log = (lambda: dict(config)), logged.append
    main.find_extra = lambda a, s, threads=1: [(5.0, 6.0)] if s else []

    def reply(union: bool, whole: bool, engines: list, loose):
        main.find_loose = lambda a, threads=1: asked.append(1) or loose
        asked.clear()
        got, _ = main.transcribe_reply(main.Ensemble(engines), audio, [(2.0, 4.0)], [], None, {}, False, union, "確かめ ",
                                       "job", time.time(), whole=whole)
        return got

    try:
        def models():
            return [Fake("haas", "明日の予算の件"), FakeReader(words((2.1, "明日の予算の件"), (9.0, "うんうん")))]

        engines = models()
        got = reply(True, True, engines, [(8.0, 10.0)])
        failed += say(engines[1].regions == [(2.0, 4.0), (5.0, 6.0), (8.0, 10.0)] and got["whole"]["lines"] == 1
                      and [line.get("extra") for line in got["lines"]] == [None, True, True],
                      "声かもしれない所に、今の区間と PC が足した区間も入れて読む・答えに数が付く")
        failed += say(any("まるごと読み: 声の判定の外で見つけた行 1" in text for text in logged)
                      and any("→ 1 行" in text and "聞き逃した" in text for text in logged), "記録には数だけ・前からある数え方は変えない")
        for title, switch, whole, loose, count in (("\"haas15_whole\": false", {"haas15_whole": False}, True, [(8.0, 10.0)], 0),
                                                   ("区切りの全部ではない頼み", {}, False, [(8.0, 10.0)], 0),
                                                   ("声の判定のモデルが使えない", {}, True, None, 1)):
            config.clear()
            config.update(switch)
            engines = models()
            got = reply(False, whole, engines, loose)
            failed += say(engines[1].regions is None and "whole" not in got and len(got["lines"]) == 1 and len(asked) == count,
                          f"{title}なら、今までどおり区間ごとの 1 票")
        config.clear()
        got = reply(False, True, [Fake("haas", "明日の予算の件")], [(8.0, 10.0)])
        failed += say("whole" not in got and asked == [], "v1.5 が無ければ、ゆるい声の判定もしない")
        main.find_loose = saved[2]
        main._vad_failed = time.time()
        failed += say("vad_loose" in main._extras or main.find_loose(audio) is None, "声の判定のモデルが使えなかったあと、しばらくは取りに行かない")
        failed += say(main.LooseVad.threshold == haas15.LOOSE < main.SileroVad.threshold == main.VAD_THRESHOLD
                      and main.EXTRA_KINDS["vad_loose"] is main.LooseVad, "ゆるい声の判定は、今の区間のしきい値を変えない")
    finally:
        main.load_config, main.log, main.find_loose, main.find_extra, main._vad_failed = saved
    return failed


def run_all() -> int:
    return check_windows() + check_read() + check_place() + check_lead() + check_ensemble() + check_reply()


if __name__ == "__main__":
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    sys.exit(1 if failed else 0)
