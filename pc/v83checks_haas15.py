"""2026-12-23 本人「つくる」: Haas-ja v1.5 を多数決の 1 票に足す（haas15.py）。

    python pc/v83checks_haas15.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・モデル・録音は使わない（一時のフォルダ・作り物のモデル）。確かめること:
- モデルのファイルがそろっていないと使わない・"haas15": false で足さない・確かめのときは本物の置き場を見に行かない
- v1.5 の票があるときは、どの票も同じ重さ。無いとき・v1.5 が落ちたときは、今までどおり重みを使う
- 「モデルがそろった・割れた」を裏付けや問いに使う所は、v1.5 を入れずに今までと同じ 2 つで見る
- 復号: 空きを飛ばす・同じ所で書き続けない・バイトに分かれた字をまとめる・字の時刻が出る
"""

from __future__ import annotations

import json
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import haas15  # noqa: E402
import lifelog_pc as main  # noqa: E402

SEGMENTS = [(0.0, 2.0)]
AUDIO = np.zeros(main.RATE * 2, np.float32)


def say(ok: bool, text: str) -> int:
    print(("OK  " if ok else "NG  ") + text, flush=True)
    return 0 if ok else 1


class Fake:
    provider = "cpu"

    def __init__(self, name: str, text: str | None) -> None:
        self.name = self.label = name
        self.text = text

    def run(self, audio, segments, hints, prompt) -> list[str]:
        if self.text is None:
            raise RuntimeError("作り物の失敗")
        return [self.text for _ in segments]


def check_find() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        model = home / haas15.NAME
        failed += say(haas15.find(home, None) is None, "モデルが手元に無ければ使わない")
        model.mkdir()
        for name in haas15.FILES:
            (model / name).write_bytes(b"x")
        failed += say(haas15.find(home, None) is None, "config.json が読めなければ使わない（落ちない）")
        info = {"format": 1, "model": "Haas-ja-v1.5", "sample_rate": 16000}
        (model / "config.json").write_text(json.dumps(info), encoding="utf-8")
        failed += say(haas15.find(home, None) == model and haas15.find(home / "x", model) == model,
                      "ファイルがそろっていれば使う（HOME の下が先・無ければもう 1 つの置き場）")
        (model / "encoder_weights.bin").unlink()
        failed += say(haas15.find(home, None) is None, "重みのファイルが欠けていれば使わない")
        saved, was = main.HOME, haas15.SHARED
        asked: list = []
        find = haas15.find
        try:
            main.HOME = home / "check"
            haas15.find = lambda h, shared=None: asked.append(shared)
            got = main.load_haas15(1)
        finally:
            main.HOME, haas15.SHARED, haas15.find = saved, was, find
        failed += say(got is None and asked == [None], "HOME を替えた確かめのときは、本物のモデルの置き場を見に行かない")
    failed += say(haas15.on({}) and haas15.on(None) and not haas15.on({"haas15": False}), "\"haas15\": false で足さない")
    return failed


def check_weights() -> int:
    failed = 0
    weights = {"haas": 2.0, "whisper": 0.62}
    failed += say(haas15.use_weights(weights, ["haas", "whisper"]) == weights
                  and haas15.use_weights(weights, ["haas", "whisper", "haas15"]) is None,
                  "v1.5 の票があるときだけ、重みを使わない")
    haas, other = "明日の予算の件で中田さんと話す", "明日の洋服の件で田中さんと話す"
    saved = main.load_config
    main.load_config = lambda: {}
    given: list = []
    vote = main.vote
    try:
        def watch(hypotheses, w=None, sims=None):
            given.append((sorted(hypotheses), w))
            return vote(hypotheses, w, sims)

        main.vote = watch
        two = main.Ensemble([Fake("haas", haas), Fake("whisper", other)])
        two.transcribe(AUDIO, SEGMENTS, weights=weights)
        three = main.Ensemble([Fake("haas", haas), Fake("whisper", other), Fake(haas15.NAME, other)])
        lines = three.transcribe(AUDIO, SEGMENTS, weights=weights)
        broken = main.Ensemble([Fake("haas", haas), Fake("whisper", other), Fake(haas15.NAME, None)])
        still = broken.transcribe(AUDIO, SEGMENTS, weights=weights)
    finally:
        main.vote, main.load_config = vote, saved
    failed += say(given[0] == (["haas", "whisper"], weights) and given[1] == (["haas", "haas15", "whisper"], None),
                  "2 つの多数決は今までどおり重みつき・v1.5 が入ると重みなし")
    failed += say(lines[0]["text"] == other and sorted(lines[0]["votes"]) == ["haas", "haas15", "whisper"],
                  "ほかの 2 つが同じなら、重い haas ではなくそちらを選ぶ・票に v1.5 の文が残る")
    failed += say(len(still) == 1 and given[2] == (["haas", "whisper"], weights),
                  "v1.5 が落ちても、残りの 2 つで今までどおり（重みつき）")
    failed += say(not issubclass(haas15.Haas15Engine, main.Engine),
                  "雑音を除いた音の 2 回目の票（_e）は v1.5 には足さない")
    return failed


