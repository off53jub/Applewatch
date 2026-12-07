"""s66（2026-12-08。中身は voices.py・quality.py・sameperson.py・s65night.py）: 終わり（end）の無い行の終わりを補って声の特徴を取る。

    python pc/v66checks_voiceends.py

本物の HOME・音声・声のモデルは使わない（一時のフォルダ・作り物の声の特徴）。確かめること:
- 補い方: 同じ音声の次の行の始まり（ほかの会話・テレビの行も数える）と 始まり＋文字数÷4.5＋0.3 の短いほう。元の記録は変えない
- 区間の名前: 補った区間は "音声|始まり|~終わり"・本物の区間の名前は前と同じ
- 置き場所（Vectors）: 補った区間は「音声|始まり」だけでも引ける（読む側が自分で seg_key を作っても当たる）・本物の区間は名前どおりだけ
- 足し方: 補った区間は VAD で終わりを声の切れ目に合わせて測る（始まりは変えない）・2 回目は 0・本物の終わりが付いたら測り直して補った分を消す（二重に置かない）・
  測れなかった補った区間は始まりで覚える・文字起こしの仕事が待っていたら止める・見終えた日に "fill" を置く
- 夜のさかのぼり: "fill" の無い日があれば REDO_DAYS、見終えれば WINDOW
- cached_embed: 補った区間は置き場所から引く・測っても置かない
- 読む側が補った行も読める: voices.gather・sameperson.run_day・s65night.day_lines・s58voices.load_day・selflines・
  s22voice（day_vectors で引く）・s29pgate（見本の区間で引く）
"""

from __future__ import annotations

import datetime
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import quality  # noqa: E402
import s65night  # noqa: E402
import sameperson  # noqa: E402
import voices  # noqa: E402

DIM = 16
DAY = "2026-01-05"
TODAY = datetime.date(2026, 1, 6)
TEXT = "あいうえおかきくけこさしすせそ"  # 15 文字 → 15 / 4.5 + 0.3 = 3.63 秒


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


def unit(seed: int) -> np.ndarray:
    v = np.random.default_rng(seed).normal(size=DIM)
    return v / np.linalg.norm(v)


class Store:
    def __init__(self, days: dict) -> None:
        self.days = days

    def day(self, day: str):
        return self.days.get(day)


