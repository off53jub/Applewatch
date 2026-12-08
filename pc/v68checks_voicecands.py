"""s68（2026-12-08。中身は s68cands.py。docs/s68-voice-cands.md）: GET /voice-cands（夜の声の影の候補をアプリへ）。

    python pc/v68checks_voicecands.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・記録は使わない（一時のフォルダ・作り物の s65voice/<日>.json）。確かめること:
- 形: 候補のある行だけ・audio と offset（小数 2 けた）・候補は上位 3・点の高い順・id はアプリの speakerID（"n:687" → "687"・"me"）
- 決めた行: 決めた人が 1 位で "decided": true（候補の中で 1 位でなくても前に出す）・行にも "decided": true
- おかしな候補（点が数でない・印の形が違う・同じ人が 2 回）は捨てる
- ファイルが無い日・壊れた日・別の日の中身は 空で 200・日の形が違えば 400
- 記録があれば line_time（ミリ秒の数 → ISO 8601・UTC）を添える・記録が読めなくても候補は返す
- 読むだけ: HOME の中のファイルを増やさない・変えない
- http_get: クエリの day を読んで send_json・lifelog_pc.py は合言葉を通してから呼ぶ（404 の一覧より前）・features に "voicecands"
- s65night.run_day が書いた本物の形を、そのまま読める（作り物の声で 1 日回す）
"""

from __future__ import annotations

import datetime
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import records  # noqa: E402
import s68cands  # noqa: E402

DAY = "2026-12-07"


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


def write_day(home: Path, lines: list, day: str = DAY, extra: dict | None = None) -> Path:
    folder = home / s68cands.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}.json"
    body = {"version": 1, "day": day, "generated_at": "2026-12-08T03:47:19+09:00", "counts": {"lines": len(lines)},
            "params": {}, "enroll": {}, "lines": lines}
    body.update(extra or {})
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return path


def row(audio: str, offset: float, cands: list, decided: bool = False, person: str | None = None, **more) -> dict:
    out = {"conv": 5, "audio": audio, "offset": offset, "unit": 3, "cluster": "u3#A", "decided": decided,
           "person": person, "cands": [{"person": p, "score": s} for p, s in cands]}
    out.update(more)
    return out


class FakeStore:
    def __init__(self, parsed: dict | None, boom: bool = False) -> None:
        self.parsed, self.boom = parsed, boom

    def day(self, day: str):
        if self.boom:
            raise RuntimeError("読めない")
        return self.parsed


class Handler:
    def __init__(self) -> None:
        self.sent = None

    def send_json(self, status, body) -> None:
        self.sent = (status, json.loads(json.dumps(body)))


def snapshot(home: Path) -> dict:
    return {str(p.relative_to(home)): p.read_bytes() for p in sorted(home.rglob("*")) if p.is_file()}


def check_shape() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        write_day(home, [
            row("20261207-073433-w.m4a", 45.514, [("n:687", 0.5431), ("n:933", 0.241), ("me", 0.2), ("n:5", 0.1)]),
            row("20261207-073433-w.m4a", 50.0, []),  # 候補なし → 出さない
            row("20261207-073433-w.m4a", 52.0, [("n:933", 0.3), ("n:687", 0.6)]),  # 並びが逆 → 点の順に
            row("a.m4a", 3.0, [("n:687", 0.62), ("n:5", 0.4)], decided=True, person="n:687"),
            row("a.m4a", 4.0, [("n:5", 0.7), ("n:687", 0.61)], decided=True, person="n:687"),  # 決めた人を前へ
            row("a.m4a", 5.0, [("me", 0.71), ("n:5", 0.2)], decided=True, person="me"),
            row("a.m4a", 6.0, [("u:9", 0.9), ("n:5", "x"), ("n:5", 0.3), ("n:5", 0.29), ("n:6", float("nan")),
                               ("n: 7", 0.5), (None, 0.5)]),  # おかしな候補は捨てる
            row(None, 7.0, [("n:5", 0.5)]),  # 録音の名前が無い → 出さない
            row("a.m4a", None, [("n:5", 0.5)]),  # 位置が無い → 出さない
            "こわれた行",
        ])
        before = snapshot(home)
        status, body = s68cands.read(home, DAY)
        failed += say(status == 200 and body.get("available") is True and body.get("day") == DAY
                      and body.get("generated_at") == "2026-12-08T03:47:19+09:00", "200・available・day・generated_at")
        lines = body["lines"]
        failed += say(len(lines) == 6, f"候補のある行だけ（6 行。出たのは {len(lines)}）")
        first = lines[0]
        failed += say(first["audio"] == "20261207-073433-w.m4a" and first["offset"] == 45.51,
                      "行の決め手は audio と offset（小数 2 けた）")
        failed += say([c["id"] for c in first["cands"]] == ["687", "933", "me"] and len(first["cands"]) == 3,
                      "候補は上位 3・id はアプリの speakerID（n:687 → 687・me はそのまま）")
        failed += say(first["cands"][0] == {"person": "n:687", "id": "687", "score": 0.543} and first["decided"] is False,
                      "点は小数 3 けた・決めていない行は decided なし（false）")
        failed += say([c["id"] for c in lines[1]["cands"]] == ["687", "933"], "候補は点の高い順")
        failed += say(lines[2]["decided"] is True and lines[2]["cands"][0] == {"person": "n:687", "id": "687", "score": 0.62,
                                                                               "decided": True},
                      "決めた行は 1 位に decided: true")
        failed += say([c["id"] for c in lines[3]["cands"]] == ["687", "5"] and lines[3]["cands"][0].get("decided") is True
                      and "decided" not in lines[3]["cands"][1], "決めた人は点が 2 位でも 1 位に出す")
        failed += say(lines[4]["cands"][0]["id"] == "me" and lines[4]["cands"][0].get("decided") is True,
                      "自分に決めた行も渡す（出さないかはアプリが決める）")
        failed += say([c["id"] for c in lines[5]["cands"]] == ["5"] and lines[5]["cands"][0]["score"] == 0.3,
                      "おかしな候補（u:・点が数でない・NaN・空白入り・同じ人の 2 回目）は捨てる")
        failed += say(all("line_time" not in x for x in lines), "記録が無ければ line_time は付けない")
        failed += say(snapshot(home) == before, "読むだけ（ファイルを増やさない・変えない）")
    return failed