def check_without() -> int:
    import r1215short
    import records
    import s22text
    import s26pnight

    failed = 0
    same = "今日は駅の前で会いましょう"
    votes = {"haas": same, "whisper": "昨日は家の中で寝ていました", "haas15": same}
    line = {"text": same, "votes": votes, "confidence": 0.9}
    old = {**line, "votes": {k: v for k, v in votes.items() if k != "haas15"}}
    failed += say(s26pnight.agreed(votes) is None and r1215short.agreed_short({"haas": "はい", "whisper": "", "haas15": "はい"})[0] is None,
                  "Haas どうしがそろっても、正解集の候補・短い返事の裏付けにはしない")
    failed += say(main.agreeing_line({"text": same, "votes": dict.fromkeys(votes, same)}) is None,
                  "3 つがそろっても、自動の材料は今までどおり足さない（2 つのモデルと数える）")
    failed += say(s22text.line_conf(line) == s22text.line_conf(old)
                  and records.doubt_reasons(line, 0.5) == records.doubt_reasons(old, 0.5),
                  "行の確かさ・聞いて直す理由は、v1.5 の票で変わらない")
    split = {"haas": "三時に集合", "whisper": "三時に集合", "haas15": "四時に集合"}
    failed += say(s22text.number_split(split) is None and haas15.without(None) is None and "haas15" in split,
                  "v1.5 だけが違う数字を書いても、問いは増やさない・元の票は変えない")
    return failed


def fake_model(plan: list[tuple[int, int]], frames: int) -> haas15.Model:
    """plan は聞かれた順に返す (字の番号, 進めるこま)。終わったら空きを返す"""
    model = haas15.Model.__new__(haas15.Model)
    model.info = {"blank_id": 4, "state_size": 2, "max_symbols": 3, "speaker_embedding_dim": 2}
    model.hop, model.frame, model.mode = 160, 0.08, np.zeros(1, np.int32)
    model.vocab = ["▁明", "日", "<0xE9>", "<0xBD>", "", "<0x8B>"]
    model.mel = lambda audio: np.zeros((2, 3), np.float32)
    left = list(plan)
    calls = {"step": 0, "joint": 0}

    def answer(kind: str):
        def run(_names, _inputs):
            calls[kind] += 1
            token, skip = left.pop(0) if left else (4, 1)
            pair = (np.array([token]), np.array([skip]), None)
            state = np.zeros((1, 2), np.float32)
            return (state, state, *pair) if kind == "step" else pair
        return types.SimpleNamespace(run=run)

    model.encoder = types.SimpleNamespace(run=lambda *_: (np.zeros((1, frames, 2), np.float32), np.array([frames])))
    model.step, model.joint = answer("step"), answer("joint")
    model.calls = calls
    return model


def check_decode() -> int:
    failed = 0
    audio = np.zeros(main.RATE, np.float32)
    model = fake_model([(4, 2), (0, 1), (1, 2), (4, 1), (2, 0), (3, 0), (5, 1)], 12)
    text, pieces = model(audio)
    failed += say(text == "明日齋" and [p[0] for p in pieces] == ["▁明", "日", "齋"],
                  f"復号: 空きを飛ばして字をつなぐ・3 バイトに分かれた字は 1 つに（{len(pieces)} 字）")
    failed += say([round(p[1], 2) for p in pieces] == [0.16, 0.24, 0.48] and model.calls["joint"] > 0,
                  "復号: 字の時刻が出る・空きのあとは復号の状態を作り直さない")
    stuck = fake_model([(1, 0)] * 50, 3)
    failed += say(len(stuck.tokens(audio)) == 9, "復号: 同じ所では決めた数（3）まで書いたら先へ進む")
    failed += say(stuck(np.zeros(100, np.float32)) == ("", []), "復号: 短すぎる音は空")
    engine = haas15.Haas15Engine.__new__(haas15.Haas15Engine)
    engine.model = fake_model([(0, 1), (1, 1)], 6)
    engine.rate, engine.lock = main.RATE, __import__("threading").Lock()
    engine.timed = lambda k, s, n, a, b, t: main.group_words(main.token_pieces(k, s, n, a, b), t)
    got = engine.run_timed(AUDIO, [(0.0, 0.1), (1.0, 2.0)], [], None)
    failed += say(got[0] == ("", None) and got[1][0] == "明日" and main.words_fit(got[1][1], "明日") and got[1][1][0][0] >= 1.0,
                  "区間: 0.3 秒より短ければ空・言葉ごとの時刻は音声の頭からの秒")
    return failed


def run_all() -> int:
    return check_find() + check_weights() + check_without() + check_decode()


if __name__ == "__main__":
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    sys.exit(1 if failed else 0)
