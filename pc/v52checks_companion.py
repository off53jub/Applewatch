"""2026-12-04（s52）: 休みの日の「その日の同行者？」（s52companion.py）を確かめる。本物の HOME・母艦・定額の枠は使わない。

    python pc/v52checks_companion.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）

- 休みの日だけ（職場の会話の行が 1 割以上の日は見ない）・名前の無い人だけを S に隠す
- 答えの確かめ: 確かさ「低」・表に無い名前・2 人に入れられた S・1 人だけのまとまりは使わない。名前はアプリの列を優先
- 夜: 1 晩 2 日まで・定額の枠がだめな晩は次の晩にまた・"s52_companion": false で止まる・quality には数だけ
- GET /same-person: 同行者のまとまりを先に、重なる声のかたまりは出さない
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import s52companion as C  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text if ok or not detail else f"{text}（{detail[:300]}）")


TODAY = datetime.date(2026, 12, 2)
SECRET = "秘"
TABLE = """# 人の表

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| 見本花子 | 花子（見本） | はなこ | people/a.md | はな | 高 |
| 見本太郎 | — | たろう | people/b.md | — | 中 |
"""


def _line(sec: int, sid, speaker: str, text: str, day: str = "2026-12-01") -> dict:
    at = datetime.datetime.fromisoformat(f"{day}T10:00:00+09:00") + datetime.timedelta(seconds=sec)
    out = {"time": at.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z"), "text": SECRET + text,
           "audio": "a.m4a", "offset": sec}
    if sid:
        out["speakerID"] = sid
        out["speaker"] = speaker
    return out


def _day(place: str = "家", work_lines: int = 0) -> dict:
    lines = []
    for i in range(4):
        lines.append(_line(i * 10, "me", "自分", f"こんにちは{i}"))
        lines.append(_line(i * 10 + 1, "50", "人物50", f"ねえ{i}"))
        lines.append(_line(i * 10 + 2, "51", "人物51", f"うん{i}"))
        lines.append(_line(i * 10 + 3, "52", "人物52", f"そう{i}"))
        lines.append(_line(i * 10 + 4, "7", "見本花子", f"へえ{i}"))
    lines.append(_line(90, "53", "人物53", "1行だけ"))
    convs = [{"place": place, "lines": lines}]
    if work_lines:
        convs.append({"place": "職場", "lines": [_line(200 + i, "60", "人物60", f"仕事{i}") for i in range(work_lines)]})
    return {"conversations": convs}


def _world(days: dict[str, dict]) -> tuple[Path, Path]:
    root = Path(tempfile.mkdtemp(prefix="v52c-"))
    home, base = root / "home", root / "base"
    (home / "records").mkdir(parents=True)
    (base / "state").mkdir(parents=True)
    (base / "state" / "people-index.md").write_text(TABLE, encoding="utf-8")
    for day, data in days.items():
        (home / "records" / f"{day}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        y, m, d = day.split("-")
        for kind, text in (("calendar", "- 10:00 - 18:00 見本花子と出かける"), ("line", "## はなこ\n- **09:00** はなこ: 着いた")):
            folder = base / "archive" / kind / y / m
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{d}.md").write_text(text, encoding="utf-8")
    return home, base


def check_material() -> int:
    failed = 0
    failed += say(C.is_private(_day()) and not C.is_private(_day(work_lines=30)), "職場の会話の行が 1 割以上の日は休みの日と見ない")
    mat = C.material(_day())
    body = "\n".join(mat["body"])
    failed += say(set(mat["token"]) == {"人物50", "人物51", "人物52", "人物53"} and " 見本花子: " in body and " 自分: " in body
                  and "人物5" not in body, "名前の無い人だけを S に隠す（名前のある人・自分はそのまま）", body[:200])
    text, targets = C.prompt_for("2026-12-01", mat, C.people_rows(_world({})[1]), "")
    failed += say(len(targets) == 3 and mat["token"]["人物53"] not in targets, "3 行未満の人は当てさせない", f"{targets}")
    return failed


def check_answers() -> int:
    failed = 0
    rows = C.people_rows(_world({})[1])
    failed += say([r["call"] for r in rows] == ["見本花子", "見本太郎"] and rows[0]["app"] == "花子" and rows[1]["app"] is None,
                  "人の表を読む（アプリの列の「—」は無し）", f"{[(r['call'], r['app']) for r in rows]}")
    mat = C.material(_day())
    _, targets = C.prompt_for("2026-12-01", mat, rows, "")
    t = mat["token"]
    s50, s51, s52 = t["人物50"], t["人物51"], t["人物52"]
    answer = {"companions": [
        {"name": "見本花子", "members": [s50, s51, "S99"], "confidence": "高"},
        {"name": "はな", "members": [s52], "confidence": "中"},            # 別名でも同じ人に寄せる
        {"name": "見本太郎", "members": [s51, s52], "confidence": "低"},   # 低は使わない
        {"name": "知らない人", "members": [s50, s52], "confidence": "高"},  # 表に無い
    ]}
    groups, why = C.groups_from(answer, "2026-12-01", mat, targets, rows)
    failed += say(len(groups) == 1 and groups[0]["labels"] == ["人物50", "人物51", "人物52"] and groups[0]["guess"] == "花子"
                  and groups[0]["id"].startswith("s29g-c") and why["low"] == 1 and why["unknown_name"] == 1,
                  "確かさ低・表に無い名前は使わない。別名も同じ人に寄せ、名前はアプリの列", f"{groups} {why}")
    clash = {"companions": [{"name": "見本花子", "members": [s50, s51], "confidence": "高"},
                            {"name": "見本太郎", "members": [s51, s52], "confidence": "中"}]}
    groups, why = C.groups_from(clash, "2026-12-01", mat, targets, rows)
    failed += say(groups == [] and why["few"] == 2, "2 人に入れられた S は使わない（残りが 1 人ならまとまりにしない）", f"{groups} {why}")
    failed += say(C.parse("前置き {\"companions\": []} 後ろ") == {"companions": []} and C.parse("だめ") == {}, "答えの JSON を拾う")
    return failed


def check_nightly() -> int:
    failed = 0
    days = {"2026-12-01": _day(), "2026-11-30": _day(), "2026-11-29": _day(work_lines=40)}
    home, base = _world(days)
    asked, written, kept = [], {}, []

    def ask(system, prompt):
        asked.append(prompt)
        mat = C.material(days[prompt.split("\n")[0][5:].strip()])
        t = mat["token"]
        return json.dumps({"companions": [{"name": "見本花子", "members": [t["人物50"], t["人物51"]], "confidence": "高"}]}), "opus", 0.5

    def update_day(h, day, values):
        written.setdefault(day, {}).update(values)

    def remember(h, store, day, groups, today):
        kept.append(day)

    got = C.nightly(home, base, None, TODAY, {}, update_day, ask, remember)
    failed += say(sorted(got) == ["2026-11-30", "2026-12-01"] and len(asked) == 2, "1 晩 2 日まで聞く", f"{got}")
    got = C.nightly(home, base, None, TODAY, {}, update_day, ask, remember)
    failed += say(list(got) == ["2026-11-29"] and got["2026-11-29"]["status"] == "work_day" and len(asked) == 2,
                  "職場の日は聞かない（次の晩に残りを見る）", f"{got}")
    q = json.dumps(written, ensure_ascii=False)
    failed += say(SECRET not in q and "見本花子" not in q and "花子" not in q and written["2026-12-01"]["s52_companion"]["groups"] == 1,
                  "quality には数だけ（名前・文は書かない）", q[:200])
    failed += say(sorted(kept) == ["2026-11-30", "2026-12-01"], "答えのために見本を残す", f"{kept}")
    failed += say(C.nightly(home, base, None, TODAY, {}, update_day, ask, remember) == {} and len(asked) == 2, "同じ日は 2 度聞かない")
    groups = C.read(home, TODAY)
    failed += say(len(groups) == 2 and all(g["guess"] == "花子" and g["source"] == "day_companion" for g in groups),
                  "GET /same-person 用に読む（guess つき）", f"{groups}")
    voice = [{"id": "s29g-v1", "labels": ["人物51", "人物80"]}, {"id": "s29g-v2", "labels": ["人物81", "人物82"]}]
    mixed = C.mix(groups[:1], voice, 40)
    failed += say([g["id"] for g in mixed] == [groups[0]["id"], "s29g-v2"], "同行者を先に、重なる声のかたまりは出さない",
                  f"{[g['id'] for g in mixed]}")

    home2, base2 = _world({"2026-12-01": _day()})

    def broken(system, prompt):
        raise RuntimeError("枠切れ")

    got = C.nightly(home2, base2, None, TODAY, {}, None, broken)
    failed += say(got["2026-12-01"]["status"] == "sub_failed" and C.read(home2, TODAY) == [], "定額の枠がだめなら何も出さない", f"{got}")
    got = C.nightly(home2, base2, None, TODAY, {}, None, ask)
    failed += say(got.get("2026-12-01", {}).get("status") == "ok", "次の晩にまた聞く", f"{got}")
    failed += say(C.nightly(home2, base2, None, TODAY, {"s52_companion": False}, None, ask) == {}, "\"s52_companion\": false で止まる")
    failed += say("花子" not in C.summary(got) and "組" in C.summary(got), "ログの 1 行は数だけ", C.summary(got))
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_material, check_answers, check_nightly):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    print(f"v52checks_companion: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
