"""2026-12-04（s53）: 夜の Opus の点検（s53opus.py）を確かめる。本物の HOME・母艦・定額の枠は使わない。

    python pc/v53checks_opus.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）

- テレビの印: 範囲を行に広げ、まだ印が無く・自分でも名前のある人でもない行だけ。種類は アプリの種類に寄せる
- 約束: Opus が keep false とした候補だけを GET /promises-now から外す（台帳は消さない）
- 職場の会話は、約束の設定の work がオンのときだけ渡す
- 「自分」の札が付いた別の人の声は、札を外してから Opus に渡す（notme の一覧。記録のファイルは変えない）
- 夜: 1 晩 1 日・定額の枠がだめな晩は次の晩にまた・"s53_opus": false で止まる・quality には数だけ
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import notme  # noqa: E402
import promises  # noqa: E402
import records  # noqa: E402
import s29pc  # noqa: E402
import s53opus as O  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text if ok or not detail else f"{text}（{detail[:300]}）")


TODAY = datetime.date(2026, 12, 4)
SECRET = "秘"


def _line(sec: int, sid, speaker, text: str, media=None) -> dict:
    at = datetime.datetime(2026, 12, 3, 7, 0, tzinfo=datetime.timezone.utc) + datetime.timedelta(seconds=sec)
    out = {"time": at.isoformat(timespec="milliseconds").replace("+00:00", "Z"), "text": SECRET + text}
    if sid:
        out["speakerID"] = sid
    if speaker:
        out["speaker"] = speaker
    if media:
        out["media"] = media
    return out


def _day() -> dict:
    home = [_line(0, "100", "人物100", "ニュースです"),         # L1
            _line(1, "101", "人物101", "天気です"),             # L2
            _line(2, "me", "自分", "これ見て"),                 # L3 自分は付けない
            _line(3, None, None, "CM です"),                    # L4 名前なしは付ける
            _line(4, "7", "見本花子", "へえ"),                  # L5 名前のある人は付けない
            _line(5, None, "テレビ", "前から印", media="テレビ")]  # L6 印つきはそのまま
    work = [_line(100, "60", "人物60", "仕事の話")]
    return {"conversations": [{"place": "自宅", "start": "2026-12-03T16:00", "lines": home},
                              {"place": "職場", "start": "2026-12-03T18:00", "lines": work}]}


def _world(work: bool = False) -> Path:
    home = Path(tempfile.mkdtemp(prefix="v53-")) / "home"
    (home / "records").mkdir(parents=True)
    (home / "records" / "2026-12-03.json").write_text(json.dumps(_day(), ensure_ascii=False), encoding="utf-8")
    (home / "records" / "2026-12-02.json").write_text(json.dumps(_day(), ensure_ascii=False), encoding="utf-8")
    now = datetime.datetime(2026, 12, 4, 9, 0, tzinfo=datetime.timezone.utc).timestamp()
    items = [{"id": "p1", "day": "2026-12-03", "what": "資料を送る", "who": "自分", "quote": "送ります", "created": now - 3600},
             {"id": "p2", "day": "2026-12-03", "what": "動画のセリフ", "who": "?", "quote": "見せて", "created": now - 3600},
             {"id": "p3", "day": "2026-12-03", "what": "職場の約束", "who": "自分", "quote": "やります", "work": True,
              "created": now - 3600}]
    (home / "promises").mkdir()
    (home / "promises" / "state.json").write_text(json.dumps(
        {"settings": {"on": True, "claude": True, "work": work, "hide_body": False}, "items": items}, ensure_ascii=False),
        encoding="utf-8")
    return home


def _ask(log: list):
    def ask(system, prompt):
        log.append(prompt)
        todos = [{"id": "T1", "keep": True}, {"id": "T2", "keep": False}, {"id": "T9", "keep": False}]
        return json.dumps({"media": [{"from": "L1", "to": "L6", "kind": "テレビ"}, {"from": "L99", "to": "L100", "kind": "動画"}],
                           "todos": todos}, ensure_ascii=False), "opus", 1.0
    return ask


def check_parts() -> int:
    failed = 0
    mat = O.material(_day(), work_ok=False)
    body = "\n".join(mat["body"])
    failed += say(len(mat["ids"]) == 6 and mat["skipped_work"] == 1 and "仕事の話" not in body,
                  "職場の会話は、約束の設定の work がオンでなければ渡さない", f"{mat['skipped_work']} {len(mat['ids'])}")
    failed += say(len(O.material(_day(), work_ok=True)["ids"]) == 7, "work がオンなら職場の会話も渡す")
    marks = O.marks_from({"media": [{"from": "L1", "to": "L6", "kind": "ゲーム"}, {"from": "L2", "to": "L1", "kind": "テレビ"},
                                    {"from": "L50", "to": "L51"}]}, mat["ids"])
    times = [m["time"] for m in marks]
    failed += say(len(marks) == 3 and times == [mat["ids"]["L1"]["time"], mat["ids"]["L2"]["time"], mat["ids"]["L4"]["time"]]
                  and marks[0]["kind"] == "動画",
                  "範囲を行に広げ、人物N・名前なしの行だけ（自分・名前のある人・印つきは外す）。ゲームは動画に寄せる", f"{marks}")
    many = {"media": [{"from": "L1", "to": "L6", "kind": "テレビ"}]}
    keep = O.MAX_MARKS
    try:
        O.MAX_MARKS = 2
        failed += say(O.marks_from(many, mat["ids"]) == [], "多すぎる答えは使わない")
    finally:
        O.MAX_MARKS = keep
    drop, answered = O.drops_from({"todos": [{"id": "T1", "keep": True}, {"id": "T2", "keep": False}, {"id": "T7", "keep": False},
                                             {"id": "T3"}]}, {"T1": "p1", "T2": "p2", "T3": "p3"})
    failed += say(drop == ["p2"] and answered == 3, "keep が false の候補だけ落とす（答えの無い・知らない T は落とさない）",
                  f"{drop} {answered}")
    return failed


def check_nightly() -> int:
    failed = 0
    home = _world()
    asked, written = [], {}

    def update_day(h, day, values):
        written.setdefault(day, {}).update(values)

    got = O.nightly(home, None, TODAY, {}, update_day, _ask(asked))
    failed += say(list(got) == ["2026-12-03"] and len(asked) == 1, "1 晩 1 日（昨日から）", f"{got}")
    failed += say("動画のセリフ" in asked[0] and "職場の約束" not in asked[0], "約束の候補を渡す（職場の約束は work オンのときだけ）")
    q = json.dumps(written, ensure_ascii=False)
    failed += say(SECRET not in q and "資料" not in q and written["2026-12-03"]["s53_opus"]["marks"] == 3
                  and written["2026-12-03"]["s53_opus"]["dropped"] == 1, "quality には数だけ", q[:200])
    got = O.nightly(home, None, TODAY, {}, update_day, _ask(asked))
    failed += say(list(got) == ["2026-12-02"] and len(asked) == 2, "次の晩は残りの日")
    failed += say(O.nightly(home, None, TODAY, {}, update_day, _ask(asked)) == {} and len(asked) == 2, "同じ日は 2 度聞かない")

    fd = O.feed(home, {}, TODAY)
    ids = {i["id"] for i in fd["items"]}
    failed += say(fd["available"] and len(fd["items"]) == 6 and all(i["kind"] == "テレビ" and i["line_time"].endswith("Z") for i in fd["items"])
                  and len(ids) == 6, "GET /media-marks: 2 日ぶんの印（日と行の時刻・種類）", f"{fd}")
    failed += say(O.feed(home, {"s53_opus": False}, TODAY)["available"] is False and O.dropped(home, {"s53_opus": False}, TODAY) == set(),
                  "\"s53_opus\": false で受け口の効き目も止まる")
    failed += say(O.dropped(home, {}, TODAY) == {"p2"}, "外す約束の id")

    clock = lambda: datetime.datetime(2026, 12, 4, 9, 0, tzinfo=datetime.timezone.utc).timestamp()  # noqa: E731
    w = promises.Watcher(home, lambda: None, lambda: None, lambda s: None, lambda: {}, clock=clock)
    shown = [i["id"] for i in w.now_items()["items"]]
    failed += say(sorted(shown) == ["p1", "p3"], "GET /promises-now から Opus が落とした候補を外す（台帳には残す）", f"{shown}")
    w2 = promises.Watcher(home, lambda: None, lambda: None, lambda s: None, lambda: {"s53_opus": False}, clock=clock)
    failed += say(sorted(i["id"] for i in w2.now_items()["items"]) == ["p1", "p2", "p3"], "止めれば今までどおり全部出す")
    failed += say(len(json.loads((home / "promises" / "state.json").read_text(encoding="utf-8"))["items"]) == 3, "台帳は消さない")

    home2 = _world()

    def broken(system, prompt):
        raise RuntimeError("枠切れ")

    got = O.nightly(home2, None, TODAY, {}, None, broken)
    failed += say(got["2026-12-03"]["status"] == "sub_failed" and O.feed(home2, {}, TODAY)["items"] == [],
                  "定額の枠がだめなら何も出さない", f"{got}")
    got = O.nightly(home2, None, TODAY, {}, None, _ask([]))
    failed += say(got.get("2026-12-03", {}).get("status") == "ok", "次の晩にまた聞く", f"{got}")
    failed += say(O.nightly(home2, None, TODAY, {"s53_opus": False}, None, _ask([])) == {}, "\"s53_opus\": false で夜の段も止まる")
    failed += say(SECRET not in O.summary(got) and "テレビの印" in O.summary(got), "ログの 1 行は数だけ", O.summary(got))
    failed += say("/media-marks" in s29pc.GETS and "mediamarks" in s29pc.features(), "受け口と features")
    return failed


def check_relabel() -> int:
    """声が本人と違う行の「自分」を外してから聞く（2026-12-26）。一覧の時刻は数・記録のファイルの時刻は文字"""
    failed = 0
    plain, asked = _world(), []
    O.run_day(plain, None, "2026-12-03", _ask(asked))
    before = asked[0]
    failed += say("L3 " in before and "自分: 秘これ見て" in before, "一覧の無い日は、今までどおり「自分」のまま渡す")
    row = _day()["conversations"][0]["lines"][2]
    home = _world()
    source = (home / "records" / "2026-12-03.json").read_bytes()
    (home / notme.FOLDER).mkdir()
    (home / notme.FOLDER / "2026-12-03.json").write_text(json.dumps(
        {"version": 1, "off": [[records.parse_time(row["time"], "time"), 0.01]]}), encoding="utf-8")
    got = O.run_day(home, None, "2026-12-03", _ask(asked))
    after = asked[1]
    failed += say("自分: 秘これ見て" not in after and "?: 秘これ見て" in after, "一覧にある行は「自分」と書かずに渡す")
    failed += say(after.replace("?: 秘これ見て", "自分: 秘これ見て") == before, "ほかの行は 1 字も変わらない")
    failed += say(got["off_used"] is True and got["off_lines"] == 1 and O.counts(got)["off_lines"] == 1,
                  "一覧を使ったかと、外した行の数だけを残す", f"{got.get('off_used')} {got.get('off_lines')}")
    failed += say(len(got["marks"]) == 3 and row["time"] not in [m["time"] for m in got["marks"]],
                  "外した行にテレビの印は付けない（アプリの札は「自分」のまま）", f"{got['marks']}")
    failed += say((home / "records" / "2026-12-03.json").read_bytes() == source, "記録のファイルは変えない")
    (home / "config.json").write_text(json.dumps({"not_me": {"enabled": False}}), encoding="utf-8")
    got = O.run_day(home, None, "2026-12-03", _ask(asked))
    failed += say(asked[2] == before and got["off_used"] is False and got["off_lines"] == 0, "not_me を止めると、元の札に戻る")
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_parts, check_nightly, check_relabel):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    print(f"v53checks_opus: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
