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

区切りをまるごと読む（2026-12-23 本人「すすめる」。測った数は docs/read-whole.md）:
- 今までは、声の判定（Silero VAD・しきい値 0.5）が「声」とした区間だけを文字にしていた。小さい声はここで落ち、モデルに届かなかった。
- v1.5 には区切りをまるごと（15〜28 秒の、いちばん静かな所で切った窓で）読ませる（read）。声の無い所に書いた言葉は、ゆるい判定
  （しきい値 LOOSE）の区間から離れていれば捨てる。言葉は時刻で今の区間へ入れ、区間の外の言葉は足す（place）。
- 行の文は v1.5 のものにする（lead）。確からしさは、ほかのモデルのうち読みの近いものの割合。v1.5 が何も書かなかった行は今までの
  多数決の文を残すが、確からしさは WEAK まで。区間の外だけで見つけた行（extras）も WEAK で、"extra": true が付く。
- 使うのは、後で受け取る文字起こしと vad=union の /transcribe だけ。止める: config.json の "haas15_whole": false（次の区切りから
  前と同じ、区間ごとの 1 票に戻る）。

判定から離れた言葉も、自信があれば残す（2026-12-24。測った数は docs/read-whole.md）:
- ゆるい判定（LOOSE）は、本物の小さい声の言葉まで捨てていた。いちばんゆるい判定（FAINT）の声が少しでもある区切りは全部の窓を
  読み、判定から離れた言葉は、続き（JOIN より短い間）ごとに、モデルの自信が SURE 以上で SURE_CHARS 字以上なら残す（sure_runs）。
