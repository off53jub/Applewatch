"""2026-12-05（s58）: 名前のヒント（s58hints.py）・音の印でテレビの声（s58sound.py）・約束の多数決（s58vote.py）を確かめる。
本物の HOME・母艦・Claude は使わない（作り物の名前・作り物の記録・作り物の Claude）。

    python pc/v58checks_text.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）
"""

from __future__ import annotations

import datetime
import inspect
import json
import re
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import promises  # noqa: E402
import s29pc  # noqa: E402
import s58hints as H  # noqa: E402
import s58sound as S  # noqa: E402
import s58vote as V  # noqa: E402
from v6checks import say as _say  # noqa: E402

HERE = Path(__file__).resolve().parent


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text if ok or not detail else f"{text}（{str(detail)[:300]}）")


# MARK: - 5 名前のヒント

INDEX = """# 人物の対応表

## 本人

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| 見本自分(じぶん) | 自分(me) | jibun | 見本自分 | - | 本人 |

## 友人

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| 架空一郎 | 架空(12) | kaku ichiro | 架空一郎 | いっちゃん、架空くん | 記録から |
| テスト花子 | - | ハナコ123 | テスト花子 | てすとちゃん | 本人確認 |
| ダミー太郎 | - | ダミタロ | - | - | 記録から |
| ママ | - | 母 | - | - | 本人確認 |
| 見本次郎 | - | - | - | - | 記録から |
| 予備三郎 | - | - | - | - | 記録から |
"""


def _base(folder: Path) -> Path:
    base = folder / "mother"
    (base / "state").mkdir(parents=True)
    (base / "state" / "people-index.md").write_text(INDEX, encoding="utf-8")
    cal = base / "archive" / "calendar" / "2026" / "12"
    cal.mkdir(parents=True)
    (cal / "05.md").write_text("# 予定 2026-12-05\n\n## 予定\n\n- 10:00 - 11:00  ママと電話\n- 18:00 - 20:00  架空くんと夕食\n",
                               encoding="utf-8")
    line = base / "archive" / "line" / "2026" / "12"
    line.mkdir(parents=True)
    (line / "05.md").write_text("# 2026-12-05 LINE\n\n## ダミタロ\n\n- **10:00** ダミタロ: 見本の文\n- **10:01** jibun: 見本の文\n",
                                encoding="utf-8")
    (line / "04.md").write_text("# 2026-12-04 LINE\n\n## ハナコ123\n\n- **09:00** ダミタロ: 見本の文\n", encoding="utf-8")
    ledger = {"days": {
        "2026-11-01": {"items": [{"person": "予備三郎"}]},                     # 14 日より前
        "2026-11-25": {"items": [{"person": "見本次郎"}, {"person": "見本次郎"}]},
        "2026-12-01": {"items": [{"person": "てすとちゃん"}, {"person": "知らない人"}]},
    }}
    (base / "state" / "met_ledger.json").write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
    return base


