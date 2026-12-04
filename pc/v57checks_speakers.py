"""2026-12-05（s57）: B7 PLAUD で人物N をそろえる（s57unify.py）と B8 会話の相手の候補（s57partner.py）を確かめる。
本物の HOME・母艦は使わない。名前は見本だけ。

    python pc/v57checks_speakers.py          （v37checks_s37v.py の最後にも呼ばれる）

- B7: 1 つの録音の中だけ・人物N どうしだけそろえる。自分・名前のある人は変えない。組の割合の決まり。名前の候補は置くだけ
- B7: apply は行の今の話し手が寄せ元のままの行だけ。"speaker_unify": false で止まる。undo はファイルを移すだけ
- B7: 夜の段は数だけ（文の字を書かない）
- B8: 2 つ以上の出どころが同じ人を指したときだけ候補。1 つだけ・ほかの人も指す・本人の名前は出さない
- B8: 会った記録が予定を根拠にしていれば予定と 2 つに数えない。別の日にも会った記録で同じ声なら 2 つ目
- B8: s29_groups の形（1 人なら [人物N, 名前]）・止めると出ない・GET /same-person に混ざる
"""

from __future__ import annotations

import datetime
import json
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import s52companion  # noqa: E402
import s57partner  # noqa: E402
import s57unify  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text if ok or not detail else f"{text}（{detail[:300]}）")


DAY = "2026-12-01"
SECRET = "秘"
JST = datetime.timezone(datetime.timedelta(hours=9))
T0 = datetime.datetime(2026, 12, 1, 10, 0, 0, tzinfo=JST)
PEOPLE = """# 人物の対応表

## 本人

| 呼び名 | アプリ | LINE | ノート | 別名 |
|---|---|---|---|---|
| 見本太郎 | 自分 | — | — | — |

## 友人

| 呼び名 | アプリ | LINE | ノート | 別名 |
|---|---|---|---|---|
| 見本花子 | 見本花子 | — | — | はなこ |
| 見本次郎 | — | — | — | — |

## 混ぜてはいけない組

| 呼び名 | アプリ | LINE | ノート | 別名 |
|---|---|---|---|---|
| 見本五郎 | — | — | — | — |
"""


def _texts(n: int) -> list[str]:
    rng = random.Random(57)
    return [SECRET + "".join(chr(0x4E10 + rng.randrange(6000)) for _ in range(18)) for _ in range(n)]


def _who(sid: str | None) -> dict:
    if sid is None:
        return {}
    if sid == "me":
        return {"speakerID": "me", "speaker": "自分"}
    if sid.isdigit():
        return {"speakerID": sid, "speaker": f"人物{sid}"}
    return {"speakerID": "n-" + sid, "speaker": sid}


def _world(rows: list[tuple[str, str | None]], day: str = DAY, plaud: bool = True) -> tuple[Path, Path]:
    """rows: (PLAUD の話し手, 記録の話し手: "me"・数字＝人物N・それ以外＝名前のある人) を 30 秒おきに"""
    root = Path(tempfile.mkdtemp(prefix="v57-"))
    home, base = root / "home", root / "base"
    (home / "records").mkdir(parents=True)
    (base / "state").mkdir(parents=True)
    (base / "state" / "people-index.md").write_text(PEOPLE, encoding="utf-8")
    add_day(home, base, rows, day, plaud)
    return home, base