def check_empty() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        status, body = s68cands.read(home, DAY)
        failed += say(status == 200 and body.get("available") is True and body.get("lines") == [],
                      "ファイルが無い日は空で 200")
        failed += say(not (home / s68cands.FOLDER).exists(), "無い日を読んでもフォルダを作らない")
        for bad in ("2026-12-7", "", "../x", "2026-12-07/../../a", None):
            status, body = s68cands.read(home, bad)
            failed += say(status == 400 and "error" in body, f"日の形が違えば 400（{bad!r}）")
        folder = home / s68cands.FOLDER
        folder.mkdir()
        (folder / f"{DAY}.json").write_text("{こわれた", encoding="utf-8")
        failed += say(s68cands.read(home, DAY) == (200, dict(s68cands.read(Path(tmp) / "none", DAY)[1])),
                      "壊れたファイルは空で 200")
        write_day(home, [row("a.m4a", 1.0, [("n:5", 0.5)])], extra={"day": "2026-12-06"})
        failed += say(s68cands.read(home, DAY)[1]["lines"] == [], "中身の日が違えば空")
        write_day(home, [row("a.m4a", 1.0, [("n:5", 0.5)])], extra={"lines": {"x": 1}})
        failed += say(s68cands.read(home, DAY)[1]["lines"] == [], "lines が並びでなければ空")
    return failed