def check_hints() -> int:
    failed = 0
    people = H.index(INDEX)
    names = [p["name"] for p in people]
    failed += say("見本自分" not in names and "架空一郎" in names and "ママ" in names and len(names) == 6,
                  "表: 本人の行と見出しの行は読まない・呼び名はかっこを外す", f"{names}")
    ichiro = next(p for p in people if p["name"] == "架空一郎")
    failed += say({"架空", "いっちゃん", "架空くん", "kakuichiro"} <= ichiro["aliases"] and "記録から" not in ichiro["aliases"],
                  "表: アプリ・LINE・人物ノート・別名の列を別名に（確度の列は見ない）", f"{sorted(ichiro['aliases'])}")
    failed += say(H.too_short("ママ") and not H.too_short("架空一郎") and not H.too_short("テスト花子") and not H.too_short("響子"),
                  "かなだけの 2 字の呼び名は足さない（漢字の 2 字は足す）")
    with tempfile.TemporaryDirectory() as folder:
        base = _base(Path(folder))
        got = H.day_names(base, "2026-12-05")
        failed += say(got["names"] == ["架空一郎", "ダミー太郎", "テスト花子", "見本次郎"],
                      "並び: 予定 → LINE（多い順）→ 会った人（14 日・多い順）・同じ人は 1 回・ママは外す", f"{got}")
        failed += say(H.day_names(base, "2026-12-05", cap=2)["names"] == ["架空一郎", "ダミー太郎"], "CAP 人まで")
        failed += say(H.day_names(base, "2026-12-03")["names"] == ["見本次郎", "テスト花子"],
                      "予定も LINE も無い日は、会った人だけ（その日より後の分は見ない）",
                      f"{H.day_names(base, '2026-12-03')}")
        epoch = datetime.datetime(2026, 12, 5, 12, 0).timestamp()
        base_hints = [f"基本語{i}" for i in range(25)]
        out, n = H.add(base_hints, epoch, base, {})
        failed += say(out[:25] == base_hints and out[25:] == ["架空一郎", "ダミー太郎", "テスト花子", "見本次郎"] and n == 4,
                      "今のヒントは消さず・並びも変えず、後ろに名前を足す（既定はオン）", f"{out[25:]}")
        out, n = H.add([f"基本語{i}" for i in range(38)], epoch, base, {})
        failed += say(len(out) == 40 and n == 2, "全体が 40 語になるまでしか足さない", f"{len(out)} {n}")
        out, n = H.add([f"基本語{i}" for i in range(45)], epoch, base, {})
        failed += say(len(out) == 45 and n == 0, "40 語を越えていれば足さない（今のヒントは削らない）")
        out, n = H.add(["テスト 花子", "基本語"], epoch, base, {})
        failed += say(out.count("テスト花子") == 0 and n == 3, "すでにある名前は重ねない（空白の違いも同じ）", f"{out}")
        failed += say(H.add(base_hints, epoch, base, {"s58_people_hints": False}) == (base_hints, 0),
                      "\"s58_people_hints\": false で止まる")
        failed += say(H.add(base_hints, None, base, {}) == (base_hints, 0) and H.add(base_hints, epoch, None, {}) == (base_hints, 0),
                      "時刻・母艦が分からなければ前のまま")
        failed += say(H.add(base_hints, epoch, Path(folder) / "none", {}) == (base_hints, 0), "母艦が読めなければ前のまま")
    src = (HERE / "lifelog_pc.py").read_text(encoding="utf-8")
    body = src[src.find("def place_hints_for"):src.find("def find_voice")]
    failed += say("s58hints.add(" in body and body.rfind("s58hints.add(") > body.rfind("s32pwork.add_hints("),
                  "place_hints_for の最後で名前を足す（judge には渡さない）")
    failed += say("s58hints" not in src[src.find("def judge_job"):src.find("def judge_job") + 600], "judge に名前を渡さない")
    return failed


# MARK: - 6 音の印

T0 = datetime.datetime(2026, 12, 5, 0, 0, tzinfo=datetime.timezone.utc)


