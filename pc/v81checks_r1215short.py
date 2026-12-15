"""2026-12-15 外部レビュー（2026-12-14）の後半（中身は r1215short.py・s26pc.py の _short_replies）: 行になっていない短い返事を夜に聞き直す。

    python pc/v81checks_r1215short.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・モデル・記録は使わない（一時のフォルダ・作り物の音声・作り物のモデルの票・作り物の記録）。確かめること:
- 2 つのモデルがそろった短い返事は残す（short_reply: true・source の印つき）。食い違い・Whisper の仲間どうしだけ・
  雑音を除いた票どうし・そろった組が 2 つ・決まり文句・言いよどみだけ・長い文は残さない
- 寝ているあいだ（前後に「自分」の行が無い）・テレビなどの印（会話・行・音の印・/media-marks の印）・PC の再生中・
  周りの小さい声（遠い声の決まり）は、文字にする前に外す（モデルを呼ばない）
- もう記録に行がある区間は選ばない。声が 3 秒以上の区切り・声が 0 秒の区切りは開かない
- 1 晩の上限（NIGHT_MAX）で止め、残りは次の夜。同じ区間は二度聞かない。新しい区切りが待っていれば譲る
- GET /short-replies の形・"short_recheck": false で止まる・s26 の夜の段から呼べる
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import jobqueue  # noqa: E402
import r1215short  # noqa: E402

RATE = 16000
TODAY = datetime.date(2026, 12, 15)
DAY = "2026-12-14"


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


# MARK: - 作り物


def epoch(name: str) -> float:
    return datetime.datetime.strptime(name[:15], "%Y%m%d-%H%M%S").timestamp()


def audio_with(seconds: float, spans: list[tuple[float, float, float]]) -> np.ndarray:
    """長さ seconds 秒・spans の (始まり, 終わり, 大きさ) だけ音がある作り物の音声"""
    a = np.zeros(int(seconds * RATE), dtype=np.float32)
    for s, e, amp in spans:
        a[int(s * RATE):int(e * RATE)] = amp
    return a


def load_audio(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype=np.float32).copy()


def find_voice(audio: np.ndarray) -> list[tuple[float, float]]:
    """音のある所（作り物の VAD）"""
    loud = np.abs(audio) > 1e-4
    out, start = [], None
    for i in range(0, len(audio), 160):
        on = bool(loud[i])
        if on and start is None:
            start = i / RATE
        if not on and start is not None:
            out.append((round(start, 2), round(i / RATE, 2)))
            start = None
    if start is not None:
        out.append((round(start, 2), round(len(audio) / RATE, 2)))
    return out


def job_base(home: Path, name: str) -> Path:
    """jobqueue.JobQueue.base と同じ置き場所（JobQueue を作ると読み込みで片付けが走るので、作らずに同じ関数を呼ぶ）"""
    return jobqueue.JobQueue.base(SimpleNamespace(folder=home / "jobs"), name)  # type: ignore[arg-type]


def add_job(home: Path, name: str, audio: np.ndarray, voiced: float | None, pc_lines: int = 1) -> None:
    q = home / "jobs"
    q.mkdir(parents=True, exist_ok=True)
    base = job_base(home, name)
    meta = {"id": name, "status": "done", "audio_seconds": round(len(audio) / RATE, 2), "lines": pc_lines}
    if voiced is not None:
        meta["voiced_seconds"] = voiced
    base.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
    base.with_suffix(".result").write_text(json.dumps({"lines": []}), encoding="utf-8")
    base.with_suffix(".audio").write_bytes(audio.tobytes())


class FakeStore:
    def __init__(self, days: dict) -> None:
        self.days = days

    def day(self, day: str):
        return self.days.get(day)


def line(name: str, at: float, who: str | None, offset: float = 1.0, end: float = 2.0, **extra) -> dict:
    out = {"time": int(round(at * 1000)), "text": "（作り物）", "speaker": who, "speakerID": "me" if who == "自分" else None,
           "audio": name, "offset": offset, "end": end}
    out.update(extra)
    return out


class FakeAsr:
    """区切りの長さ（秒）ごとに決めたモデルの票を返す。呼ばれた区間を覚える"""

    def __init__(self, votes_by_len: dict[int, dict]) -> None:
        self.votes_by_len = votes_by_len
        self.calls: list[tuple[int, list]] = []

    def __call__(self, audio, segments):
        key = int(round(len(audio) / RATE))
        self.calls.append((key, list(segments)))
        votes = self.votes_by_len.get(key, {})
        return [{"start": round(a, 2), "end": round(b, 2), "text": next((t for t in votes.values() if t), ""),
                 "votes": dict(votes)} for a, b in segments]


def strip_fake(text: str) -> str:
    return "" if text.strip("。、 ") in ("えーと", "あのー") else text


# MARK: - 2 つ以上のモデルがそろうか


def check_agree() -> int:
    failed = 0
    got, why = r1215short.agreed_short({"haas": "はい", "reazon": "はい。", "whisper": ""})
    failed += say(why == "ok" and got == ("はい", ["haas", "reazon"]), "Haas-ja と ReazonSpeech が「はい」でそろえば残す")
    got, why = r1215short.agreed_short({"haas": "違います", "reazon": "ちがいます", "whisper": "違います"})
    failed += say(why == "ok" and got is not None and got[1] == ["haas", "whisper"],
                  "Whisper の仲間でないモデルを 1 つ含めば、Whisper とそろっても残す（作り話をしにくいモデルの文を使う）")
    got, why = r1215short.agreed_short({"haas": "はい", "reazon": "ない", "whisper": "あい"})
    failed += say(got is None and why == "none", "3 つが食い違えば残さない")
    got, why = r1215short.agreed_short({"haas": "うん", "reazon": "", "whisper": ""})
    failed += say(got is None and why == "none", "1 つのモデルだけでは残さない")
    got, why = r1215short.agreed_short({"haas": "", "reazon": "", "whisper": "はい", "mine": "はい"})
    failed += say(got is None and why == "whisper_only", "Whisper の仲間どうし（whisper と あなた向け）だけでは残さない")
    got, why = r1215short.agreed_short({"haas": "うん", "haas_e": "うん", "reazon": ""})
    failed += say(got is None and why == "none", "雑音を除いた票（同じモデル）とのそろいは数えない")
    got, why = r1215short.agreed_short({"haas": "はい", "whisper": "はい", "reazon": "いいえ", "kotoba": "いいえ"})
    failed += say(got is None and why == "split", "そろった組が 2 つ（はい／いいえ）なら残さない")
    got, why = r1215short.agreed_short({"haas": "ご視聴ありがとうございました", "reazon": "ご視聴ありがとうございました"})
    failed += say(got is None and why == "junk", "Whisper の決まり文句は、そろっても残さない")
    got, why = r1215short.agreed_short({"haas": "えーと", "reazon": "えーと"}, strip_fake)
    failed += say(got is None and why == "junk", "言いよどみだけの文は、そろっても残さない")
    got, why = r1215short.agreed_short({"haas": "明日の会議は三時からで場所はいつもの部屋です",
                                        "reazon": "明日の会議は三時からで場所はいつもの部屋です"})
    failed += say(got is None and why == "long", "長い文は短い返事とみなさない")
    failed += say(r1215short.agreed_short(None)[0] is None and r1215short.agreed_short({})[1] == "none", "票が無ければ残さない")
    return failed


# MARK: - 夜の段（作り物の HOME）

# 区切り（名前・長さ秒）。長さで作り物のモデルの票を分ける
A = ("20261214-100000-w.m4a", 20)   # 2 つがそろう → 残す
B = ("20261214-101000-w.m4a", 21)   # 食い違う → 残さない
C = ("20261214-030000-w.m4a", 22)   # 夜中・前後に自分の行が無い（寝ている）→ 外す
D = ("20261214-102000-w.m4a", 23)   # テレビの会話が近い → 外す
E = ("20261214-103000-w.m4a", 24)   # もう行がある → 選ばない
F = ("20261214-104000-w.m4a", 25)   # 周りの小さい声 → 外す
G = ("20261214-105000-w.m4a", 26)   # 声が 3 秒以上 → 開かない
H = ("20261214-110000-w.m4a", 27)   # 声が 0 秒 → 開かない
I = ("20261214-111000-w.m4a", 28)   # 音の印「音楽」の行が近い → 外す
J = ("20261214-112000-w.m4a", 29)   # /media-marks の印の行が近い → 外す
K = ("20261214-113000-w.m4a", 30)   # 2 つがそろう（上限の確かめ用・声を測れていない区切り）
SEG = (5.0, 5.8)
AGREE = {"haas": "はい", "reazon": "はい", "whisper": ""}


def build(home: Path) -> tuple[FakeStore, list[dict]]:
    loud = [(SEG[0], SEG[1], 0.1)]          # 約 -20 dB
    for name, seconds in (A, B, C, D, E, I, J):
        add_job(home, name, audio_with(seconds, loud), 0.8)
    add_job(home, F[0], audio_with(F[1], [(SEG[0], SEG[1], 0.005)]), 0.8)   # 約 -46 dB（遠い声）
    add_job(home, G[0], audio_with(G[1], [(1.0, 4.0, 0.1), (SEG[0], SEG[1], 0.1)]), 3.8)
    add_job(home, H[0], audio_with(H[1], []), 0.0)
    add_job(home, K[0], audio_with(K[1], loud), None)
    talk, tv, levels = [], [], {}
    for name, _s in (A, B, D, E, F, G, I, J, K):
        b = epoch(name)
        self_line = line(name, b + 1.0, "自分", 1.0, 2.0)
        talk.append(self_line)
        levels[f"{name}|1.00|2.00"] = -20.0
    e = epoch(E[0])
    talk.append(line(E[0], e + SEG[0], "人物3", SEG[0], SEG[1]))     # E の区間はもう行がある
    i = epoch(I[0])
    talk.append(line(I[0], i + 10.0, "人物4", 10.0, 11.0, sound="音楽"))
    j = epoch(J[0])
    marked = line(J[0], j + 12.0, "人物5", 12.0, 13.0)
    talk.append(marked)
    d = epoch(D[0])
    tv.append(line(D[0], d + 8.0, None, 8.0, 9.0))
    talk.sort(key=lambda x: x["time"])
    parsed = {"conversations": [{"start": talk[0]["time"], "media": None, "lines": talk},
                                {"start": tv[0]["time"], "media": "テレビ", "lines": tv}], "audio_names": {}}
    lv = home / "s22" / "levels"
    lv.mkdir(parents=True, exist_ok=True)
    (lv / f"{DAY}.json").write_text(json.dumps({"lines": levels}), encoding="utf-8")
    marks = [{"id": f"{DAY}|x", "day": DAY, "line_time": r1215short.iso_ms(marked["time"] / 1000.0), "kind": "テレビ"}]
    return FakeStore({DAY: parsed}), marks


def votes_table() -> dict[int, dict]:
    return {A[1]: AGREE, B[1]: {"haas": "はい", "reazon": "ない", "whisper": "あい"}, C[1]: AGREE, D[1]: AGREE,
            E[1]: AGREE, F[1]: AGREE, G[1]: AGREE, H[1]: AGREE, I[1]: AGREE, J[1]: AGREE, K[1]: AGREE}


def check_night() -> int:
    failed = 0
    with tempfile.TemporaryDirectory(prefix="v81checks-short-") as tmp:
        home = Path(tmp)
        store, marks = build(home)
        failed += say(r1215short.job_audio(home, A[0]) == job_base(home, A[0]).with_suffix(".audio"),
                      "区切りの音声の置き場所は jobqueue と同じ")
        asr = FakeAsr(votes_table())
        logs: list[str] = []
        out = r1215short.run(home, store, TODAY, asr, load_audio, find_voice, {}, strip=strip_fake, marks=marks,
                             log=logs.append, night_max=1)
        failed += say(out["asked"] == 1 and out["capped"] is True and len(asr.calls) == 1,
                      "1 晩の上限（ここでは 1 区間）で止める")
        out2 = r1215short.run(home, store, TODAY, asr, load_audio, find_voice, {}, strip=strip_fake, marks=marks,
                              log=logs.append)
        asked_lens = [k for k, _ in asr.calls]
        failed += say(asked_lens.count(A[1]) == 1, "次の夜に、もう聞いた区間を二度聞かない")
        failed += say(sorted(asked_lens) == sorted([A[1], B[1], K[1]]),
                      "文字にし直すのは、行の無い・外す理由の無い区切りだけ（A・B・声を測れていない K）")
        for label, (name, seconds) in (("寝ているあいだ（前後に自分の行が無い）", C), ("テレビの会話が近い", D),
                                       ("もう記録に行がある", E), ("周りの小さい声（遠い声の決まり）", F),
                                       ("声が 3 秒以上の区切り", G), ("声が 0 秒の区切り", H), ("音の印「音楽」の行が近い", I),
                                       ("/media-marks の印の行が近い", J)):
            failed += say(seconds not in asked_lens, f"{label} はモデルを呼ばずに外す")
        guarded = {}
        for o in (out, out2):
            for k, v in o["guarded"].items():
                guarded[k] = guarded.get(k, 0) + v
        failed += say(guarded.get("media", 0) >= 3 and guarded.get("far", 0) >= 1 and guarded.get("no_self", 0) >= 1,
                      f"外した理由を数える（{guarded}）")
        failed += say(out["covered"] + out2["covered"] >= 1, "もう行がある区間を数える")
        windows = next(seg for k, seg in asr.calls if k == A[1])
        failed += say(windows == [(round(SEG[0] - r1215short.PAD, 2), round(SEG[1] + r1215short.PAD, 2))],
                      "区間の前後を PAD 秒広げて聞き直す")
        status, body = r1215short.read(home, DAY)
        items = body.get("items") or []
        auds = sorted(x["audio"] for x in items)
        failed += say(status == 200 and auds == sorted([A[0], K[0]]), "そろった A と K だけ残る（食い違った B は残らない）")
        a = next((x for x in items if x["audio"] == A[0]), {})
        failed += say(a.get("short_reply") is True and a.get("source") == r1215short.SOURCE and a.get("text") == "はい"
                      and a.get("engines") == ["haas", "reazon"] and a.get("offset") == SEG[0] and a.get("end") == SEG[1],
                      "残した返事には short_reply: true・source・そろったモデル・音声の位置が付く")
        failed += say(a.get("line_time") == r1215short.iso_ms(epoch(A[0]) + SEG[0]), "行の時刻は区切りの頭＋位置（UTC・ミリ秒）")
        failed += say(out2["disagree"] >= 1 and out2["kept"] + out["kept"] == 2, "そろわなかった区間を数える")
        failed += say(all("はい" not in x and "作り物" not in x for x in logs) and any("短い返事" in x for x in logs),
                      "記録（log）には数だけ（文は書かない）")
        before = len(asr.calls)
        out3 = r1215short.run(home, store, TODAY, asr, load_audio, find_voice, {}, strip=strip_fake, marks=marks)
        failed += say(len(asr.calls) == before and out3["asked"] == 0, "3 晩目は聞くものが無い（見終えた区切りは開かない）")
        status, again = r1215short.read(home, DAY)
        failed += say(len(again["items"]) == 2, "同じ返事を二度足さない")
        status, bad = r1215short.read(home, "2026-13-99")
        failed += say(status == 400, "日の形が違えば 400")
        status, none = r1215short.read(home, "2026-12-01")
        failed += say(status == 200 and none["items"] == [], "無い日は空")
    return failed


def check_switch_and_yield() -> int:
    failed = 0

    def fresh(work) -> None:
        with tempfile.TemporaryDirectory(prefix="v81checks-short-") as tmp:
            home = Path(tmp)
            store, marks = build(home)
            work(home, store, marks, FakeAsr(votes_table()))

    def off(home, store, marks, asr) -> None:
        nonlocal failed
        out = r1215short.run(home, store, TODAY, asr, load_audio, find_voice, {"short_recheck": False})
        failed += say(out == {"off": True} and not asr.calls and not (home / r1215short.FOLDER).exists(),
                      "\"short_recheck\": false で止まる（何も書かない）")
        failed += say(r1215short.features({"short_recheck": False}) == [] and r1215short.features({}) == ["shortreplies"],
                      "features の \"shortreplies\" は止めると出ない")

    def busy(home, store, marks, asr) -> None:
        nonlocal failed
        out = r1215short.run(home, store, TODAY, asr, load_audio, find_voice, {}, busy=lambda: True, marks=marks)
        failed += say(out["yielded"] is True and out["asked"] == 0 and not asr.calls, "新しい区切りが待っていれば譲る（モデルを呼ばない）")

    def playing(home, store, marks, asr) -> None:
        nonlocal failed
        out = r1215short.run(home, store, TODAY, asr, load_audio, find_voice, {}, marks=marks, media_near=lambda ms: True)
        failed += say(out["asked"] == 0 and out["guarded"].get("pc_media", 0) >= 1 and not asr.calls,
                      "PC で動画・音楽を再生していた時間は外す")

    def no_record(home, store, marks, asr) -> None:
        nonlocal failed
        out = r1215short.run(home, FakeStore({}), TODAY, asr, load_audio, find_voice, {}, marks=marks)
        failed += say(out["asked"] == 0 and out["guarded"].get("no_record", 0) >= 1 and not asr.calls,
                      "記録がまだ無い日は聞かない（次の夜にもう一度）")
        out = r1215short.run(home, store, TODAY, asr, load_audio, find_voice, {}, marks=marks)
        failed += say(out["kept"] == 2, "記録が届いた次の夜には聞き直す")

    def wired(home, store, marks, asr) -> None:
        nonlocal failed
        import s26pc  # s26 の夜の段から呼ぶ（作り物のモデルと声の区間を渡す。/media-marks の印は作り物の HOME から読む）

        got = s26pc._short_replies(home, store, {}, TODAY, None, load_audio, asr_votes=asr, find_voice=find_voice)
        failed += say(isinstance(got, dict) and "error" not in got and got.get("asked", 0) >= 2,
                      "s26 の夜の段（_short_replies）から呼べる")

    for work in (off, busy, playing, no_record, wired):
        fresh(work)
    return failed


def run_all() -> int:
    return check_agree() + check_night() + check_switch_and_yield()


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
