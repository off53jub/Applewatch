"""Whisper に、捨てるための窓を読ませていないか（lifelog_pc.WhisperEngine.run_timed・first_window。2026-12-26）

    python pc/v89checks_onewindow.py       （v37checks_s37v.py の最後にも呼ばれる）

本物のモデル・音は使わない（作り物の返事だけ）。
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lifelog_pc as main  # noqa: E402
from v6checks import say  # noqa: E402


def piece(text: str, seek: int = 0, quiet: float = 0.1, sure: float = -0.3):
    word = SimpleNamespace(start=0.1, end=0.5, word=text)
    return SimpleNamespace(text=text, seek=seek, no_speech_prob=quiet, avg_logprob=sure, words=[word])


class FakeModel:
    """区間ごとに決めた返事を、頼まれた分だけ 1 つずつ返す（読んだ窓の数を数える）"""

    def __init__(self, replies: list[list]) -> None:
        self.replies, self.read = list(replies), 0

    def transcribe(self, audio, **options):
        self.options = options

        def pieces(row):
            for p in row:
                self.read += 1
                yield p
        return pieces(self.replies.pop(0)), None


def engine(replies: list[list]):
    made = main.WhisperEngine.__new__(main.WhisperEngine)
    made.model, made.lock, made.gpu_lock, made.label = FakeModel(replies), threading.Lock(), None, "見本"
    return made


def run_all() -> int:
    failed = 0
    audio = np.zeros(80 * main.RATE, dtype=np.float32)
    spans = [(0.0, 2.0), (3.0, 5.0), (6.0, 8.0), (9.0, 11.0), (12.0, 14.0)]
    made = engine([[piece("見本の文です"), piece("ご視聴ありがとうございました", 86)],       # 2 つ目の窓は捨てるだけ
                   [piece("二つ目", 40)],                                                    # 1 つ目の窓が無音だった
                   [piece("雑音の文", 0, 0.9, -1.5), piece("次の窓", 50)],                    # 無音らしく自信も低い
                   [piece("ご視聴ありがとうございました"), piece("次の窓", 50)],              # 決まり文句
                   []])
    got = [text for text, _ in made.run_timed(audio, spans, [], None)]
    failed += say(got == ["見本の文です", "", "", "", ""], "使う文は前と同じ（最初の窓の文だけ・無音と決まり文句は捨てる）")
    failed += say(made.model.read == 4, f"捨てるための窓は読まない（読んだ窓 {made.model.read}。前は 7）")
    failed += say(made.model.options.get("without_timestamps") is True, "1 つの窓から文が 1 つだけ出る読み方で頼んでいる")
    keep = main.WORD_TIMES
    main.WORD_TIMES = False
    try:
        plain = engine([[piece("前半"), piece("後半", 3000)]])
        failed += say(plain.run_timed(audio, [(0.0, 40.0)], [], None)[0][0] == "前半後半", "言葉の時刻を付けない読み方は、前と同じ（続きの窓も読む）")
    finally:
        main.WORD_TIMES = keep
    failed += say(main.first_window(iter(())) == [], "何も返らないときは空")
    return failed


if __name__ == "__main__":
    n = run_all()
    print("すべて OK" if n == 0 else f"NG {n}")
    sys.exit(1 if n else 0)