def _ln(sec: float, sid=None, speaker=None, sound=None, text="見本の文", media=None) -> dict:
    out = {"time": (T0 + datetime.timedelta(seconds=sec)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
           "text": text}
    if sid:
        out["speakerID"] = sid
    if speaker:
        out["speaker"] = speaker
    if sound:
        out["sound"] = sound
    if media:
        out["media"] = media
    return out


def _tv(start: float, n: int = 12, sid="105", speaker="人物5", sound="音楽", every: float = 10.0) -> list[dict]:
    return [_ln(start + i * every, sid if i % 3 else None, speaker if i % 3 else None, sound if i < n - 2 else None)
            for i in range(n)]


def _day() -> dict:
    # 1 家・テレビ（12 行・120 秒・音楽 10 行）
    a = {"place": "たぶん自宅", "lines": _tv(0)}
    # 2 職場は見ない
    b = {"place": "職場", "lines": _tv(1000)}
    # 3 本人とよく言い交わす声（人物7）は、音楽が流れていても付けない
    talk = []
    for i in range(10):
        talk.append(_ln(2000 + i * 20, "me", "自分", None))
        talk.append(_ln(2005 + i * 20, "107", "人物7", None))
    c = {"place": "自宅", "lines": talk + [_ln(3000 + i * 10, "107", "人物7", "音楽") for i in range(12)]}
    # 4 GAP で切れて、どちらも短い
    d = {"place": "自宅", "lines": _tv(5000, n=8) + _tv(5200, n=8)}
    # 5 本人の行・名前のある人の行で切れる／本人の直後 8 秒の行は付けない
    e_lines = _tv(7000) + [_ln(7125, "me", "自分", "音楽")] + [_ln(7130 + i * 10, None, None, "拍手・笑い") for i in range(12)]
    e = {"place": "自宅", "lines": e_lines}
    f = {"place": "自宅", "lines": _tv(9000, n=6) + [_ln(9065, "21", "テスト花子", "音楽")] + _tv(9070, n=6)}
    return {"conversations": [a, b, c, d, e, f]}


def check_sound() -> int:
    failed = 0
    data = _day()
    got = S.marks_for_day(data)
    times = {m["time"] for m in got["marks"]}
    a_times = {ln["time"] for ln in data["conversations"][0]["lines"]}
    failed += say(a_times <= times, "家で音楽の印が続き、本人と言い交わさない所に印", f"{len(times & a_times)}/{len(a_times)}")
    failed += say(not ({ln["time"] for ln in data["conversations"][1]["lines"]} & times), "職場は見ない")
    failed += say(not ({ln["time"] for ln in data["conversations"][2]["lines"]} & times),
                  "本人とよく言い交わす声の続きは付けない（言い交わす度合い）")
    failed += say(not ({ln["time"] for ln in data["conversations"][3]["lines"]} & times), "GAP で切れた短い続きは付けない")
    e = data["conversations"][4]["lines"]
    me_time = e[12]["time"]
    after = e[13]["time"]
    failed += say(me_time not in times and after not in times and e[14]["time"] in times,
                  "本人の行は付けない・本人の直後 8 秒の行も付けない")
    kinds = {m["kind"] for m in got["marks"] if m["time"] in {x["time"] for x in e[13:]}}
    failed += say(kinds == {"テレビ"} and {m["kind"] for m in got["marks"] if m["time"] in a_times} == {"放送"},
                  "笑いの多い続きは「テレビ」・ほかは「放送」", f"{kinds}")
    failed += say(not ({ln["time"] for ln in data["conversations"][5]["lines"]} & times),
                  "名前のある人の行で切れて短くなった続きは付けない・名前のある人の行は付けない")
    marked_lines = [ln for c in data["conversations"] for ln in c["lines"] if ln["time"] in times]
    failed += say(all(ln.get("speakerID") != "me" and not (ln.get("speaker") and not str(ln["speaker"]).startswith("人物"))
                      for ln in marked_lines), "自分・名前のある人の行には決して付けない")
    with_media = _day()
    for ln in with_media["conversations"][0]["lines"][:3]:
        ln["media"] = "テレビ"
    got2 = {m["time"] for m in S.marks_for_day(with_media)["marks"]}
    failed += say(not ({ln["time"] for ln in with_media["conversations"][0]["lines"][:3]} & got2)
                  and with_media["conversations"][0]["lines"][5]["time"] in got2, "すでに印のある行には付けない（続きには数える）")
    big = {"conversations": [{"place": "自宅", "lines": _tv(0, n=S.MAX_MARKS + 20, every=1.0)}]}
    failed += say(S.marks_for_day(big)["marks"] == [], "1 日の上限を越える答えは出さない")
    failed += say(S.marks_for_day({}) == {"marks": [], "runs": 0, "lines": 0} and S.marks_for_day({"conversations": [None, 3]})["marks"] == [],
                  "おかしな記録でも落ちない")

    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        (home / "records").mkdir()
        (home / "records" / "2026-12-05.json").write_text(json.dumps(_day(), ensure_ascii=False), encoding="utf-8")
        first = data["conversations"][0]["lines"][1]["time"]
        (home / "s53").mkdir()
        (home / "s53" / "2026-12-04.json").write_text(json.dumps({"status": "ok", "marks": [{"time": "2026-12-04T01:00:00.000Z", "kind": "動画"}]}),
                                                      encoding="utf-8")
        (home / "s53" / "2026-12-05.json").write_text(json.dumps({"status": "ok", "marks": [{"time": first, "kind": "テレビ"}]}),
                                                      encoding="utf-8")
        today = datetime.date(2026, 12, 5)
        feed = S.merged_feed(home, {}, today)
        items = feed["items"]
        ids = [x["id"] for x in items]
        same = [x for x in items if x["id"] == f"2026-12-05|{first}"]
        failed += say(feed["available"] and len(ids) == len(set(ids)) and len(same) == 1 and same[0]["source"] == "opus"
                      and same[0]["kind"] == "テレビ" and any(x["source"] == "rule" for x in items)
                      and any(x["day"] == "2026-12-04" and x["source"] == "opus" for x in items),
                      "GET /media-marks: Opus の印に決まりの印を足す（同じ行は Opus を残す・id は 日|時刻）", f"{len(items)}")
        failed += say(all(set(x) == {"id", "day", "line_time", "kind", "source"} and x["kind"] in ("テレビ", "動画", "ラジオ・音楽", "放送")
                          for x in items), "形は s53 と同じ（source を足しただけ）・種類はアプリの 4 種")
        off = S.merged_feed(home, {"s58_sound_marks": False}, today)
        failed += say(all(x.get("source") is None for x in off["items"]) and len(off["items"]) == 2,
                      "\"s58_sound_marks\": false なら s53 の答えのまま", f"{off}")
        only = S.merged_feed(home, {"s53_opus": False}, today)
        failed += say(only["available"] and only["items"] and all(x["source"] == "rule" for x in only["items"]),
                      "s53 を止めても、決まりの印は出す")
        failed += say(S.merged_feed(None, {}, today)["available"] is False, "HOME が無ければ s53 と同じ答え")
        t = time.time()
        S.items(home, today)
        failed += say(time.time() - t < 0.5, "記録が変わらなければ前の答えを使う")
        failed += say("見本の文" not in json.dumps(feed, ensure_ascii=False), "文は渡さない")
    failed += say("s58sound.merged_feed" in inspect.getsource(s29pc.http_get) and "/media-marks" in s29pc.GETS,
                  "s29pc の GET /media-marks は合わせた答えを返す")
    return failed


# MARK: - 8 約束の多数決


class FakeLedger:
    def __init__(self) -> None:
        self.calls = 0
        self.usd = 0.0

    def day_calls(self, day, purpose):
        return self.calls if purpose == V.VOTE_PURPOSE else 0

    def day_usd(self, day, purpose):
        return self.usd if purpose == V.VOTE_PURPOSE else 0.0


class FakeClaudeError(Exception):
    def __init__(self, status: int, message: str = "") -> None:
        super().__init__(message)
        self.status = status


def fake_claude(cap=0.03, ok=True, gate=None):
    return SimpleNamespace(available=lambda: ok, purpose_gate=lambda p, *a, **k: gate, today=lambda *a: "2026-12-05",
                           LEDGER=FakeLedger(), today_cap=lambda p, config=None, day=None: cap,
                           ClaudeError=FakeClaudeError, PURPOSE_OFF=409, now_iso=lambda *a: "2026-12-05T00:00:00Z")


A = {"line": 3, "quote": "金曜までに見積もりを送ります", "kind": "promised", "who": "", "what": "見積もりを送る", "due": ""}
A2 = {"line": 4, "quote": "金曜までに見積もりを送りますね", "kind": "asked", "who": "", "what": "見積もりを送ること", "due": ""}
B = {"line": 9, "quote": "会議室を予約しておきます", "kind": "promised", "who": "", "what": "会議室を予約する", "due": ""}


def _seq(*answers):
    calls = []
    it = iter(answers)

    def again():
        calls.append(1)
        x = next(it)
        if isinstance(x, Exception):
            raise x
        return x
    return again, calls


def check_vote() -> int:
    failed = 0
    failed += say(V.similar("屋台屋 博多劇場 西新宿店", "博多劇場 西新宿店", jac=0.5, ovl=0.8) and not V.similar("店", "店員")
                  and V.norm("[[見本]]（たぶん）口座 開設！") == "見本口座開設", "votelib と同じ比べ方（写し）")
    key, text = (lambda it: it["s"]), (lambda it: it["shop"])
    r1 = [{"s": "a", "shop": "博多劇場 西新宿店"}, {"s": "b", "shop": "コストコ"}]
    r2 = [{"s": "a", "shop": "屋台屋 博多劇場 西新宿店"}, {"s": "c", "shop": "ドン・キホーテ"}]
    r3 = [{"s": "a", "shop": "博多劇場"}, {"s": "b", "shop": "ラーメン二郎"}]
    kept, cl = V.vote([r1, r2, r3], 2, key, text, jac=0.5, ovl=0.8)
    failed += say([x["shop"] for x in kept] == ["博多劇場 西新宿店"] and len(cl) == 4, "votelib と同じ多数決（写し）")
    failed += say(V.promise_same(A, A2) and not V.promise_same(A, B) and not V.promise_same(A, dict(A, line=6))
                  and not V.promise_same(A, dict(A, line="x")), "同じ約束: 行の差 1 以内で quote か what が近い")
    fc = fake_claude()
    again, calls = _seq()
    got, info = V.settle([], again, 0.001, {}, fc)
    failed += say(got == [] and not calls and info["mode"] == "empty", "1 回目が空ならたずね直さない（ふだんの費用のまま）")
    again, calls = _seq([A])
    got, info = V.settle([A], again, 0.001, {"s58_promise_vote": False}, fc)
    failed += say(got == [A] and not calls and info["mode"] == "off", "\"s58_promise_vote\": false で止まる")
    again, calls = _seq([A2, B], [A])
    got, info = V.settle([A, B], again, 0.001, {}, fc)
    failed += say(got == [A, B] and len(calls) == 1 and info == {"mode": "vote", "runs": 2, "dropped": 0},
                  "2 回目が全部そろったら 3 回目は頼まない", f"{info}")
    again, calls = _seq([A2], [A])
    got, info = V.settle([A, B], again, 0.001, {}, fc)
    failed += say(got == [A] and len(calls) == 2 and info["dropped"] == 1, "3 回中 1 回だけのものは外す", f"{got} {info}")
    again, calls = _seq([B], [A2])
    got, info = V.settle([A], again, 0.001, {}, fc)
    failed += say(got == [A] and info["runs"] == 3, "2 回にそろえば、1 回目の形で残す")
    again, calls = _seq(RuntimeError("x"))
    got, info = V.settle([A, B], again, 0.001, {}, fc)
    failed += say(got == [A, B] and info["mode"] == "single", "2 回目が失敗したら 1 回目のまま")
    again, calls = _seq([A], RuntimeError("x"))
    got, info = V.settle([A, B], again, 0.001, {}, fc)
    failed += say(got == [A] and info["runs"] == 2, "3 回目が失敗したら 2 回で決める")
    for label, c in (("今日の上限の残りが足りない", fake_claude(cap=0.002)), ("Claude が使えない", fake_claude(ok=False)),
                     ("用途が止めてある", fake_claude(gate=("stopped", "x")))):
        again, calls = _seq([A], [A])
        got, info = V.settle([A, B], again, 0.001, {}, c)
        failed += say(got == [A, B] and not calls and info["mode"] == "single", f"予算: {label}ならたずね直さない（前のやり方）")
    c = fake_claude()
    c.LEDGER.calls = V.VOTE_DAILY_CALLS - 1
    again, calls = _seq([A], [A])
    got, info = V.settle([A, B], again, 0.001, {}, c)
    failed += say(not calls and info["mode"] == "single", "予算: 1 日のたずね直しの回数の上限")
    c = fake_claude(cap=None)
    again, calls = _seq([A], [A])
    failed += say(V.settle([A], again, 0.001, {}, c)[1]["mode"] == "vote", "上限の無い用途ならたずね直す")
    return failed


class FakeStore:
    def __init__(self) -> None:
        self.days: dict = {}

    def day(self, day):
        return self.days.get(day)


def check_watcher() -> int:
    """promises.Watcher の見回りで、たずね直しの用途・回数・残る数"""
    failed = 0
    real = promises.claude
    fc = fake_claude()
    asked: list[str] = []
    answers: list[dict] = []

    def call(system, prompt, **kw):
        asked.append(kw.get("purpose"))
        return {"data": answers.pop(0) if answers else {"items": []}, "usd": 0.001}

    fc.call = call
    now = time.time()
    now_ms = int(now * 1000)
    day = promises.local_day(now)
    texts = [("テスト花子", "資料はどうなっていますか", "3"), ("自分", "金曜までに見積もりを送りますね", "me"),
             ("テスト花子", "お願いします", "3"), ("自分", "それと会議室を予約しておきます", "me")]
    first = now_ms - 15 * 60_000 - 60_000
    lines = [{"time": first + i * 20_000, "text": t, "speaker": s, "speakerID": sid, "media": None} for i, (s, t, sid) in enumerate(texts)]
    store = FakeStore()
    store.days[day] = {"conversations": [{"start": first, "end": lines[-1]["time"], "lines": lines, "work": False, "media": None}],
                       "summary": {"todos": []}}
    one = {"line": 1, "quote": "金曜までに見積もりを送ります", "kind": "promised", "who": "", "what": "見積もりを送る", "due": ""}
    two = {"line": 3, "quote": "会議室を予約しておきます", "kind": "promised", "who": "", "what": "会議室を予約する", "due": ""}
    logged: list[str] = []
    try:
        promises.claude = fc
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            config = {"task_book_file": str(home / "none.json")}
            w = promises.Watcher(home, lambda: store, lambda: None, logged.append, lambda: config)
            w.set_settings({"on": True, "claude": True, "work": True, "hide_body": False})
            answers[:] = [{"items": [one, two]}, {"items": [one]}, {"items": [one]}]
            result = w.tick()
            items = w.now_items()["items"]
            failed += say(asked == ["promises", "promises-vote", "promises-vote"] and result["kept"] == 1
                          and [i["what"] for i in items] == ["見積もりを送る"],
                          "見回り: 1 回目に項目があれば別の用途で 2 回たずね直し、そろったものだけ残す", f"{asked} {result}")
            failed += say(not any("見積もり" in x or "会議室" in x or "テスト花子" in x for x in logged)
                          and any("たずね直して" in x for x in logged), "記録には数だけ", f"{logged}")
    finally:
        promises.claude = real
    src = inspect.getsource(promises.Watcher._scan)
    failed += say("s58vote.settle(" in src and "VOTE_PURPOSE" in src, "promises の見回りが s58vote を通す")
    return failed


def check_public() -> int:
    """公開のリポジトリ: 本物の鍵の形・電話番号の形を書かない"""
    failed = 0
    for name in ("s58hints.py", "s58sound.py", "s58vote.py", "v58checks_text.py"):
        text = (HERE / name).read_text(encoding="utf-8")
        failed += say(not re.search(r"sk-ant-[0-9A-Za-z_\-]{8,}|\b0\d{1,3}-\d{2,4}-\d{4}\b", text), f"{name}: 鍵・電話番号の形が無い")
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_hints, check_sound, check_vote, check_watcher, check_public):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    print(f"v58checks_text: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