def check_times() -> int:
    failed = 0
    ms = int(datetime.datetime(2026, 12, 6, 22, 35, 18, 510000, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    parsed = {"conversations": [{"lines": [
        {"audio": "a.m4a", "offset": 3.004, "time": ms, "text": "x"},
        {"audio": "a.m4a", "offset": 4.0, "time": "2026-12-06T22:35:20.000Z", "text": "y"},
        {"audio": "b.m4a", "offset": 3.0, "time": ms + 1000, "text": "z"},
        {"audio": None, "offset": 3.0, "time": ms},
        "こわれた行",
    ]}, "こわれた会話"]}
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        write_day(home, [row("a.m4a", 3.0, [("n:5", 0.5)]), row("a.m4a", 4.0, [("n:5", 0.5)]),
                         row("a.m4a", 9.0, [("n:5", 0.5)])])
        lines = s68cands.read(home, DAY, FakeStore(parsed))[1]["lines"]
        failed += say(lines[0].get("line_time") == "2026-12-06T22:35:18.510Z",
                      "記録の時刻（ミリ秒の数）を ISO 8601・UTC・ミリ秒で添える（/speaker-check と同じ書き方）")
        failed += say(lines[1].get("line_time") == "2026-12-06T22:35:20.000Z", "時刻が文字ならそのまま")
        failed += say("line_time" not in lines[2], "記録に無い行は line_time なし（候補は返す）")
        got = s68cands.read(home, DAY, FakeStore(None, boom=True))
        failed += say(got[0] == 200 and len(got[1]["lines"]) == 3, "記録が読めなくても候補は返す")
        failed += say(s68cands.iso_ms(ms) == records.iso_ms(ms), "時刻の書き方は records.iso_ms と同じ")
    return failed


def check_http() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        write_day(home, [row("a.m4a", 3.0, [("n:5", 0.5)])])
        h = Handler()
        s68cands.http_get(h, f"day={DAY}", home)
        failed += say(h.sent[0] == 200 and len(h.sent[1]["lines"]) == 1, "http_get: day を読んで 200")
        h = Handler()
        s68cands.http_get(h, "", home)
        failed += say(h.sent[0] == 400, "http_get: day が無ければ 400")
        h = Handler()
        s68cands.http_get(h, "day=2026-12-01", home)
        failed += say(h.sent == (200, s68cands.read(home, "2026-12-01")[1]), "http_get: 無い日は空で 200")
    failed += say(s68cands.features() == ["voicecands"] and s68cands.GETS == ("/voice-cands",), "features と GETS")
    src = (Path(__file__).resolve().parent / "lifelog_pc.py").read_text(encoding="utf-8")
    route = src.find("if path in s68cands.GETS:")
    gate = src.find('self.send_json(404, {"error": "not found"})', src.find("def do_GET"))
    block = src[route:route + 400]
    failed += say(0 < route < gate, "lifelog_pc.py: /voice-cands は 404 の一覧より前")
    failed += say("if self.authorized():" in block and "s68cands.http_get(self, url.query, HOME, App.records)" in block,
                  "lifelog_pc.py: 合言葉を通してから呼ぶ")
    failed += say(re.search(r"^import s68cands\b", src, re.M) is not None and "found.extend(s68cands.features())" in src,
                  "lifelog_pc.py: 普通の import（exe に入る）と features")
    failed += say("__import__" not in (Path(__file__).resolve().parent / "s68cands.py").read_text(encoding="utf-8"),
                  "s68cands.py は動的な import を使わない")
    return failed


def check_real_shape() -> int:
    """s65night が書く本物の形を読めるか（作り物の声で 1 日回す。軽い）"""
    failed = 0
    try:
        import numpy as np

        import s65night
    except Exception as error:  # noqa: BLE001
        return say(False, f"s65night を読み込めません: {type(error).__name__}")
    rng = np.random.default_rng(3)
    dim = 16
    people = {p: v / np.linalg.norm(v) for p, v in (("me", rng.normal(size=dim)), ("n:687", rng.normal(size=dim)))}
    book = {"any": {p: [v] for p, v in people.items()}}
    t0 = datetime.datetime(2026, 12, 7, 7, 34, 33, tzinfo=datetime.timezone.utc)
    lines, vectors = [], {}
    for i in range(12):
        who = "me" if i % 2 else "n:687"
        start, end = 1.0 + i * 5, 5.0 + i * 5
        when = (t0 + datetime.timedelta(seconds=start)).isoformat().replace("+00:00", "Z")
        lines.append({"audio": "20261207-073433-w.m4a", "offset": start, "end": end, "time": when, "text": "あいうえお",
                      "speaker": "自分" if who == "me" else "見本", "speakerID": "me" if who == "me" else "687"})
        vectors[f"20261207-073433-w.m4a|{start:.2f}|{end:.2f}"] = people[who] + rng.normal(size=dim) * 0.05
    parsed = {"conversations": [{"start": lines[0]["time"], "end": lines[-1]["time"], "lines": lines}]}

    class Store:
        def day(self, day):
            return parsed

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        original = s65night._vectors
        s65night._vectors = lambda h, d: vectors
        try:
            counts = s65night.run_day(home, Store(), DAY, book, {})
        finally:
            s65night._vectors = original
        failed += say(counts is not None and (home / s65night.FOLDER / f"{DAY}.json").exists(),
                      "s65night.run_day が作り物の 1 日を書いた")
        failed += say(s68cands.FOLDER == s65night.FOLDER, "置き場所の名前が s65night と同じ")
        body = s68cands.read(home, DAY)[1]
        got = body["lines"]
        failed += say(len(got) > 0 and all(x["audio"] == "20261207-073433-w.m4a" and isinstance(x["offset"], float)
                                           and 1 <= len(x["cands"]) <= 3 for x in got),
                      f"本物の形を読める（{len(got)} 行）")
        wrote = json.loads((home / s65night.FOLDER / f"{DAY}.json").read_text(encoding="utf-8"))
        decided = [r for r in wrote["lines"] if r["decided"]]
        mine = {(x["audio"], x["offset"]): x for x in got}
        ok = all(mine[(r["audio"], r["offset"])]["cands"][0] == dict(mine[(r["audio"], r["offset"])]["cands"][0],
                                                                    id=s68cands.person_id(r["person"]), decided=True)
                 for r in decided)
        failed += say(bool(decided) and ok, f"決めた行（{len(decided)}）は決めた人が 1 位で decided")
    return failed


def run_all() -> int:
    failed = 0
    failed += check_shape()
    failed += check_empty()
    failed += check_times()
    failed += check_http()
    failed += check_real_shape()
    return failed


def main() -> int:
    failed = run_all()
    print(("NG の数: " + str(failed)) if failed else "s68 声の候補をアプリへ: 全部 OK", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