def add_day(home: Path, base: Path, rows, day: str, plaud: bool = True) -> None:
    t0 = datetime.datetime.fromisoformat(day).replace(hour=10, tzinfo=JST)
    folder = base / "archive" / "plaud" / day[:4] / day[5:7]
    folder.mkdir(parents=True, exist_ok=True)
    texts = _texts(len(rows))
    md = [f"# {day} 10:00:00", "", "- source: plaud", f"- date: {day}", "- startTime: 10:00", ""]
    lines = []
    for i, ((spk, sid), text) in enumerate(zip(rows, texts)):
        sec = 5 + i * 30
        md += [f"{spk} {sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}", text]
        at = (t0 + datetime.timedelta(seconds=sec)).astimezone(datetime.timezone.utc)
        lines.append({"time": at.isoformat().replace("+00:00", "Z"), "text": text, "audio": f"a{i // 10}.m4a",
                      "offset": i, **_who(sid)})
    if plaud:
        (folder / f"{day[8:10]}_test.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    end = (t0 + datetime.timedelta(seconds=5 + len(rows) * 30)).astimezone(datetime.timezone.utc)
    conv = {"start": t0.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
            "end": end.isoformat().replace("+00:00", "Z"), "place": "見本の店", "lines": lines}
    (home / "records" / f"{day}.json").write_text(json.dumps({"conversations": [conv]}, ensure_ascii=False),
                                                  encoding="utf-8")


# MARK: B7

def check_unify_rules() -> int:
    failed = 0
    rows = ([("話者1", "11")] * 5 + [("話者1", "12")] * 2 + [("話者1", "13")]   # 人物N だけの組 → 12・13 を 11 へ
            + [("話者2", "me")] * 6 + [("話者2", "21")]                          # 自分の組 → 変えない
            + [("話者3", "見本花子")] * 4 + [("話者3", "31")] * 2                 # 名前のある人の組 → そろえず候補だけ
            + [("話者4", "41")] * 3 + [("話者4", "42")] + [("話者5", "42")] * 3)  # 42 は話者5 が多い → 寄せない
    home, base = _world(rows)
    stats, got = s57unify.day_unify(home, base, DAY)
    maps = {(m["from"], m["to"]) for m in got["maps"]}
    failed += say(maps == {("人物12", "人物11"), ("人物13", "人物11")}, "人物N だけの組で、少ない人物N を多い人物N へ寄せる",
                  f"{maps}")
    failed += say(all(x["from"] not in ("自分", "見本花子") and x["to"].startswith("人物") for x in got["lines"]),
                  "自分・名前のある人の行は寄せ元にも寄せ先にもならない", f"{got['lines'][:2]}")
    failed += say(stats["lines_changed"] == 3 and stats["unnamed_kinds"] == 7 and stats["unnamed_kinds_after"] == 5,
                  "寄せた行の数と、そろえる前後の人物N の種類", f"{stats}")
    guess = [(g["label"], g["name"], g["via"]) for g in got["guesses"]]
    failed += say(guess == [("人物31", "見本花子", "app_name")], "名前のある人が多い組の人物N に名前の候補を置く（変えない）",
                  f"{guess}")
    failed += say(not any(m["from"] == "人物42" for m in got["maps"]), "ほかの組に多くいる人物N は寄せない", f"{maps}")
    body = json.dumps(got, ensure_ascii=False)
    failed += say(SECRET not in body, "置く中身に文の字を書かない")
    local = datetime.datetime(2026, 12, 1, 10, 0).timestamp()        # judgecheck と同じ「この PC の時刻」で読んだ 10:00
    failed += say(s57unify.jst_hint(local) == T0.timestamp(), "録音の頭の目安は機械の時刻の帯によらず日本時間の 10:00")
    return failed


def check_unify_plaud_name() -> int:
    failed = 0
    rows = [("見本次郎", "51")] * 3 + [("話者1", "me")] * 4 + [("見本太郎", "52")] * 3
    home, base = _world(rows)
    _, got = s57unify.day_unify(home, base, DAY)
    guess = {(g["label"], g["name"], g["via"]) for g in got["guesses"]}
    failed += say(("人物51", "見本次郎", "plaud_name") in guess, "PLAUD の話し手の名前が対応表の人なら候補", f"{guess}")
    failed += say(not any(g[0] == "人物52" for g in guess), "PLAUD の名前が本人の節の名前なら使わない", f"{guess}")
    return failed


def check_apply_undo() -> int:
    failed = 0
    rows = [("話者1", "11")] * 5 + [("話者1", "12")] * 2
    home, base = _world(rows)
    stats, got = s57unify.day_unify(home, base, DAY)
    s57unify.write_day(home, DAY, stats, got)
    data = json.loads((home / "records" / f"{DAY}.json").read_text(encoding="utf-8"))
    data["conversations"][0]["lines"][6]["speaker"] = "見本花子"       # その後に本人が名前を付けた行
    data["conversations"][0]["lines"][6]["speakerID"] = "n-見本花子"
    out = s57unify.apply(home, DAY, data, {})
    names = [ln["speaker"] for ln in out["conversations"][0]["lines"]]
    failed += say(names[5] == "人物11" and out["conversations"][0]["lines"][5]["speakerUnifiedFrom"] == "人物12"
                  and out["conversations"][0]["lines"][5]["speakerID"] == "11", "apply で寄せ先の名前と番号にし、元を残す",
                  f"{names}")
    failed += say(names[6] == "見本花子", "本人が名前を付けた行は変えない", f"{names}")
    failed += say(data["conversations"][0]["lines"][5]["speaker"] == "人物12", "apply は元の中身を変えない")
    failed += say(s57unify.apply(home, DAY, data, {"speaker_unify": False}) is data, "\"speaker_unify\": false で当てない")
    failed += say(s57unify.label_map(home, DAY, {}) == {"人物12": "人物11"}, "寄せ元 → 寄せ先の表")
    moved = s57unify.undo(home, now=datetime.datetime(2026, 12, 5, 3, 0))
    failed += say(moved == 1 and not (home / s57unify.FOLDER / f"{DAY}.json").exists()
                  and (home / s57unify.FOLDER / "undone" / "20261205-030000" / f"{DAY}.json").exists(),
                  "undo はファイルを undone/ に移す（消さない）")
    failed += say(s57unify.apply(home, DAY, data, {}) is data, "戻したあとは当てない")
    return failed


def check_unify_nightly() -> int:
    failed = 0
    rows = [("話者1", "11")] * 5 + [("話者1", "12")] * 2
    home, base = _world(rows)
    written = {}

    def update_day(h, day, values):
        written.setdefault(day, {}).update(values)

    got = s57unify.nightly(home, base, datetime.date(2026, 12, 2), update_day, {})
    path = home / s57unify.FOLDER / f"{DAY}.json"
    failed += say(set(got) == {DAY} and path.exists() and written[DAY]["speaker_unify"]["lines_changed"] == 2,
                  "夜: PLAUD のある日だけ、ファイルと quality の \"speaker_unify\" に置く", f"{got} {written}")
    failed += say(SECRET not in path.read_text(encoding="utf-8"), "ファイルに文の字を書かない")
    failed += say(s57unify.nightly(home, base, datetime.date(2026, 12, 2), update_day, {"speaker_unify": False}) == {},
                  "\"speaker_unify\": false で止まる")
    text = s57unify.summary(got)
    failed += say("2→1" in text and SECRET not in text, "記録の 1 行は数だけ", text)
    return failed


# MARK: B8

def _state(base: Path, ledger=None, address=None, presence=None, calendar: str | None = None, day: str = DAY) -> None:
    if ledger is not None:
        (base / "state" / "met_ledger.json").write_text(json.dumps({"version": 1, "days": ledger}, ensure_ascii=False),
                                                        encoding="utf-8")
    if address is not None:
        (base / "state" / "s39c_address_names.json").write_text(json.dumps({"on": True, "picks": address}, ensure_ascii=False),
                                                                encoding="utf-8")
    if presence is not None:
        (base / "state" / "s37n_presence_names.json").write_text(json.dumps({"on": True, "assign": presence}, ensure_ascii=False),
                                                                 encoding="utf-8")
    if calendar is not None:
        folder = base / "archive" / "calendar" / day[:4] / day[5:7]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{day[8:10]}.md").write_text(calendar, encoding="utf-8")


def _met(person: str, evidence=("LINE: 見本",), start="09:30", end="12:00") -> dict:
    return {"items": [{"person": person, "kind": "会った", "sure": "確か", "start": start, "end": end, "where": "見本",
                       "what": "見本", "evidence": list(evidence)}]}


TALK = [("話者1", "me")] * 3 + [("話者2", "61")] * 8 + [("話者1", "me")] * 2


def check_partner_agree() -> int:
    failed = 0
    home, base = _world(TALK, plaud=False)
    _state(base, ledger={DAY: _met("見本花子")}, address=[{"day": DAY, "n": "61", "name": "見本花子", "ok": True}])
    body = s57partner.build(home, base, datetime.date(2026, 12, 2), {})
    g = body["guesses"]
    failed += say([(x["label"], x["guess"], x["kinds"]) for x in g] == [("人物61", "見本花子", ["address", "met"])],
                  "会った記録と呼びかけが同じ人を指せば候補", f"{g}")
    groups = body["groups"]
    failed += say(len(groups) == 1 and groups[0]["labels"] == ["人物61", "見本花子"] and groups[0]["guess"] == "見本花子"
                  and groups[0]["why"] == "会った記録・呼びかけが合った" and groups[0]["id"].startswith("s29g-p"),
                  "1 人なら [人物N, 名前] のまとまり・why は決まった言葉だけ", f"{groups}")

    home, base = _world(TALK, plaud=False)
    _state(base, ledger={DAY: _met("見本花子")})
    failed += say(s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"] == [],
                  "出どころが 1 つだけなら候補にしない")

    home, base = _world(TALK, plaud=False)
    _state(base, ledger={DAY: _met("見本花子")}, address=[{"day": DAY, "n": "61", "name": "見本次郎", "ok": True}])
    failed += say(s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"] == [],
                  "2 つの出どころが別の人を指せば候補にしない")

    home, base = _world(TALK, plaud=False)
    _state(base, ledger={DAY: _met("見本太郎")}, address=[{"day": DAY, "n": "61", "name": "見本太郎", "ok": True}])
    failed += say(s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"] == [],
                  "本人の節の名前は候補にしない")

    home, base = _world(TALK, plaud=False)
    two = _met("見本花子")
    two["items"].append({**two["items"][0], "person": "見本次郎"})
    _state(base, ledger={DAY: two}, address=[{"day": DAY, "n": "61", "name": "見本花子", "ok": True}])
    failed += say(s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"] == [],
                  "その時間に会った人が 2 人なら会った記録は票にしない（呼びかけ 1 つだけになる）")
    return failed


def check_partner_independence() -> int:
    failed = 0
    cal = "# 見本 2026-12-01\n\n## 予定\n\n- 09:00 - 13:00  見本花子さんと昼\n  - 相手: 見本花子\n"
    home, base = _world(TALK, plaud=False)
    _state(base, ledger={DAY: _met("見本花子", evidence=("予定: 見本", "LINE: 見本"))}, calendar=cal)
    failed += say(s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"] == [],
                  "会った記録が予定を根拠にしていれば、予定と 2 つに数えない")
    home, base = _world(TALK, plaud=False)
    _state(base, ledger={DAY: _met("見本花子", evidence=("LINE: 見本",))}, calendar=cal)
    g = s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"]
    failed += say([x["kinds"] for x in g] == [["calendar", "met"]], "予定を根拠にしない会った記録と予定なら 2 つ", f"{g}")

    home, base = _world(TALK, plaud=False)
    day2 = "2026-11-29"
    add_day(home, base, TALK, day2, plaud=False)
    _state(base, ledger={DAY: _met("見本花子"), day2: _met("見本花子")})
    g = s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"]
    failed += say([x["kinds"] for x in g] == [["met", "met_again"]], "別の日に会ったときも同じ声なら 2 つ目に数える", f"{g}")

    home, base = _world(TALK, plaud=False)
    _state(base, presence={"61": {"name": "見本花子", "kinds": ["place", "calendar"], "days": [DAY]}}, calendar=cal)
    g = s57partner.build(home, base, datetime.date(2026, 12, 2), {})["guesses"]
    failed += say([x["kinds"] for x in g] == [["calendar", "place"]], "s37n の中の予定とここの予定は同じ鍵（3 つに数えない）",
                  f"{g}")
    return failed


def check_partner_unify_and_serve() -> int:
    failed = 0
    rows = [("話者1", "me")] * 3 + [("話者2", "61")] * 6 + [("話者2", "62")] * 2 + [("話者1", "me")] * 2
    home, base = _world(rows)
    stats, got = s57unify.day_unify(home, base, DAY)
    s57unify.write_day(home, DAY, stats, got)
    _state(base, ledger={DAY: _met("見本花子")}, address=[{"day": DAY, "n": "62", "name": "見本花子", "ok": True}])
    counts = s57partner.nightly(home, base, datetime.date(2026, 12, 2), {})
    body = json.loads((home / s57partner.FOLDER / s57partner.FILE).read_text(encoding="utf-8"))
    failed += say([(x["label"], x["guess"]) for x in body["guesses"]] == [("人物61", "見本花子")] and counts["guesses"] == 1,
                  "そろえた後の人物N で数える（呼びかけの 62 は 61 に読み替え、6+2 行で寄りになる）", f"{body['guesses']}")
    failed += say(SECRET not in json.dumps(body, ensure_ascii=False) and "見本" not in s57partner.summary(counts),
                  "文の字を書かない・記録の 1 行に名前を出さない", s57partner.summary(counts))
    served = s57partner.read(home, {})
    failed += say(len(served) == 1 and served[0]["guess"] == "見本花子" and served[0]["source"] == "met_partner",
                  "GET 用に読める", f"{served}")
    failed += say(s57partner.read(home, {"speaker_partner": False}) == [], "\"speaker_partner\": false で出さない")
    failed += say(s57partner.read(home, {}, now=time.time() + 4 * 86400) == [], "古い候補は出さない")
    failed += say(s57partner.nightly(home, base, datetime.date(2026, 12, 2), {"speaker_partner": False}) == {},
                  "\"speaker_partner\": false で夜の段も止まる")
    companion = [{"id": "s29g-c1", "labels": ["人物61", "人物70"], "guess": "見本花子"}]
    failed += say(s57partner.mix(companion, served) == companion, "同行者のまとまりと人物N が重なる候補は出さない")

    import s29pgroups

    s29pgroups.folder(home).mkdir(parents=True, exist_ok=True)
    hold = s29pgroups.wrap_hold(lambda body, config=None: dict(body), lambda: home)
    out = hold({"available": True}, {})
    ids = [g["id"] for g in out.get("s29_groups") or []]
    failed += say(ids and ids[0].startswith("s29g-p") and out["s29_groups"][0].get("why"),
                  "GET /same-person の s29_groups に why つきで混ざる", f"{ids}")
    return failed


def check_people_sections() -> int:
    failed = 0
    _, base = _world([("話者1", "me")], plaud=False)
    every = [r["call"] for r in s52companion.people_rows(base)]
    friends = [r["call"] for r in s52companion.people_rows(base, sections=("友人",))]
    failed += say(every == ["見本太郎", "見本花子", "見本次郎", "見本五郎"], "節を渡さなければ今まで通り全部", f"{every}")
    failed += say(friends == ["見本花子", "見本次郎"], "節を渡すとその節の人だけ", f"{friends}")
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_unify_rules, check_unify_plaud_name, check_apply_undo, check_unify_nightly,
                  check_partner_agree, check_partner_independence, check_partner_unify_and_serve, check_people_sections):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    print(f"v57checks_speakers: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
