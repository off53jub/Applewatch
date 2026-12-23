"""LifeLog PC: Haas-ja v1.5 を多数決の 1 票に足す（2026-12-23 本人「つくる」。測った数は docs/haas15-vote.md）。

- モデルは v1.5 の公式の重みを公式の変換で ONNX の int8 にしたもの（約 690MB）。配られている ONNX は無いので、**取りに行かない**。
  手元のフォルダ（find）にファイルがそろっているときだけ使う。無ければ今までと同じ 2 つ（haas・whisper）のまま。
- sherpa-onnx では動かないので、onnxruntime と numpy だけで動かす（前処理 → 符号器 → 1 文字ずつの復号）。
- 使わないもの: 言葉の登録・フォーカスモード（本人の声だけ）。測ったら、この使い方では良くならなかった。
- **この票があるときは、票の重みを使わない**（use_weights）。今の重み（haas 2.0・whisper 0.62 など）は 2 つの多数決のために
  学んだもので、そのまま足すと良くなったと言えなかった。重みなしで足すと 33 本で 53.3 → 51.6%（PLAUD との食い違い）。
- 「2 つのモデルがそろったから確か」とみなす所（自動の材料・正解集の候補・短い返事の聞き直し）と、食い違いの理由・確かさ・数字の
  割れは、この票を入れずに今までと同じ 2 つで見る（without）。
- 止める: config.json の "haas15": false（起動し直すと効く）。
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

NAME = "haas15"
LABEL = "Haas-ja v1.5"
FILES = ("config.json", "vocab.json", "mel_filterbank.f32", "mel_window.f32", "encoder.onnx", "encoder_weights.bin",
         "decoder_step.onnx", "decoder_joint.onnx", "decoder.bin")
# %LOCALAPPDATA%\LifeLogPC\haas15 に無いときに見る所（聞き比べで変換したものの置き場。もう 1 つ写しを作らないため）
SHARED = Path(r"C:\LifelogASRAB\onnx\Haas-ja-v1.5-int8")
BYTE = re.compile(r"<0x([0-9A-F]{2})>")


def on(config: dict | None) -> bool:
    return (config or {}).get("haas15") is not False


def ready(folder: Path) -> bool:
    """ファイルがそろっていて、中身の形が分かるもの（format 1・16kHz・v1.5）か"""
    folder = Path(folder)
    try:
        if not all((folder / name).is_file() for name in FILES):
            return False
        info = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        return info.get("format") == 1 and info.get("model") == "Haas-ja-v1.5" and info.get("sample_rate") == 16000
    except (OSError, ValueError, AttributeError):
        return False


def find(home: Path, shared: Path | None = SHARED) -> Path | None:
    """使うモデルのフォルダ。無ければ None（shared に None を渡すと HOME の下だけを見る＝確かめのとき）"""
    for folder in (Path(home) / NAME, shared):
        if folder is not None and ready(folder):
            return Path(folder)
    return None


def use_weights(weights: dict[str, float] | None, voters) -> dict[str, float] | None:
    """多数決に渡す重み。v1.5 の票があるときは、どの票も同じ重さにする（None）"""
    return None if NAME in voters else weights


def without(votes):
    """v1.5 を除いた票。「モデルがそろった・割れた」を裏付けや問いに使う所は、これを通して今までと同じ 2 つで見る。
    v1.0 と v1.5 は兄弟で間違いも似るので、そろっても別々の 2 つが裏付けたことにはならない。割れた行の問いも増やさない"""
    return {k: v for k, v in votes.items() if k != NAME} if isinstance(votes, dict) else votes


class Model:
    """v1.5 を動かす。1 つの区間は 30 秒まで（家の PC の区間は 20 秒まで）。"""

    def __init__(self, folder: Path, threads: int) -> None:
        import numpy as np
        import onnxruntime as ort

        folder = Path(folder)
        self.info = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        mel = self.mel_info = self.info["mel"]
        self.n_fft, self.hop = mel["n_fft"], mel["hop"]
        self.bank = np.fromfile(folder / "mel_filterbank.f32", np.float32).reshape(mel["n_mels"], self.n_fft // 2 + 1)
        window = np.fromfile(folder / "mel_window.f32", np.float32)
        left = (self.n_fft - len(window)) // 2
        self.window = np.pad(window, (left, self.n_fft - len(window) - left))
        self.vocab = json.loads((folder / "vocab.json").read_text(encoding="utf-8"))
        self.frame = self.hop * self.info["subsampling"] / self.info["sample_rate"]  # 符号器の 1 こまの秒（0.08）
        self.mode = np.array([self.info["modes"].index("verbatim")], np.int32)

        def session(name: str, count: int):
            options = ort.SessionOptions()
            options.intra_op_num_threads = count
            options.inter_op_num_threads = 1
            return ort.InferenceSession(str(folder / name), options, providers=["CPUExecutionProvider"])

        self.encoder = session("encoder.onnx", max(1, threads))
        self.step = session("decoder_step.onnx", 1)
        self.joint = session("decoder_joint.onnx", 1)

    def mel(self, audio):
        """NeMo の前処理と同じ形（前強調 → 窓 → パワー → メル → log → 高さごとに平均 0・分散 1）"""
        import numpy as np

        frames = len(audio) // self.hop
        audio = np.concatenate([audio[:1], audio[1:] - self.mel_info["preemph"] * audio[:-1]])
        audio = np.pad(audio, self.n_fft // 2)
        index = np.arange(self.n_fft)[None] + self.hop * np.arange(frames)[:, None]
        power = np.abs(np.fft.rfft(audio[index] * self.window, axis=1)) ** 2
        out = np.log(power.astype(np.float32) @ self.bank.T + self.mel_info["log_guard"]).T
        mean = out.mean(axis=1, keepdims=True)
        spread = out.std(axis=1, ddof=1, keepdims=True) + self.mel_info["std_eps"]
        return ((out - mean) / spread).astype(np.float32)

    def tokens(self, audio) -> list[tuple[int, int, int]]:
        """[(字の番号, 始まりのこま, 長さのこま), …]"""
        import numpy as np

        if len(audio) < 2 * self.hop:
            return []
        encoded, count = self.encoder.run(None, {
            "mel": self.mel(audio)[None],
            "speaker_embedding": np.zeros((1, self.info["speaker_embedding_dim"]), np.float32),
            "speaker_weight": np.zeros(1, np.float32)})
        blank = self.info["blank_id"]
        state = np.zeros((1, self.info["state_size"]), np.float32)
        label, out, at, here = blank, [], 0, 0
        projected = following = None
        while at < int(count[0]):
            now = encoded[:, at]
            if projected is None:
                projected, following, token, skip, _ = self.step.run(None, {
                    "label": np.array([label], np.int32), "decoder_state": state, "mode": self.mode,
                    "encoded_projected": now})
            else:
                token, skip, _ = self.joint.run(None, {"encoded_projected": now, "decoder_projected": projected})
            token, skip = int(token[0]), int(skip[0])
            if token == blank:
                at, here = at + max(1, skip), 0
                continue
            out.append((token, at, skip))
            label, state, projected = token, following, None
            here = here + 1 if skip == 0 else 0
            if here >= self.info["max_symbols"]:  # 同じ所で書き続けないように
                skip, here = 1, 0
            at += skip
        return out

    def pieces(self, tokens: list[tuple[int, int, int]]) -> list[tuple[str, float, float]]:
        """[(字, 始まりの秒, 長さの秒), …]。1 字を何バイトかに分けた字の番号は、まとめて 1 つにする"""
        out: list[tuple[str, float, float]] = []
        raw, first = b"", 0

        def flush(end: int) -> None:
            nonlocal raw
            text = raw.decode("utf-8", "ignore")
            if text:
                out.append((text, first * self.frame, max(0, end - first) * self.frame))
            raw = b""

        for token, at, skip in tokens:
            text = self.vocab[token]
            byte = BYTE.fullmatch(text)
            if byte:
                if not raw:
                    first = at
                raw += bytes([int(byte[1], 16)])
                continue
            flush(at)
            out.append((text, at * self.frame, skip * self.frame))
        if tokens:
            flush(tokens[-1][1] + tokens[-1][2])
        return out

    def __call__(self, audio) -> tuple[str, list[tuple[str, float, float]]]:
        pieces = self.pieces(self.tokens(audio))
        return "".join(p[0] for p in pieces).replace("▁", " ").strip(), pieces


class Haas15Engine:
    """Ensemble に入れる形。Engine（sherpa-onnx）の子にはしない（雑音を除いた音で 2 回目を聞く票は測っていないので足さない）"""

    name = NAME
    label = LABEL
    provider = "cpu"

    def __init__(self, folder: Path, threads: int, rate: int, timed=None) -> None:
        """timed(字の並び, 時刻, 長さ, 区間の始まり, 区間の終わり, 文) は言葉ごとの時刻を作る口（無ければ付けない）"""
        self.model = Model(folder, threads)
        self.rate = rate
        self.timed = timed
        self.lock = threading.Lock()

    def run(self, audio, segments, hints, prompt) -> list[str]:
        return [text for text, _ in self.run_timed(audio, segments, hints, prompt)]

    def run_timed(self, audio, segments, hints, prompt) -> list[tuple[str, list | None]]:
        out: list[tuple[str, list | None]] = []
        with self.lock:
            for start, end in segments:
                a, b = max(0, int(start * self.rate)), min(len(audio), int(end * self.rate))
                if b - a < int(0.3 * self.rate):
                    out.append(("", None))
                    continue
                text, pieces = self.model(audio[a:b])
                words = None
                if text and self.timed is not None:
                    try:
                        words = self.timed([p[0] for p in pieces], [p[1] for p in pieces], [p[2] for p in pieces],
                                           a / self.rate, b / self.rate, text)
                    except Exception:  # noqa: BLE001 — 時刻が作れなくても文は使う
                        words = None
                out.append((text, words))
        return out
