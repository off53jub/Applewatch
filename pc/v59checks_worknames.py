"""2026-12-05（s59）: 職場の名前の候補（母艦の s58_work_names.json）を s57partner の出どころ work_names として使うのを確かめる。

作りものの名前・文だけ（本物の記録・名前は使わない）。時刻はすべて +09:00 か Z を付けて書く（CI は UTC で動く）。
  python pc/v59checks_worknames.py
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import s57partner  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text if ok or not detail else f"{text}（{detail[:300]}）")


DAY = "2026-12-01"
DAY2 = "2026-11-28"
TODAY = datetime.date(2026, 12, 2)
JST = datetime.timezone(datetime.timedelta(hours=9))
SECRET = "秘"
PEOPLE = """# 人物の対応表

## 本人

| 呼び名 | アプリ | LINE | ノート | 別名 |
|---|---|---|---|---|
| 見本太郎 | 自分 | — | — | — |

## 仕事

| 呼び名 | アプリ | LINE | ノート | 別名 |
|---|---|---|---|---|
| 試験一郎 | — | — | — | — |
"""
# 窓の候補: 題（2）＋その日のまとめ（0.5）で 2.5。呼びかけ 1 回・その直後に人物61
ONE = {"key": "w1", "name": "仮山花子", "score": 4.5, "sources": {"title": 1, "teams_day": 1, "address": 1},
       "person_n": {"61": 1}}
WEAK = {"key": "w2", "name": "仮川次郎", "score": 0.5, "sources": {"teams_day": 1}}


def _line(t: datetime.datetime, sid: str) -> dict:
    who = {"speakerID": "me", "speaker": "自分"} if sid == "me" else \
        {"speakerID": sid, "speaker": f"人物{sid}"} if sid.isdigit() else {"speakerID": "n-" + sid, "speaker": sid}
    return {"time": t.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z"), "text": SECRET + "あいう",
            "audio": "a0.m4a", "offset": 0, **who}


def _records(home: Path, day: str, speakers: list[str], place: str = "見本の席", work: bool | None = True) -> str:
    """10:00（日本時間）から 30 秒おきの会話を 1 つ。work: True＝"work" の並びに入れる・False＝並びはあるが入れない・None＝並びなし"""
    t0 = datetime.datetime.fromisoformat(day).replace(hour=10, tzinfo=JST)
    lines = [_line(t0 + datetime.timedelta(seconds=30 * i), sid) for i, sid in enumerate(speakers)]
    start = t0.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    end = (t0 + datetime.timedelta(seconds=30 * len(speakers))).astimezone(datetime.timezone.utc)
    conv = {"start": start, "end": end.isoformat().replace("+00:00", "Z"), "place": place, "lines": lines}
    body = {"conversations": [conv]}
    if work is not None:
        body["work"] = [start] if work else ["2026-01-01T00:00:00.000Z"]
    (home / "records").mkdir(parents=True, exist_ok=True)
    (home / "records" / f"{day}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return start


TALK = ["me"] * 2 + ["61"] * 8 + ["me"] * 2


def _world(windows: list[dict] | None = None, on: bool = True) -> tuple[Path, Path]:
    root = Path(tempfile.mkdtemp(prefix="v59-"))
    home, base = root / "home", root / "base"
    (base / "state").mkdir(parents=True)
    (base / "state" / "people-index.md").write_text(PEOPLE, encoding="utf-8")
    _windows(base, windows or [], on)
    return home, base


def _windows(base: Path, windows: list[dict], on: bool = True) -> None:
    body = {"version": 1, "on": on, "rule": {"weights": s57partner.WORK_WEIGHTS, "address_cap": 3}, "windows": windows}
    (base / "state" / s57partner.WORK_FILE).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def _win(day: str = DAY, cands=(ONE, WEAK), start: str = "09:55", end: str = "11:00", kind: str = "meeting") -> dict:
    return {"day": day, "start": start, "end": end, "kind": kind, "label": "定例", "candidates": [dict(c) for c in cands]}


def _guesses(home: Path, base: Path, config: dict | None = None) -> list[tuple]:
    body = s57partner.build(home, base, TODAY, config or {})
    return [(g["label"], g["guess"], g["kinds"]) for g in body["guesses"]]


def check_pick() -> int:
    failed = 0
    w = s57partner.WORK_WEIGHTS
    got = s57partner.window_pick([ONE, WEAK], w, 3)
    failed += say(got is not None and got["name"] == "仮山花子" and got["base"] == 2.5 and got["calls"] == {"61": 1},
                  "呼びかけを抜いた点が 2 以上のただ 1 人を選ぶ", f"{got}")
    only_call = {"key": "w3", "name": "仮谷三郎", "score": 3.5, "sources": {"address": 1, "mention": 1}, "person_n": {"62": 1}}
    failed += say(s57partner.window_pick([only_call], w, 3) is None,
                  "呼びかけ 1 回とその言葉の mention だけの人は窓の候補にしない（呼びかけと 2 つに数えない）")
    two = {"key": "w4", "name": "仮野四郎", "score": 2.0, "sources": {"calendar": 1}}
    failed += say(s57partner.window_pick([ONE, two], w, 3) is None, "強い候補が 2 人の窓は使わない（1 つの窓で 1 人まで）")
    mentions = {"key": "w5", "name": "仮田五郎", "score": 6.0, "sources": {"mention": 4, "address": 2}}
    got = s57partner.window_pick([mentions], w, 3)
    failed += say(got is not None and got["base"] == 3.0, "mention は呼びかけの回数を引いてから数える（4−2＝2 回）", f"{got}")
    failed += say(s57partner.window_pick([{"name": "x"}, "y", None], w, 3) is None, "形の違う候補は飛ばす")
    return failed


def check_agree() -> int:
    failed = 0
    home, base = _world([_win()])
    _records(home, DAY, TALK)
    body = s57partner.build(home, base, TODAY, {})
    g = [(x["label"], x["guess"], x["kinds"]) for x in body["guesses"]]
    failed += say(g == [("人物61", "仮山花子", ["address", "work_names"])],
                  "職場の窓の候補と、その直後に話した人物N（呼びかけ）が合えば候補", f"{g}")
    groups = body["groups"]
    failed += say(len(groups) == 1 and groups[0]["labels"] == ["人物61", "仮山花子"] and groups[0]["why"] == "呼びかけ・職場の窓が合った",
                  "[人物N, 名前] のまとまり・why は決まった言葉", f"{groups}")
    failed += say(body["counts"]["work"]["guesses"] == 1 and body["counts"]["work"]["windows_used"] == 1
                  and body["counts"]["work"]["signals"] == {"address": 1}, "職場の数（名前なし）", f"{body['counts']}")
    text = json.dumps(body, ensure_ascii=False)
    failed += say(SECRET not in text, "文の字を書かない")

    one = dict(ONE)
    one.pop("person_n")
    home, base = _world([_win(cands=(one, WEAK))])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base) == [], "窓の候補だけ（ほかの手がかりなし）なら出さない")

    other = dict(ONE, person_n={"70": 1})
    home, base = _world([_win(cands=(other, WEAK))])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base) == [], "呼びかけの直後が別の人物N なら手がかりにしない")
    return failed


def check_work_only() -> int:
    failed = 0
    home, base = _world([_win()])
    _records(home, DAY, TALK, work=False)
    failed += say(_guesses(home, base) == [], "記録の職場の並びに無い会話は見ない")
    home, base = _world([_win()])
    _records(home, DAY, TALK, place="見本の店", work=None)
    failed += say(_guesses(home, base) == [], "並びの無い日は場所に「職場」が無ければ見ない")
    home, base = _world([_win()])
    _records(home, DAY, TALK, place="職場", work=None)
    failed += say(len(_guesses(home, base)) == 1, "並びの無い日は場所の「職場」で見る")
    home, base = _world([_win(start="12:00", end="13:00")])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base) == [], "時間の重ならない窓は使わない")
    home, base = _world([_win()])
    _records(home, DAY, ["me"] * 2 + ["61"] * 3 + ["試験一郎"] * 8)
    failed += say(_guesses(home, base) == [], "声の寄りが名前のある人（本人が付けた名前）なら何もしない")
    return failed


def check_names() -> int:
    failed = 0
    home, base = _world([_win(cands=(dict(ONE, name="見本太郎"), WEAK))])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base) == [], "本人の節の名前は出さない")
    home, base = _world([_win(cands=(dict(ONE, name="w-123"), WEAK))])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base) == [], "英数字だけ（id のまま）の名前は出さない")
    home, base = _world([_win(cands=(dict(ONE, name="試験"), WEAK))])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base) == [("人物61", "試験一郎", ["address", "work_names"])],
                  "people-index にある人はその名前に読み替える", f"{_guesses(home, base)}")
    return failed


def check_conflict_and_signals() -> int:
    failed = 0
    rival = {"key": "w9", "name": "仮森六郎", "score": 2.5, "sources": {"title": 1, "teams_day": 1}}
    home, base = _world([_win(), _win(cands=(rival,), start="10:01", end="10:30", kind="plaud")])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base) == [], "同じ人物N に職場の窓が別の人を出していれば出さない")

    # 声の見本（s58voices の「たぶん」）: フルネームと名字の窓の候補が同じ人
    plain = dict(ONE)
    plain.pop("person_n")
    plain["name"] = "仮山"
    home, base = _world([_win(cands=(plain, WEAK))])
    _records(home, DAY, TALK)
    (home / "s58v").mkdir(parents=True)
    (home / "s58v" / "guesses.json").write_text(json.dumps(
        {"groups": [{"id": "s29g-v1", "day": DAY, "labels": ["人物61", "仮山花子"]}]}, ensure_ascii=False), encoding="utf-8")
    failed += say(_guesses(home, base) == [("人物61", "仮山", ["voice", "work_names"])], "声の見本が同じ人なら手がかり",
                  f"{_guesses(home, base)}")
    (home / "s58v" / "guesses.json").write_text(json.dumps(
        {"groups": [{"id": "s29g-v1", "day": DAY, "labels": ["人物61", "仮川次郎"]}]}, ensure_ascii=False), encoding="utf-8")
    failed += say(_guesses(home, base) == [], "声の見本が別の人なら手がかりにしない")

    # 別の日の窓でも同じ人物N に同じ人
    home, base = _world([_win(cands=(plain, WEAK)), _win(day=DAY2, cands=(plain, WEAK))])
    _records(home, DAY, TALK)
    _records(home, DAY2, TALK)
    failed += say(_guesses(home, base) == [("人物61", "仮山", ["work_again", "work_names"])],
                  "別の日の職場の窓でも同じなら手がかり", f"{_guesses(home, base)}")

    # 前の晩の候補（別の窓）
    home, base = _world([_win(cands=(plain, WEAK))])
    _records(home, DAY, TALK)
    (home / s57partner.FOLDER).mkdir(parents=True)
    prior = home / s57partner.FOLDER / s57partner.FILE
    prior.write_text(json.dumps({"guesses": [{"label": "人物61", "guess": "仮山", "windows": ["2026-11-20|10:00|meeting"]}]},
                                ensure_ascii=False), encoding="utf-8")
    got = s57partner.build(home, base, TODAY, {})["guesses"]
    failed += say([(g["label"], g["kinds"]) for g in got] == [("人物61", ["earlier", "work_names"])]
                  and "2026-11-20|10:00|meeting" in got[0]["windows"], "前の晩に別の窓で同じ人に出していれば手がかり", f"{got}")
    prior.write_text(json.dumps({"guesses": [{"label": "人物61", "guess": "仮山", "windows": [f"{DAY}|09:55|meeting"]}]},
                                ensure_ascii=False), encoding="utf-8")
    failed += say(_guesses(home, base) == [], "前の晩の候補が同じ窓だけなら手がかりにしない（自分で自分を支えない）")
    return failed


def check_switch_and_serve() -> int:
    failed = 0
    home, base = _world([_win()])
    _records(home, DAY, TALK)
    failed += say(_guesses(home, base, {"speaker_work_names": False}) == [], "\"speaker_work_names\": false で職場の名前だけ止まる")
    body = s57partner.build(home, base, TODAY, {"speaker_work_names": False})
    failed += say("work" not in body["counts"] and "work_names" not in body["counts"]["by_kind"], "止めると数にも出ない")
    _windows(base, [_win()], on=False)
    failed += say(_guesses(home, base) == [], "母艦の s58_work_names.json が on: false なら使わない")
    _windows(base, [_win()])
    counts = s57partner.nightly(home, base, TODAY, {})
    failed += say(counts.get("work", {}).get("guesses") == 1 and "仮山" not in s57partner.summary(counts)
                  and "職場の窓 1 人物N" in s57partner.summary(counts), "夜の段の数と 1 行（名前なし）", s57partner.summary(counts))
    served = s57partner.read(home, {})
    failed += say(len(served) == 1 and served[0]["guess"] == "仮山花子" and served[0]["labels"] == ["人物61", "仮山花子"],
                  "GET /same-person 用に読める（同じ口）", f"{served}")
    failed += say(s57partner.nightly(home, base, TODAY, {"speaker_partner": False}) == {},
                  "\"speaker_partner\": false なら全部止まる")
    failed += say(s57partner.read(home, {}, now=time.time() + 4 * 86400) == [], "古い候補は出さない")
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_pick, check_agree, check_work_only, check_names, check_conflict_and_signals, check_switch_and_serve):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    print(f"v59checks_worknames: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