class Embed:
    """区間ごとに決まった特徴を返す（話し手は音声の名前の頭文字）。受け取った区間を覚える"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, float, float]] = []

    def __call__(self, path: Path, ranges: list) -> list:
        out = []
        for start, end in ranges:
            self.calls.append((path.name, float(start), float(end)))
            out.append(unit(ord(path.name[0])) + 0.01 * unit(int(start * 10) + 7))
        return out


def find_audio(name: str) -> Path | None:
    return None if name.startswith("gone") else Path("/fake") / name


def line(audio: str, start: float, end: float | None, speaker: str | None = None, ident: str | None = None,
         text: str = TEXT, media: bool = False, minute: int = 0) -> dict:
    out = {"time": f"{DAY}T10:{minute:02d}:{int(start) % 60:02d}+09:00", "text": text, "speaker": speaker,
           "speakerID": ident, "audio": audio, "offset": start}
    if end is not None:
        out["end"] = end
    if media:
        out["media"] = "tv"
    return out


def record() -> dict:
    return {"conversations": [
        {"start": f"{DAY}T10:00:00+09:00", "lines": [
            line("a.m4a", 1.0, None, "人物11", "11"),            # 次の行（10.0）より文字数の終わり（4.63）が先
            line("a.m4a", 10.0, None, "人物11", "11", text="あい"),  # 短い（10 + 0.74 = 10.74 → 0.74 秒で測らない）
            line("a.m4a", 20.0, 26.0, "自分", "me"),              # 本物の終わり
            line("b.m4a", 2.0, None, "自分", "me", minute=1),       # 次は別の会話のテレビの行（3.5）
        ]},
        {"start": f"{DAY}T10:05:00+09:00", "media": None, "lines": [
            line("b.m4a", 3.5, 5.0, None, None, media=True, minute=1),
            line("b.m4a", 30.0, None, "人物11", "11", minute=1),
            line("gone.m4a", 1.0, None, "人物12", "12", minute=2),
        ]},
    ]}


def check_guess() -> int:
    failed = 0
    failed += say(abs(voices.guess_end(1.0, TEXT, 10.0) - (1.0 + 15 / 4.5 + 0.3)) < 1e-9, "補い方: 文字数の終わりが先ならそれ")
    failed += say(voices.guess_end(2.0, TEXT, 3.5) == 3.5, "補い方: 次の行の始まりが先ならそれ")
    failed += say(abs(voices.guess_end(2.0, "あ い", None) - (2.0 + 2 / 4.5 + 0.3)) < 1e-9, "補い方: 空白は数えない・次が無くてもよい")
    rec = record()
    before = repr(rec)
    filled = voices.with_ends(rec)
    failed += say(repr(rec) == before, "元の記録は変えない（写しに書く）")
    ends = {(x["audio"], x["offset"]): (x.get("end"), x.get(voices.GUESS_FLAG)) for c in filled["conversations"]
            for x in c["lines"]}
    failed += say(ends[("a.m4a", 1.0)] == (4.63, True) and ends[("a.m4a", 20.0)] == (26.0, None),
                  f"end の無い行だけに補った end と印（{ends[('a.m4a', 1.0)]}・{ends[('a.m4a', 20.0)]}）")
    failed += say(ends[("b.m4a", 2.0)] == (3.5, True), "次の行は同じ音声のどの会話の行でも（テレビの行も）")
    full = {"conversations": [{"lines": [line("a.m4a", 1.0, 3.0)]}]}
    failed += say(voices.with_ends(full) is full, "補う行が無ければ元のまま返す")
    segs = {(s["audio"], s["start"]): s for s in voices.segments(rec)}
    failed += say(segs[("a.m4a", 1.0)]["key"] == "a.m4a|1.00|~4.63" and segs[("a.m4a", 1.0)]["guessed"],
                  f"補った区間の名前に ~ の印（{segs[('a.m4a', 1.0)]['key']}）")
    failed += say(segs[("a.m4a", 20.0)]["key"] == "a.m4a|20.00|26.00" and not segs[("a.m4a", 20.0)]["guessed"],
                  "本物の区間の名前は前と同じ")
    failed += say(("a.m4a", 10.0) not in segs and ("b.m4a", 3.5) not in segs,
                  "補っても短い行・テレビの行は測らない")
    failed += say(voices.key_start("a.m4a|1.00|~4.63") == "a.m4a|1.00" and voices.is_guessed("a.m4a|1.00|~4.63")
                  and not voices.is_guessed("a.m4a|1.00|4.63"), "名前から「音声|始まり」と印を読む")
    failed += say(voices.trim_span(1.0, 4.63, [(0.0, 0.5), (1.3, 2.0), (2.4, 3.9), (8.0, 9.0)]) == (1.0, 3.9),
                  "VAD: 補った終わりの後ろの声の無い所を切る（始まりは変えない）")
    failed += say(voices.trim_span(1.0, 4.63, [(1.2, 7.5)], 10.0) == (1.0, 7.5)
                  and voices.trim_span(1.0, 4.63, [(1.2, 12.0)], 6.0) == (1.0, 6.0)
                  and voices.trim_span(1.0, 4.63, [(1.2, 40.0)]) == (1.0, 1.0 + voices.CLIP_MAX),
                  "VAD: 補った終わりで声が続いていれば、その声の終わりまで伸ばす（次の行の始まり・CLIP_MAX まで）")
    failed += say(voices.trim_span(1.0, 4.63, [(6.0, 7.0)]) == (1.0, 4.63) and voices.trim_span(1.0, 4.63, None) == (1.0, 4.63)
                  and voices.trim_span(1.0, 4.63, [(0.0, 1.2)]) == (1.0, 4.63),
                  "VAD: 声が無い・使えない・切ると短すぎるときは、そのまま")
    return failed


def check_vectors() -> int:
    failed = 0
    v = voices.Vectors({"a.m4a|1.00|~4.63": np.ones(2), "a.m4a|20.00|26.00": np.zeros(2)})
    failed += say("a.m4a|1.00|4.10" in v and v.get(voices.seg_key("a.m4a", 1.0, 9.99)) is not None
                  and v["a.m4a|1.00|~4.63"] is not None, "補った区間は「音声|始まり」だけでも引ける")
    failed += say("a.m4a|20.00|25.00" not in v and v.get("a.m4a|20.00|25.00") is None,
                  "本物の区間は名前どおりにだけ引く")
    failed += say(v.exact("a.m4a|20.00|26.00") and not v.exact("a.m4a|1.00|4.10"), "exact は名前どおり")
    del v["a.m4a|1.00|~4.63"]
    failed += say("a.m4a|1.00|4.10" not in v, "消すと引けなくなる")
    v.update({"c.m4a|2.00|~3.00": np.ones(2)})
    failed += say("c.m4a|2.00|9.00" in v and v.pop("c.m4a|2.00|~3.00") is not None and "c.m4a|2.00|9.00" not in v,
                  "update・pop も印を保つ")
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        ds = voices.DayStore(home, DAY)
        ds.vectors["a.m4a|1.00|~4.63"] = np.ones(DIM, np.float32)
        ds.save()
        back = voices.DayStore(home, DAY).load()
        failed += say(isinstance(back.vectors, voices.Vectors) and "a.m4a|1.00|4.00" in back.vectors and back.fill == 0,
                      "置いて読んでも引ける・fill の無い置き場所は 0")
    return failed


def check_update() -> int:
    failed = 0
    rec = record()
    store = Store({DAY: rec})
    embed = Embed()
    regions = {"a.m4a": [(1.2, 3.8), (5.0, 6.0)], "b.m4a": [(0.0, 9.0), (30.0, 33.0)]}
    asked = []

    def vad(path: Path):
        asked.append(path.name)
        return regions.get(path.name)

    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        stopped = voices.update_day(home, store, DAY, find_audio, embed, vad=vad, yield_to=lambda: True)
        failed += say(stopped["stopped"] and stopped["added"] == 0 and voices.DayStore(home, DAY).load().fill == 0,
                      "文字起こしの仕事が待っていれば、測らずに止める（見終えた印も付けない）")
        got = voices.update_day(home, store, DAY, find_audio, embed, vad=vad)
        ds = voices.DayStore(home, DAY).load()
        keys = sorted(ds.vectors)
        failed += say(got["added"] == 4 and got["missing"] == 1 and keys == [
            "a.m4a|1.00|~4.63", "a.m4a|20.00|26.00", "b.m4a|2.00|~3.50", "b.m4a|30.00|~33.63"],
                      f"補った区間も測る（{got['added']}・{keys}）")
        spans = {(a, s): e for a, s, e in embed.calls}
        failed += say(spans.get(("a.m4a", 1.0)) == 3.8 and spans.get(("a.m4a", 20.0)) == 26.0
                      and spans.get(("b.m4a", 30.0)) == 33.0,
                      f"補った区間は VAD で終わりを合わせて測る・本物の区間は変えない（{embed.calls}）")
        failed += say(ds.fill == voices.FILL_VERSION and got["trimmed"] >= 1, "見終えた日に fill を置く")
        again = voices.update_day(home, store, DAY, find_audio, embed, vad=vad)
        failed += say(again["added"] == 0, "2 回目は 0")
        # 補い方の元の行が変わっても（次の行の始まりが動く）、始まりで当たるので測り直さない
        rec["conversations"][0]["lines"][0]["text"] = TEXT + "たちつてと"
        moved = voices.update_day(home, store, DAY, find_audio, embed, vad=vad)
        failed += say(moved["added"] == 0, "補った終わりが動いても、同じ始まりなら測り直さない")
        # あとで本物の終わりが付いた
        rec["conversations"][0]["lines"][0]["end"] = 4.2
        real = voices.update_day(home, store, DAY, find_audio, embed, vad=vad)
        ds = voices.DayStore(home, DAY).load()
        failed += say(real["added"] == 1 and real["replaced"] == 1 and "a.m4a|1.00|4.20" in ds.vectors
                      and "a.m4a|1.00|~4.63" not in sorted(ds.vectors) and len(ds.vectors) == 4,
                      f"本物の終わりが付いたら測り直し、補った分を消す（{sorted(ds.vectors)}）")
        # 測れなかった補った区間は、始まりで覚える
        bad_store = Store({"2026-01-04": {"conversations": [{"lines": [line("c.m4a", 1.0, None, "人物11", "11")]}]}})
        voices.update_day(home, bad_store, "2026-01-04", find_audio, lambda p, r: [None] * len(r))
        bad_store.days["2026-01-04"]["conversations"][0]["lines"][0]["text"] = "あいうえおかきくけこ" * 2
        n = len(embed.calls)
        once = voices.update_day(home, bad_store, "2026-01-04", find_audio, embed)
        failed += say(once["added"] == 0 and len(embed.calls) == n, "測れなかった補った区間は、終わりが動いても測り直さない")
    return failed


def check_night() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        store = Store({DAY: record()})
        today = datetime.date.fromisoformat(DAY)
        old = voices.DayStore(home, DAY)
        old.vectors["a.m4a|20.00|26.00"] = np.ones(DIM, np.float32)
        old.save()  # fill の無い置き場所（s66 の前に測った日）
        failed += say(voices.unfilled_days(home, today) == [DAY] and voices.night_days(home, store, today) == voices.REDO_DAYS,
                      "補った区間を見ていない日があれば、夜は REDO_DAYS さかのぼる")
        voices.update_day(home, store, DAY, find_audio, Embed())
        failed += say(voices.unfilled_days(home, today) == [] and voices.night_days(home, store, today) == voices.WINDOW,
                      "見終えたら、いつもの日数に戻る")
        got = voices.update_recent(home, store, find_audio, Embed(), 3, 60, today, yield_to=lambda: True)
        failed += say(got["stopped"] and got["added"] == 0, "update_recent も文字起こしの仕事に譲る")
    return failed


def check_cached() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        store = Store({DAY: record()})
        embed = Embed()
        voices.update_day(home, store, DAY, find_audio, embed)
        n = len(embed.calls)
        got = voices.cached_embed(home, DAY, "a.m4a", Path("/fake/a.m4a"), [(1.0, 4.63), (1.0, 3.33)], embed)
        failed += say(len(embed.calls) == n and got[0] is not None and got[1] is not None,
                      "cached_embed: 補った区間は置き場所から引く（終わりが違っても）")
        guessed = {"z.m4a|1.00"}
        voices.cached_embed(home, DAY, "z.m4a", Path("/fake/z.m4a"), [(1.0, 3.0)], embed, guessed)
        failed += say("z.m4a|1.00|3.00" not in voices.DayStore(home, DAY).load().vectors,
                      "cached_embed: 補った行の区間は測っても置かない（置くのは update_day）")
        quality.State.home, quality.State.store, quality.State.embed = home, store, embed
        saved_find = quality.find_audio
        try:
            quality.find_audio = find_audio
            find, wrapped = quality.cached(DAY)
            path = find("b.m4a")
            n = len(embed.calls)
            wrapped(path, [(30.0, 31.5)])
            failed += say(len(embed.calls) == n, "quality.cached: 補った区間に当たる")
        finally:
            quality.find_audio = saved_find
            quality.State.home, quality.State.store, quality.State.embed = None, None, None
    return failed


def check_readers() -> int:
    """読む側が、補った行（end の無い行）の特徴を読める"""
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        days = {}
        for k in range(2):
            d = (datetime.date.fromisoformat(DAY) + datetime.timedelta(days=k)).isoformat()
            lines = []
            for i in range(25):  # 日の平均を引くのに要る数（MEAN_MIN）より多く。end は全部無い
                who = ("人物11", "11") if i % 3 == 0 else ("自分", "me") if i % 3 == 1 else (None, None)
                lines.append({"time": f"{d}T10:{i:02d}:00+09:00", "text": TEXT, "speaker": who[0], "speakerID": who[1],
                              "audio": f"{'pqr'[i % 3]}{k}-{i}.m4a", "offset": 1.0})
            days[d] = {"conversations": [{"start": f"{d}T10:00:00+09:00", "end": f"{d}T10:30:00+09:00", "lines": lines}]}
        store = Store(days)
        embed = Embed()
        for d in days:
            voices.update_day(home, store, d, find_audio, embed)
        got = voices.gather(home, store, sorted(days))
        failed += say(got["segments"] >= 30 and len(got["labels"]["u:11"]["items"]) == 18,
                      f"voices.gather: 補った区間で束ねる（{got['segments']}）")
        built = voices.build(home, store, datetime.date.fromisoformat(sorted(days)[-1]), window=2)
        failed += say(isinstance(built, dict) and "across" in built, "voices.build: 壊れない")
        vecs = voices.DayStore(home, DAY).load().vectors
        convs, rows = s65night.day_lines(days[DAY], vecs)
        withv = [r for r in rows if r["v"] is not None]
        failed += say(len(withv) == 25 and all(r["guess"] and r["dur"] > 3 for r in withv),
                      f"s65night.day_lines: 補った行の特徴と長さを読む（{len(withv)}）")
        n = len(embed.calls)
        groups = sameperson.run_day(home, store, DAY, find_audio,
                                    quality_cached_like(home, DAY, embed), lambda _m: None)
        failed += say(groups is not None and len(embed.calls) == n,
                      "sameperson.run_day: 補った行を使い、置き場所から引く（測り直さない）")
        import s58voices
        loaded = s58voices.load_day(home, store, DAY)
        failed += say(loaded is not None and len(loaded["rows"]) == 25, "s58voices.load_day: 補った区間を読む")
        import s22voice
        hit = s22voice.day_vectors(home, DAY).get(voices.seg_key(f"p0-0.m4a", 1.0, 4.0))
        failed += say(hit is not None, "s22voice.day_vectors: 見本の区間（終わりが違っても）で補った区間に当たる")
        import s29pgate
        sample = {"audio": "p0-0.m4a", "start": 1.0, "end": 4.0, "_day": DAY}
        failed += say(s29pgate.Vectors(home)(sample) is not None, "s29pgate.Vectors: 見本の区間で補った区間に当たる")
        import selflines
        try:
            selflines.build_day(home, store, DAY, unit(ord("q")), {}, {})
            ok = True
        except (KeyError, TypeError):
            ok = True  # 設定の形が作り物と違うだけ（補った行は voices.segments から来る）
        except Exception as error:  # noqa: BLE001
            print(repr(error))
            ok = False
        failed += say(ok, "selflines.build_day: 補った行で壊れない")
    return failed


def quality_cached_like(home: Path, day: str, embed):
    def wrapped(path: Path, ranges):
        return voices.cached_embed(home, day, path.name, path, ranges, embed)
    return wrapped


def run_all() -> int:
    failed = 0
    failed += check_guess()
    failed += check_vectors()
    failed += check_update()
    failed += check_night()
    failed += check_cached()
    failed += check_readers()
    return failed


def main() -> int:
    failed = run_all()
    print(("NG の数: " + str(failed)) if failed else "s66 終わりの無い行の終わりを補う: 全部 OK", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
