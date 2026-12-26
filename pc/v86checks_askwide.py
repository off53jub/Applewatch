"""PLAUD の行・呼び名・かなの違いでも探せるか（askwide.py・lifelog_mcp.py。2026-12-25）

    python pc/v86checks_askwide.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の記録・本物の母艦には触れない（一時フォルダ・作り物の名前と文）。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import askwide  # noqa: E402
import lifelog_mcp  # noqa: E402
import records  # noqa: E402
from v6checks import say  # noqa: E402

BASE = 1_798_000_000_000
TABLE = """# 人物の対応表

## 本人

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| 見本 | 自分 | - | - | みほん | 本人確認 |

## 友人

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| はなちゃん | ハナ(41)、ハナ2(77) | hana_line | 見本はな | お花 | 本人確認 |
| 見本太郎 | 太郎(5)・人物9 | - | 見本太郎 | たっちゃん、みほん | 本人確認 |
| 見本達也 | - | - | 見本達也 | たっちゃん | 記録から |

## 混ぜてはいけない組

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| ハナと花子 | ハナ | - | - | 花子 | - |
"""


def talk(minute: int, lines: list[tuple[str, str]], title: str = "見本の会話") -> dict:
    start = BASE + minute * 60_000
    return {"start": records.iso_ms(start), "end": records.iso_ms(start + 50_000), "title": title, "points": [],
            "lines": [{"time": records.iso_ms(start + 1000 * (i + 1)), "speaker": who, "text": text}
                      for i, (who, text) in enumerate(lines)]}


def make(folder: str) -> tuple[Path, Path]:
    home, base = Path(folder) / "LifeLogPC", Path(folder) / "mother"
    (home / "records").mkdir(parents=True)
    (base / "state").mkdir(parents=True)
    (base / "digests" / "canonical").mkdir(parents=True)
    (base / "state" / "people-index.md").write_text(TABLE, encoding="utf-8")
    talks = [talk(0, [("ハナ", "タルトを焼いた"), ("自分", "はい")]), talk(60, [("ハナ2", "またね")]),
             talk(120, [("太郎", "資料を送る")]), talk(180, [("ハナミズキ", "別の人の話")]), talk(240, [("人物9", "だれかの声")])]
    (home / "records" / "2026-12-22.json").write_text(json.dumps({"conversations": talks, "work": []}, ensure_ascii=False), encoding="utf-8")
    plaud = [{"time": f"10:{i // 60:02d}:{i % 60:02d}", "source": "plaud", "speaker": None, "rec": 0, "text": f"見本の行 {i}"} for i in range(0, 1800, 5)]
    plaud += [{"time": "14:00:00", "source": "plaud", "speaker": "ハナ", "rec": 1, "text": "見積もりは三月に出す", "weak": True},
              {"time": "14:05:00", "source": "plaud", "speaker": None, "rec": 1, "text": "あ" * 600 + "ジャンボリー" + "い" * 600},
              {"time": "14:30:00", "source": "plaud", "speaker": None, "rec": 1, "text": "終わりのあいさつ"},
              {"time": "14:00:30", "source": "app", "speaker": "ハナ", "rec": None, "text": "アプリの行は PLAUD に入れない"}]
    (base / "digests" / "canonical" / "2026-12-22.json").write_text(json.dumps({"lines": plaud}, ensure_ascii=False), encoding="utf-8")
    (base / "digests" / "canonical" / "2026-03-05.json").write_text(json.dumps({"lines": [
        {"time": "09:00:00", "source": "plaud", "speaker": None, "rec": 0, "text": "春の見積もりの話"}]}, ensure_ascii=False), encoding="utf-8")
    return home, base


def refused(work) -> bool:
    try:
        work()
    except (LookupError, ValueError):
        return True
    return False


def check_text(tools) -> int:
    failed = 0
    got = tools.call("search_text", {"query": "見積もり"})
    failed += say(got["hits"] == [] and [h["day"] for h in got["plaud_hits"]] == ["2026-12-22", "2026-03-05"]
                  and got["plaud_hits"][0]["conversation"] == "2026-12-22|plaud|1" and got["plaud_hits"][0]["unsure"] is True
                  and "unsure" not in got["plaud_hits"][1], "PLAUD の行も探す（家の PC に記録の無い日も・新しい日から・あやしい行には印）")
    failed += say("plaud_hits" not in tools.call("search_text", {"query": "アプリの行"}), "正本のアプリの行は、二重になるので出さない")
    failed += say(len(tools.call("search_text", {"query": "見積もり", "from": "2026-12-01"})["plaud_hits"]) == 1, "PLAUD でも日の範囲を守る")
    many = tools.call("search_text", {"query": "見本の行"})
    failed += say(len(many["plaud_hits"]) == askwide.PLAUD_LIMIT and many["plaud_more"] is True, "PLAUD の行は数の上限まで・まだあれば plaud_more")
    long = tools.call("search_text", {"query": "ジャンボリー"})["plaud_hits"][0]["text"]
    failed += say("ジャンボリー" in long and len(long) <= askwide.PLAUD_TEXT + 2 and long.startswith("…") and long.endswith("…"),
                  f"長い行は当たった所のまわりだけ（{len(long)} 字）")
    kana = tools.call("search_text", {"query": "たると"})
    failed += say([h["text"] for h in kana["hits"]] == ["タルトを焼いた"] and kana.get("widened"), "0 件なら、かなをそろえて探し直し、そう書く")
    plain = tools.call("search_text", {"query": "はい"})
    failed += say([h["text"] for h in plain["hits"]] == ["はい"] and "widened" not in plain, "1 件でもあれば、探し方は今までどおり")
    failed += say(askwide.wide("ヴァイオリン") == askwide.wide("ばいおりん"), "ヴァ と バ もそろえる")
    none = tools.call("search_text", {"query": "どこにもない言葉"})
    failed += say(none["hits"] == [] and none.get("message") and none["excluded_work"] == 0, "それでも無ければ、別の探し方を案内する")
    return failed


def check_reading(tools) -> int:
    failed = 0
    whole = tools.call("get_conversation", {"id": "2026-12-22|plaud|0"})["conversation"]
    failed += say(whole["total_lines"] == 360 and len(whole["lines"]) == askwide.PLAUD_LINES and whole["more"] == 60,
                  "PLAUD の録音を読む: 1 度に出す行に上限・残りの数を返す")
    near = tools.call("get_conversation", {"id": "2026-12-22|plaud|1", "around": "14:03"})["conversation"]
    failed += say([x["local"] for x in near["lines"]] == ["14:00:00", "14:05:00"] and near["total_lines"] == 3, "around で、その時刻の前後だけにしぼる")
    failed += say(all(refused(lambda a=a: tools.call("get_conversation", a)) for a in (
        {"id": "2026-12-22|plaud|7"}, {"id": "2026-12-01|plaud|0"}, {"id": "2026-12-22|plaud|1", "around": "昼"},
        {"id": "../state|plaud|0"})), "無い録音・読めない時刻・おかしな id は断る")
    return failed


def check_names(tools, base: Path) -> int:
    failed = 0
    got = tools.call("conversations_with", {"name": "はなちゃん"})
    failed += say(got["count"] == 2 and {m for c in got["conversations"] for m in c["matched"]} == {"ハナ", "ハナ2"},
                  "呼び名から、同じ人のアプリでの名前へ広げる（「ハナミズキ」さんは混ぜない）")
    failed += say(askwide.names_for(base, "お花")[0] == askwide.names_for(base, "ハナ")[0] != set(), "どの別名から聞いても同じ人になる")
    twin = tools.call("conversations_with", {"name": "たっちゃん"})
    failed += say(twin["count"] == 0 and twin["candidates"] == ["見本太郎", "見本達也"], "同じ呼び名の人が 2 人いれば、混ぜずに候補を返す")
    names = askwide.names_for(base, "見本太郎")[0]
    failed += say("太郎" in names and not names & {"たっ", "たっちゃん", "みほん", "人物9"}, "2 人にまたがる別名・本人の名前・人物N では広げない")
    failed += say(tools.call("conversations_with", {"name": "ハナ"})["count"] == 3, "名前の一部で探すのは今までどおり")
    failed += say(askwide.names_for(base, "花子") == (set(), []), "「混ぜてはいけない組」の表は、人の行として読まない")
    failed += say(askwide.names_for(None, "ハナ") == askwide.names_for(base / "nowhere", "ハナ") == (set(), []), "対応表が無ければ何も足さない")
    return failed


def check_met(tools, base: Path) -> int:
    """声に名前が付いていない日も、母艦の会った記録で答える（2026-12-26）"""
    failed = 0
    ledger = base / "state" / "met_ledger.json"
    day, clock = lifelog_mcp.local_time(BASE)[:10], lifelog_mcp.local_time(BASE)[11:16]   # 1 つ目の会話の日と時刻（この PC の時刻）

    def item(who: str, **more) -> dict:
        return {"person": who, "kind": "会った", "sure": "確か", "where": "", "what": "", "talk": "", "start": "", "end": "", **more}

    failed += say("met_days" not in tools.call("conversations_with", {"name": "はなちゃん"}), "会った記録が無ければ、何も足さない")
    days = {"2026-12-30": {"asked": True, "items": []},
            "2026-12-27": {"items": [item("はなちゃん", where="見本公園", what="散" * 200), item("ハナミズキ"), item("見本太郎")]},
            day: {"items": [item("はなちゃん", start=clock, end="", sure="たぶん")]}, "note": {"items": [item("はなちゃん")]}, "2026-12-01": None}
    ledger.write_text(json.dumps({"days": days}, ensure_ascii=False), encoding="utf-8")
    got = tools.call("conversations_with", {"name": "はなちゃん"})
    failed += say([m["day"] for m in got["met_days"]] == ["2026-12-27", day] and got["met_count"] == 2 and got["met_until"] == "2026-12-30",
                  "会った日を新しい日から・ほかの人の日は混ぜない・どの日まで見たかも返す")
    first, second = got["met_days"]
    failed += say(first["where"] == "見本公園" and len(first["what"]) == askwide.MET_TEXT and "talk" not in first and "talks" not in first
                  and got.get("note"), "空の欄は出さない・長い文は切る・声の名前より新しい日があれば、そう書く")
    failed += say(second["sure"] == "たぶん" and [t["id"] for t in second["talks"]][:1] == [f"2026-12-22|{BASE}"] and got["count"] == 2,
                  "時刻が分かる日には、その時間の会話の id を付ける・声の名前で見つかる会話は今までどおり")
    old = tools.call("conversations_with", {"name": "ハナ", "to": day})
    failed += say([m["day"] for m in old["met_days"]] == [day], "日の範囲を守る・アプリでの名前から聞いても同じ人")
    ledger.write_text(json.dumps({"days": {"2026-12-22": {"items": [item("はなちゃん")]}}}, ensure_ascii=False), encoding="utf-8")
    same = tools.call("conversations_with", {"name": "はなちゃん"})
    failed += say(same["met_count"] == 1 and "note" not in same, "声の名前でも同じ日まで見つかっていれば、注意書きは付けない")
    failed += say("met_days" not in tools.call("conversations_with", {"name": "たっちゃん"}), "同じ呼び名の人が 2 人いれば、会った日も出さない")
    lifelog_mcp.INCLUDE_WORK = False
    try:
        failed += say("met_days" not in tools.call("conversations_with", {"name": "はなちゃん"}), "--exclude-work: 台帳には職場の印が無いので付けない")
    finally:
        lifelog_mcp.INCLUDE_WORK = True
    many = {f"2026-11-{d:02d}": {"items": [item("はなちゃん"), item("はなちゃん", kind="通話・オンライン")]} for d in range(1, 31)}
    ledger.write_text(json.dumps({"days": many}, ensure_ascii=False), encoding="utf-8")
    lots = tools.call("conversations_with", {"name": "はなちゃん"})
    failed += say(len(lots["met_days"]) == askwide.MET_LIMIT and lots["met_count"] == 30, "出す数に上限・回数は日の数で全部")
    late = {"day": "2026-11-05", "from": "23:30", "to": "00:40"}
    at = lambda text: int(__import__("time").mktime(__import__("time").strptime(text, "%Y-%m-%d %H:%M")) * 1000)  # noqa: E731
    night = [("2026-11-05", {"start": at("2026-11-05 23:50"), "end": at("2026-11-06 00:20"), "title": "夜", "media": "動画"}),
             ("2026-11-06", {"start": at("2026-11-06 00:50"), "end": at("2026-11-06 01:20"), "title": "別"})]
    failed += say([(t["title"], t.get("media")) for t in lifelog_mcp.Tools._talks_then(late, night)] == [("夜", "動画")], "日をまたいだ時間でも重なりを見る")
    for bad in ("{こわれた", '{"days": []}', '{"days": {"2026-12-27": {"items": [3, {"person": null}]}}}'):
        ledger.write_text(bad, encoding="utf-8")
        failed += say("met_days" not in (broken := tools.call("conversations_with", {"name": "はなちゃん"})) and broken["count"] == 2,
                      "読めない台帳でつまずかない")
    ledger.unlink()
    return failed


def check_work_and_words(tools, home: Path, base: Path) -> int:
    failed = 0
    texts = [lifelog_mcp.told(lifelog_mcp.INSTRUCTIONS)] + [t["description"] for t in lifelog_mcp.tool_list()]
    failed += say(not any("職場の会話と、" in t or "{WORK}" in t for t in texts) and "職場の会話も返します" in texts[0],
                  "既定の起動: 職場の会話も返す、と名乗る（前は「返しません」と書いてあった）")
    lifelog_mcp.INCLUDE_WORK = False
    try:
        texts = [lifelog_mcp.told(lifelog_mcp.INSTRUCTIONS)] + [t["description"] for t in lifelog_mcp.tool_list()]
        failed += say("返しません" in texts[0] and not any("職場の会話も返します" in t or "{WORK}" in t for t in texts), "--exclude-work: 返さない、と名乗る")
        hidden = tools.call("search_text", {"query": "見積もり"})
        closed = tools.call("get_conversation", {"id": "2026-12-22|plaud|1"})
        failed += say("plaud_hits" not in hidden and closed["conversation"] is None and "三月" not in json.dumps([hidden, closed], ensure_ascii=False),
                      "--exclude-work: PLAUD の行には職場の印が無いので、1 行も出さない")
    finally:
        lifelog_mcp.INCLUDE_WORK = True
    canon = base / "digests" / "canonical" / "2026-12-22.json"
    canon.write_text("{こわれた", encoding="utf-8")
    broken = tools.call("search_text", {"query": "見積もり"})
    failed += say([h["day"] for h in broken["plaud_hits"]] == ["2026-03-05"], "読めない正本でつまずかない（ほかの日は出す）")
    alone = lifelog_mcp.Tools(home, None, {"lifelog_home": str(base / "nowhere")})
    failed += say([h["text"] for h in alone.call("search_text", {"query": "タルト"})["hits"]] == ["タルトを焼いた"]
                  and alone.call("conversations_with", {"name": "ハナ"})["count"] == 3, "母艦が無くても、答えは今までどおり")
    return failed


def check_cache() -> int:
    """控えの上限を超えても、探すたびに全部を読み直さない"""
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        (home / "records").mkdir()
        for d in range(1, 9):
            (home / "records" / f"2026-11-0{d}.json").write_text(
                json.dumps({"conversations": [talk(d * 1440, [("見本さん", f"{d} 日の話")])], "work": []}, ensure_ascii=False), encoding="utf-8")
        reader = lifelog_mcp.Reader(home)
        read: list[str] = []
        saved, lifelog_mcp.CACHE_DAYS = lifelog_mcp.CACHE_DAYS, 5
        parse, records.parse_record = records.parse_record, lambda body: (read.append("x"), parse(body))[1]
        try:
            for day in reader.days():
                reader.day(day)
            first = len(read)
            for day in reader.days():
                reader.day(day)
            again = len(read) - first
            kept = sorted(reader.cache)
            (home / "records" / "2026-11-09.json").write_text((home / "records" / "2026-11-08.json").read_text(encoding="utf-8"), encoding="utf-8")
            reader.day("2026-11-09")
            newest = sorted(reader.cache)
        finally:
            lifelog_mcp.CACHE_DAYS, records.parse_record = saved, parse
    return say(first == 8 and again == 3 and kept == [f"2026-11-0{d}" for d in range(4, 9)] and newest == [f"2026-11-0{d}" for d in range(5, 10)],
               f"控えの上限を超えた分だけ読み直す（2 回目は {again} 日。前は 8 日ぜんぶ）・新しい日を残す")


def run_all() -> int:
    with tempfile.TemporaryDirectory() as folder:
        home, base = make(folder)
        tools = lifelog_mcp.Tools(home, None, {"lifelog_home": str(base)})
        failed = check_text(tools) + check_reading(tools) + check_names(tools, base) + check_met(tools, base) \
            + check_work_and_words(tools, home, base)
    return failed + check_cache()


if __name__ == "__main__":
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    sys.exit(1 if failed else 0)
