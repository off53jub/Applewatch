"""声が本人と違う行の「自分」を外して読めるか（notme.py・lifelog_mcp.py・knowme.py。2026-12-25）

    python pc/v87checks_notme.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の記録・本物の母艦・本物の声には触れない（一時フォルダ・作り物の声の特徴と文）。
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import knowme  # noqa: E402
import lifelog_mcp  # noqa: E402
import notme  # noqa: E402
import records  # noqa: E402
import voices  # noqa: E402
from v6checks import say  # noqa: E402

TODAY = datetime.date(2026, 12, 25)
DAYS = [(TODAY - datetime.timedelta(days=i)).isoformat() for i in range(6)]
DIM = 24
RNG = np.random.default_rng(5)
WHO = {"own": 0, "a": 1, "b": 2}


def voice(who: str) -> np.ndarray:
    """作り物の声: 部屋の癖（どの声にも同じ向き）＋その人の向き＋少しの揺れ"""
    v = RNG.normal(0, 0.12, DIM)
    v[DIM - 1] += 1.5
    v[WHO[who]] += 1.0
    return v.astype(np.float32)


def at(day: str, second: float) -> int:
    return int((datetime.datetime.fromisoformat(f"{day}T10:00:00").timestamp() + second) * 1000)


class Store:
    def __init__(self, home: Path) -> None:
        self.home = home

    def day(self, day: str) -> dict | None:
        path = self.home / "records" / f"{day}.json"
        return records.parse_record(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else None


def write_day(home: Path, mother: Path, day: str, rows: list[dict], plaud: list[tuple[float, str]], clock: str = "aligned") -> None:
    """rows: {sec, who（本当の声）, me（自分の札か）, audio, length, by（直しの手がかり）, bare（終わり無し）}"""
    lines, vectors = [], voices.Vectors()
    for i, r in enumerate(rows):
        start, length = 1.0 + i * 0.01, r.get("length", 3.0)
        line = {"time": records.iso_ms(at(day, r["sec"])), "text": f"見本の文{i}", "audio": r["audio"], "offset": round(start, 2),
                "end": round(start + length, 2), "speaker": "自分" if r["me"] else "人物7", "speakerID": "me" if r["me"] else "7"}
        if r.get("by"):
            line["history"] = [{"at": records.iso_ms(at(day, r["sec"])), "by": r["by"], "from": "前の文"}]
        lines.append(line)
        if length >= voices.CLIP_MIN and not r.get("unmeasured"):
            vectors[voices.seg_key(r["audio"], line["offset"], line["end"])] = voice(r["who"])
    body = {"conversations": [{"start": records.iso_ms(at(day, 0)), "end": records.iso_ms(at(day, 4000)), "title": "見本",
                               "points": [], "lines": lines}]}
    (home / "records").mkdir(parents=True, exist_ok=True)
    (home / "records" / f"{day}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    ds = voices.DayStore(home, day)
    ds.vectors = vectors
    ds.save()
    folder = mother / "digests" / "canonical"
    folder.mkdir(parents=True, exist_ok=True)
    said = [{"time": datetime.datetime.fromtimestamp(at(day, s) / 1000).strftime("%H:%M:%S"), "source": "plaud", "rec": 0,
             "plaud_speaker": who, "text": "見本", "speaker": None} for s, who in plaud]
    (folder / f"{day}.json").write_text(json.dumps({"recordings": [{"clock": clock}], "lines": said}, ensure_ascii=False),
                                        encoding="utf-8")


def past(day: str, home: Path, mother: Path, owner: str = "見本 本人") -> None:
    """PLAUD が本人と名付けた日: 本人 50・ほかの人 50（10 秒ずつ交互）"""
    rows, plaud = [], []
    for i in range(100):
        own = i % 2 == 0
        rows.append({"sec": i * 10 + 3, "who": "own" if own else "a" if i % 4 == 1 else "b", "me": True, "audio": f"p{i}.m4a"})
        plaud.append((i * 10, owner if own else "話者1"))
    write_day(home, mother, day, rows, plaud)


def today_rows() -> list[dict]:
    rows = [{"sec": i * 10, "who": "own", "me": True, "audio": f"m{i}.m4a"} for i in range(30)]
    rows += [{"sec": 400 + i * 10, "who": "a" if i % 2 else "b", "me": True, "audio": f"w{i}.m4a"} for i in range(20)]
    rows += [{"sec": 700 + i * 10, "who": "b", "me": False, "audio": f"n{i}.m4a"} for i in range(20)]
    rows += [{"sec": 1000, "who": "a", "me": True, "audio": "w0.m4a", "length": 0.8},         # 外れた音の短い行
             {"sec": 1010, "who": "own", "me": True, "audio": "m0.m4a", "length": 0.8},       # 本人の音の短い行
             {"sec": 1020, "who": "a", "me": True, "audio": "m1.m4a"},                        # 本人とほかの人が両方いる音
             {"sec": 1030, "who": "a", "me": True, "audio": "m1.m4a", "length": 0.8},         # ↑の音の短い行（決められない）
             {"sec": 1040, "who": "a", "me": True, "audio": "h0.m4a", "by": "手で直した"},      # 本人が直した行
             {"sec": 1050, "who": "a", "me": True, "audio": "h1.m4a", "by": "言語モデルの直し"},
             {"sec": 1060, "who": "a", "me": True, "audio": "k0.m4a"},                        # PLAUD が本人と言っている時間
             {"sec": 1070, "who": "a", "me": True, "audio": "u0.m4a", "unmeasured": True}]    # 声を測れていない行
    return rows


def run_all() -> int:
    failed = 0
    logs: list[str] = []
    with tempfile.TemporaryDirectory() as folder:
        home, mother = Path(folder) / "LifeLogPC", Path(folder) / "mother"
        store = Store(home)
        write_day(home, mother, DAYS[0], today_rows(), [(1055, "見本 本人"), (1065, "話者2")])
        got = notme.run(home, store, mother, {}, logs.append, True, TODAY)
        failed += say(got["days"] == 0 and notme.off_times(home, DAYS[0]) == {}, "本人の見本が足りないあいだは、何も外さない")
        past(DAYS[1], home, mother)
        past(DAYS[2], home, mother)
        past(DAYS[4], home, mother)
        before = {p.name: p.read_bytes() for p in (home / "records").glob("*.json")}
        failed += say(notme.run(home, store, mother, {}, logs.append, False, TODAY).get("skipped") == "not heavy time",
                      "重い所の時間でなければ何もしない")
        got = notme.run(home, store, mother, {}, logs.append, True, TODAY)
        off = notme.off_times(home, DAYS[0])
        moment = lambda sec: at(DAYS[0], sec)  # noqa: E731
        failed += say(got["days"] == 4 and all(moment(400 + i * 10) in off for i in range(20)), "ほかの人の声の「自分」を外す")
        failed += say(not any(moment(i * 10) in off for i in range(30)), "本人の声の「自分」は外さない")
        failed += say(not any(moment(700 + i * 10) in off for i in range(20)), "「自分」でない札には触らない")
        failed += say(moment(1000) in off and off[moment(1000)] is None and moment(1010) not in off,
                      "短い行は、同じ音の「自分」が全部外れたときだけ一緒に外す")
        failed += say(moment(1020) in off and moment(1030) not in off, "本人もいる音は、測れた行だけ外す（短い行は決めない）")
        failed += say(moment(1040) not in off and moment(1050) in off, "本人が手で直した行は外さない（機械の直しは別）")
        failed += say(moment(1060) not in off, "PLAUD が本人と言っている時間の行は外さない")
        failed += say(moment(1070) not in off, "声を測れていない行は外さない")
        body = json.loads((home / notme.FOLDER / f"{DAYS[0]}.json").read_text(encoding="utf-8"))
        failed += say(body["protected"] == 2 and body["count"] == len(off) and "見本" not in json.dumps(body, ensure_ascii=False),
                      "一覧には時刻と近さだけ（文・名前は入れない）・守った行の数")
        other = json.loads((home / notme.FOLDER / f"{DAYS[1]}.json").read_text(encoding="utf-8"))
        failed += say(other["center_lines"] == other["pool"] - 50, "その日の声は、その日を見る見本に入れない")
        failed += say({p.name: p.read_bytes() for p in (home / "records").glob("*.json")} == before, "記録のファイルは 1 文字も変えない")
        failed += say(notme.run(home, store, mother, {}, logs.append, True, TODAY)["days"] == 0, "材料が同じなら作り直さない")
        failed += say(logs and all("見本 本人" not in t and "見本の文" not in t for t in logs), "記録（log.txt）は数だけ")

        # 読む側
        tools = lifelog_mcp.Tools(home, None, {"lifelog_home": str(mother)})
        day = tools.reader.day(DAYS[0])
        lines = {line["time"]: line for c in day["conversations"] for line in c["lines"]}
        gone = lifelog_mcp.line_out(lines[moment(400)])
        failed += say(gone["speaker"] is None and gone["speaker_was"] == "自分" and "speaker_was" not in lifelog_mcp.line_out(lines[moment(0)]),
                      "探す道具は「自分」を外して見せ、元の札を speaker_was に残す")
        failed += say("speaker_was" in lifelog_mcp.INSTRUCTIONS, "道具の説明に speaker_was の読み方がある")
        (home / notme.FOLDER / f"{DAYS[0]}.json").unlink()
        again = {line["time"]: line for c in tools.reader.day(DAYS[0])["conversations"] for line in c["lines"]}
        failed += say(again[moment(400)]["speaker"] == "自分", "一覧が無くなれば、覚えた分も読み直して元の札に戻る")
        notme.run(home, store, mother, {}, logs.append, True, TODAY)
        stopped = lifelog_mcp.Tools(home, None, {"lifelog_home": str(mother), "not_me": {"enabled": False}})
        failed += say(all(line["speaker"] for c in stopped.reader.day(DAYS[0])["conversations"] for line in c["lines"])
                      and notme.run(home, store, mother, {"not_me": {"enabled": False}}, logs.append, True, TODAY) == {"skipped": "stopped"},
                      "\"not_me\": {\"enabled\": false} で、一覧があっても元の札のまま")

        # 名前・時刻の見方
        write_day(home, mother, DAYS[3], [{"sec": 3, "who": "own", "me": True, "audio": "z.m4a"}], [(0, "見本 本人")], clock="start_time")
        failed += say(notme.own_spans(mother, DAYS[3]) == [], "時刻をアプリに合わせていない録音は、本人の時間に使わない")
        write_day(home, mother, DAYS[3], [{"sec": 3, "who": "own", "me": True, "audio": "z.m4a"}],
                  [(0, "話者1"), (10, "話者 12"), (20, "Speaker 2")])
        failed += say(notme.own_spans(mother, DAYS[3]) == [], "番号だけの話し手しかいない録音から、本人を作らない")
        write_day(home, mother, DAYS[3], [{"sec": 3, "who": "own", "me": True, "audio": "z.m4a"}],
                  [(0, "見本 本人"), (10, "話者1"), (20, "見本 本人"), (30, "別の名前"), (500, "見本 本人")])
        spans = [(a - at(DAYS[3], 0), b - at(DAYS[3], 0)) for a, b in notme.own_spans(mother, DAYS[3])]
        failed += say(spans == [(0, 10000), (20000, 30000), (500000, 515000)], "いちばん多い名前だけを本人とする・長い空きには伸ばさない")

        # 歯止め: 1 日のほとんどが外れる日は、測り方がおかしいと見て外さない
        rows = [{"sec": i * 10, "who": "a", "me": True, "audio": f"x{i}.m4a"} for i in range(60)]
        rows += [{"sec": 700 + i * 10, "who": "own", "me": False, "audio": f"y{i}.m4a"} for i in range(20)]
        write_day(home, mother, DAYS[3], rows, [])
        notme.run(home, store, mother, {}, logs.append, True, TODAY)
        body = json.loads((home / notme.FOLDER / f"{DAYS[3]}.json").read_text(encoding="utf-8"))
        failed += say(body.get("held") is True and body["off"] == [] and body["count"] > 0, "ほとんどが外れる日は、その日は外さない（held）")

        # 一日中ひとりで話していた日: 本人の声が「その日の平均」になっても、本人の行は外さない（2026-11-27 に見つけた）
        rows = [{"sec": i * 10, "who": "own", "me": True, "audio": f"s{i}.m4a"} for i in range(90)]
        rows += [{"sec": 1000 + i * 10, "who": "a", "me": True, "audio": f"t{i}.m4a"} for i in range(4)]
        write_day(home, mother, DAYS[5], rows, [])
        notme.run(home, store, mother, {}, logs.append, True, TODAY)
        alone = notme.off_times(home, DAYS[5])
        failed += say(len([m for m in alone if m < at(DAYS[5], 990)]) == 0, "ひとりで話していた日は、本人の行を外さない")
        failed += say(all(at(DAYS[5], 1000 + i * 10) in alone for i in range(4)), "その日でも、ほかの人の声の行は外す")
        # マイクが替わった日: どの声も同じだけずれても、本人の行は外さない
        cfg = notme.settings({})
        parts = json.loads((home / notme.FOLDER / notme.CENTER_FILE).read_text(encoding="utf-8"))["days"]
        segs, matrix = notme.measure(home, store, DAYS[1], cfg)
        shift = np.zeros(DIM)
        shift[3] = 3.0
        moved = matrix + shift
        sims = notme.closeness(moved, notme.frames(parts, DAYS[1], moved, cfg)[0])
        own = np.array([int(seg["audio"][1:-4]) % 2 == 0 for seg in segs])
        failed += say(bool((sims[own] >= cfg["cut"]).all()), "マイクが替わって声が全部ずれた日も、本人の行は外さない")
    source = Path(knowme.__file__).read_text(encoding="utf-8")
    failed += say('("notme", lambda: notme.run(' in source, "見回り（knowme）に乗っている")
    return failed


if __name__ == "__main__":
    n = run_all()
    print("すべて OK" if n == 0 else f"NG {n}")
    sys.exit(1 if n else 0)