- 止める: config.json の "haas15_sure": false（次の区切りから、離れた言葉は全部捨てる形に戻る）。
"""

from __future__ import annotations

import bisect
import json
import math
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

WINDOW_MIN, WINDOW_MAX = 15.0, 28.0   # 窓の長さ（秒）。この間の、いちばん静かな所で切る
QUIET = 0.05        # 静かな所を探す細かさ（秒）
LOOSE = 0.35        # ゆるい声の判定のしきい値（今の区間は 0.5）
NEAR = 0.3          # ゆるい判定の区間から、これだけ離れた言葉までは残す
EDGE = 0.15         # 言葉の真ん中が、これだけ区間からはみ出しても、その区間の言葉とみなす
JOIN = 0.6          # 言葉の間がこれより短ければ、続けて話しているとみなす
LINE_MAX = 20.0     # 区間の外だけで作る行の長さの上限（今の区間の上限と同じ）
LINE_CHARS = 2      # 区間の外だけの行は、字（記号を除く）がこれより少なければ作らない
FAINT = 0.2         # この判定の声が少しも無い区切りは、判定から離れた所を読まない（寝ている間の仕事を増やさない）
SURE = 0.86         # 判定から離れた言葉の続きを残す、モデルの自信（字ごとの確率を掛けた平均）の下限
SURE_CHARS = 4      # 同じく、字（記号を除く）の数の下限
WEAK = 0.4          # ほかのモデルの裏付けが無い文の確からしさ（1 つのモデルだけが書いた行と同じ）


def on(config: dict | None) -> bool:
    return (config or {}).get("haas15") is not False


def whole_on(config: dict | None) -> bool:
    """区切りをまるごと読むか（"haas15_whole": false で、区間ごとの 1 票に戻す）"""
    return (config or {}).get("haas15_whole") is not False


def sure_on(config: dict | None) -> bool:
    """判定から離れた言葉も、自信があれば残すか（"haas15_sure": false で、全部捨てる形に戻す）"""
    return (config or {}).get("haas15_sure") is not False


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


# MARK: - 区切りをまるごと読む


def windows(audio, rate: int) -> list[tuple[float, float]]:
    """区切りを WINDOW_MIN〜WINDOW_MAX 秒の窓に分ける。その間の、いちばん静かな所（0.3 秒ならし）で切る"""
    import numpy as np

    total, step = len(audio) / rate, int(QUIET * rate)
    out: list[tuple[float, float]] = []
    start = 0.0
    if total > WINDOW_MAX:
        count = len(audio) // step
        frames = np.asarray(audio[:count * step], np.float32).reshape(count, step)
        loud = np.convolve(np.sqrt((frames ** 2).mean(axis=1)), np.ones(6) / 6, "same")
        while total - start > WINDOW_MAX:
            a, b = int((start + WINDOW_MIN) / QUIET), int((start + WINDOW_MAX) / QUIET)
            cut = (a + int(np.argmin(loud[a:b]))) * QUIET
            out.append((start, cut))
            start = cut
    return out + [(start, total)]


def _text(words: list) -> str:
    return "".join(w[2] for w in words)


def place(words: list, segments: list[tuple[float, float]]) -> tuple[list[dict], list[list]]:
    """まるごと読んだ言葉（[始まり, 終わり, 言葉]）を、今の区間へ入れる。

    返すもの: (区間ごとの {"core": 区間の中の言葉の文, "words": 行にする言葉}, 離れた所の言葉のまとまり)。
    区間の外の言葉は、前後の区間の言葉か区間の端からすぐ続いていればその区間の行に足し（言い始め・言い終わりを声の判定が
    切っていることが多い）、離れていれば別のまとまりにする。"""
    order = sorted(words, key=lambda w: (w[0], w[1]))
    rows = [{"core": "", "words": []} for _ in segments]
    left: list[list] = []

    def home(word) -> int | None:
        middle = (word[0] + word[1]) / 2
        return next((i for i, (a, b) in enumerate(segments) if a - EDGE <= middle <= b + EDGE), None)

    where = [home(w) for w in order]

    def follows(i: int) -> bool:
        """order[i] は、その前の言葉から続けて話しているか"""
        return 0 < i < len(order) and order[i][0] - order[i - 1][1] < JOIN

    i = 0
    while i < len(order):
        if where[i] is not None:
            rows[where[i]]["core"] += order[i][2]
            rows[where[i]]["words"].append(order[i])
            i += 1
            continue
        j = i + 1
        while j < len(order) and where[j] is None and follows(j) and order[j][1] - order[i][0] <= LINE_MAX:
            j += 1
        target = None
        if i and where[i - 1] is not None and (follows(i) or order[i][0] - segments[where[i - 1]][1] < JOIN):
            target = where[i - 1]
        elif j < len(order) and where[j] is not None and (follows(j) or segments[where[j]][0] - order[j - 1][1] < JOIN):
            target = where[j]
        if target is None:
            left.append(order[i:j])
        else:
            rows[target]["words"] += order[i:j]
        i = j
    for row in rows:
        row["words"].sort(key=lambda w: (w[0], w[1]))
    return rows, left


def lead(picked: dict | None, votes: dict[str, str], row: dict, similarity, same: float) -> dict | None:
    """区間の行の文を、まるごと読んだ v1.5 の文にする（picked は今までの多数決の答え）。

    確からしさは多数決と同じ数え方（ほかのモデルのうち、読みがほぼ同じものは 1・違うものは近さの半分）。区間の外から足した言葉の分は
    裏付けが無いので WEAK まで。v1.5 が何も書かなかった所は、今までの文を残して WEAK までにする"""
    if not row["core"]:
        if picked is None:
            return None
        known = picked.get("confidence")
        return {**picked, "confidence": WEAK if known is None else min(known, WEAK)}
    text = _text(row["words"])
    others = [str(v or "").strip() for k, v in votes.items() if k != NAME]
    near = [similarity(row["core"], v) if v else 0.0 for v in others]
    sure = sum(1.0 if s >= same else s * 0.5 for s in near) / len(near) if near else WEAK
    added = len(text) - len(row["core"])
    if added > 0:
        sure = (sure * len(row["core"]) + min(sure, WEAK) * added) / len(text)
    alternatives: list[str] = []
    for other, close in zip(others, near):
        if other and close < same and other not in alternatives:
            alternatives.append(other)
    return {"text": text, "engine": NAME, "confidence": round(sure, 2), "alternatives": alternatives,
            "words": row["words"]}


def sure_runs(words: list, scores: list[tuple[float, float]]) -> list:
    """声の判定から離れた言葉のうち、残すもの。words は時刻の順、scores は [(字の秒, 確率の対数), …]（時刻の順）。

    続けて話した言葉（間が JOIN より短い）をまとめて見て、モデルの自信が SURE 以上で SURE_CHARS 字以上のものだけを返す。
    自信が分からないものは残さない"""
    runs: list[list] = []
    for word in words:
        if runs and word[0] - runs[-1][-1][1] < JOIN:
            runs[-1].append(word)
        else:
            runs.append([word])
    times = [t for t, _ in scores]
    out: list = []
    for run in runs:
        found = [p for _, p in scores[bisect.bisect_left(times, run[0][0] - 0.05):bisect.bisect_right(times, run[-1][1] + 0.05)]]
        if found and sum(ch.isalnum() for ch in _text(run)) >= SURE_CHARS and sum(found) / len(found) >= math.log(SURE):
            out += run
    return out


def away(start: float, end: float, regions: list[tuple[float, float]]) -> bool:
    """声の判定の区間から離れているか"""
    return not any(a - NEAR <= end and start <= b + NEAR for a, b in regions)


def _log_prob(logits, token: int) -> float:
    """選んだ字の確率の対数"""
    import numpy as np

    row = np.asarray(logits[0], np.float64)
    row = row - row.max()
    return float(row[token] - np.log(np.exp(row).sum()))


def extras(left: list[list]) -> list[dict]:
    """離れた所の言葉のまとまりを行にする（v1.5 だけが聞いた。"extra": true）"""
    out = []
    for words in left:
        text = _text(words)
        if sum(ch.isalnum() for ch in text) < LINE_CHARS:
            continue
        out.append({"start": round(words[0][0], 2), "end": round(max(words[-1][1], words[0][0] + 0.1), 2), "text": text,
                    "words": words, "confidence": WEAK, "votes": {NAME: text}, "extra": True})
    return out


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

    def tokens(self, audio, scores: list | None = None) -> list[tuple[int, int, int]]:
        """[(字の番号, 始まりのこま, 長さのこま), …]。scores を渡すと、字ごとの (秒, 確率の対数) を足す"""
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
                projected, following, token, skip, logits = self.step.run(None, {
                    "label": np.array([label], np.int32), "decoder_state": state, "mode": self.mode,
                    "encoded_projected": now})
            else:
                token, skip, logits = self.joint.run(None, {"encoded_projected": now, "decoder_projected": projected})
            token, skip = int(token[0]), int(skip[0])
            if token == blank:
                at, here = at + max(1, skip), 0
                continue
            out.append((token, at, skip))
            if scores is not None:
                scores.append((at * self.frame, _log_prob(logits, token)))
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

    def __call__(self, audio, scores: list | None = None) -> tuple[str, list[tuple[str, float, float]]]:
        pieces = self.pieces(self.tokens(audio, scores))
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

    def run_timed(self, audio, segments, hints, prompt, scores: list | None = None) -> list[tuple[str, list | None]]:
        """scores を渡すと、字ごとの (音声の頭からの秒, 確率の対数) を足す"""
        out: list[tuple[str, list | None]] = []
        with self.lock:
            for start, end in segments:
                a, b = max(0, int(start * self.rate)), min(len(audio), int(end * self.rate))
                if b - a < int(0.3 * self.rate):
                    out.append(("", None))
                    continue
                heard: list | None = None if scores is None else []
                text, pieces = self.model(audio[a:b], heard)
                if scores is not None:
                    scores += [(a / self.rate + at, p) for at, p in heard]
                words = None
                if text and self.timed is not None:
                    try:
                        words = self.timed([p[0] for p in pieces], [p[1] for p in pieces], [p[2] for p in pieces],
                                           a / self.rate, b / self.rate, text)
                    except Exception:  # noqa: BLE001 — 時刻が作れなくても文は使う
                        words = None
                out.append((text, words))
        return out

    def read(self, audio, regions: list[tuple[float, float]], clean=None, faint: bool = False) -> list[list]:
        """区切りをまるごと読んだ言葉 [[始まり, 終わり, 言葉], …]（秒は音声の頭から）。

        regions は声かもしれない所（ゆるい判定の区間と、今の区間）。ここに掛からない窓は読まず、ここから離れた言葉は捨てる。
        faint なら全部の窓を読み、regions から離れた言葉も、モデルの自信があれば残す（sure_runs）。
        clean(音声, 窓) は聞く前に音をそろえる口。言葉の時刻が作れない窓があれば ValueError（区間ごとの読み方に戻してもらう）"""
        spans = [w for w in windows(audio, self.rate) if faint or not away(*w, regions)]
        if not spans:
            return []
        if clean is not None:
            audio = clean(audio, spans)
        out: list[list] = []
        far: list[list] = []
        scores: list[tuple[float, float]] = []
        for text, words in self.run_timed(audio, spans, [], None, scores if faint else None):
            if text and not words:
                raise ValueError("言葉の時刻がありません")
            for word in words or []:
                middle = (word[0] + word[1]) / 2
                if any(ch.isalnum() for ch in word[2]):  # 記号だけの言葉は行の文にしない
                    (far if away(middle, middle, regions) else out).append(word)
        return out + sure_runs(far, scores) if faint else out
