"""会話を開いたとき PLAUD の文で見せるか・Opus のまとめで違う人の「自分」を外すか（askwide.py・lifelog_mcp.py・deepread.py。2026-12-25）

    python pc/v88checks_opentext.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の記録・本物の母艦には触れない（一時フォルダ・作り物の名前と文）。
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deepread  # noqa: E402
import lifelog_mcp  # noqa: E402
import notme  # noqa: E402
import records  # noqa: E402
from v6checks import say  # noqa: E402

DAY = "2026-12-22"


def ms(clock: str, day: str = DAY) -> int:
    return int(datetime.datetime.fromisoformat(f"{day}T{clock}").timestamp() * 1000)


def talk(start: str, end: str, lines: list[tuple[str, str | None, str]], end_day: str = DAY) -> dict:
    return {"start": records.iso_ms(ms(start)), "end": records.iso_ms(ms(end, end_day)), "title": "見本", "points": [],
            "lines": [{"time": records.iso_ms(ms(t)), "speaker": who, "speakerID": "me" if who == "自分" else None, "text": text}
                      for t, who, text in lines]}


def row(clock: str, text: str, source: str = "plaud", rec: int | None = 0, voice: str | None = None, **more) -> dict:
    return {"time": clock, "source": source, "rec": rec if source == "plaud" else None, "speaker": None, "plaud_speaker": voice,
            "text": text, **more}


def make(folder: str) -> tuple[Path, Path]:
    home, base = Path(folder) / "LifeLogPC", Path(folder) / "mother"
    (home / "records").mkdir(parents=True)
    (base / "digests" / "canonical").mkdir(parents=True)
    talks = [talk("10:00:00", "10:10:00", [("10:00:05", "自分", "きょうのおだいは三つです"), ("10:05:00", "ハナ", "けんとうします")]),
             talk("12:00:00", "12:10:00", [("12:01:00", "自分", "昼の話")]),
             talk("14:00:00", "14:10:00", [("14:01:00", "自分", "時刻の合わない録音")]),
             talk("16:00:00", "16:10:00", [("16:01:00", "自分", "二行だけ")]),
             talk("18:00:00", "18:10:00", [("18:01:00", "自分", "まったく別の話をしていた会話")]),
             talk("23:50:00", "00:10:00", [("23:51:00", "自分", "夜の行 1、夜の行 2、夜ふけの話")], end_day="2026-12-23")]
    (home / "records" / f"{DAY}.json").write_text(json.dumps({"conversations": talks, "work": []}, ensure_ascii=False), encoding="utf-8")
    lines = [row("09:59:30", "前の話", voice="話者1"),
             row("10:00:04", "今日のおだいは三つです", voice="見本 本人"),
             row("10:01:00", "見積もりから話します", voice="話者2", speaker="ハナ"),
             row("10:02:00", "番号だけの人の発言", voice="話者3", self_off={"was": "自分", "sim": -0.3}),
             row("10:03:00", "PLAUD が拾わなかった行", "app", speaker="ハナ"),
             row("10:03:30", "弱い行", "app", weak=True),
             row("10:04:00", "十日までに出します", voice="話者2", conflict_with=["10:04:10"]),
             row("10:20:00", "次の話", voice="話者1")]
    lines += [row(f"14:0{i}:00", f"合っていない {i}", rec=1, voice="話者1") for i in range(1, 6)]
    lines += [row(f"16:0{i}:00", f"少ない {i}", rec=2, voice="話者1") for i in range(1, 3)]
    lines += [row(f"23:5{i}:00", f"夜の行 {i}", rec=2, voice="話者1") for i in range(1, 5)]
    lines += [row(f"18:0{i}:00", f"時刻のずれた録音の文 {i}", rec=2, voice="話者1") for i in range(1, 6)]
    lines.sort(key=lambda x: x["time"])
    body = {"recordings": [{"clock": "aligned"}, {"clock": "start_time"}, {"clock": "aligned"}], "lines": lines}
    (base / "digests" / "canonical" / f"{DAY}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return home, base


def check_open(tools, base: Path) -> int:
    failed = 0
    ask = lambda clock, **more: tools.call("get_conversation", {"id": f"{DAY}|{ms(clock)}", **more})["conversation"]  # noqa: E731
    got = ask("10:00:00")
    failed += say([x["text"] for x in got["lines"]] == ["今日のおだいは三つです", "見積もりから話します", "番号だけの人の発言",
                                                        "PLAUD が拾わなかった行", "十日までに出します"],
                  "PLAUD の文と、PLAUD が拾わなかった家の PC の文を時刻の順に（前後の会話・弱い行は入れない）")
    failed += say([x["from"] for x in got["lines"]] == ["plaud", "plaud", "plaud", "app", "plaud"] and got["plaud"] == [f"{DAY}|plaud|0"]
                  and got["app_lines"] == 2 and got["text_from"], "どちらの文か・PLAUD の録音の id・元の行の数を添える")
    failed += say(got["left_out"] == 1, "省いた弱い行の数を書く（黙って落とさない）")
    who = [(x["speaker"], x.get("voice")) for x in got["lines"]]
    failed += say(who == [("自分", None), ("ハナ", None), (None, "話者3"), ("ハナ", None), (None, "話者2")],
                  "PLAUD が持ち主と名付けた声は自分・番号だけの声は voice に残す")
    failed += say(got["lines"][2]["speaker_was"] == "自分" and got["lines"][4]["unsure"] is True, "外した「自分」の札と、食い違いの印も見せる")
    failed += say(got["title"] == "見本" and got["id"] == f"{DAY}|{ms('10:00:00')}", "見出しや id は今までどおり")
    raw = ask("10:00:00", raw=True)
    failed += say([x["text"] for x in raw["lines"]] == ["きょうのおだいは三つです", "けんとうします"] and "plaud" not in raw, "raw で家の PC の元の行")
    failed += say([x["text"] for x in ask("12:00:00")["lines"]] == ["昼の話"], "PLAUD の無い会話は今までどおり")
    failed += say([x["text"] for x in ask("14:00:00")["lines"]] == ["時刻の合わない録音"], "時刻を合わせていない録音の文は使わない")
    failed += say([x["text"] for x in ask("16:00:00")["lines"]] == ["二行だけ"], "PLAUD の行が少なすぎるときは今までどおり")
    apart = ask("18:00:00")
    failed += say([x["text"] for x in apart["lines"]] == ["まったく別の話をしていた会話"] and apart["plaud"] == [f"{DAY}|plaud|2"]
                  and apart["plaud_note"] and "text_from" not in apart, "文が重ならないときは差し替えず、PLAUD の録音の在りかだけ添える")
    failed += say([x["text"] for x in ask("23:50:00")["lines"]] == [f"夜の行 {i}" for i in range(1, 5)], "日をまたいだ会話は、その日の終わりまで")
    path = base / "digests" / "canonical" / f"{DAY}.json"
    keep = path.read_text(encoding="utf-8")
    path.write_text(keep.replace("今日のおだいは三つ", "明日のおだいは三つ"), encoding="utf-8")
    failed += say("明日" in ask("10:00:00")["lines"][0]["text"], "正本が変わったら読み直す")
    path.write_text("{こわれた", encoding="utf-8")
    failed += say([x["text"] for x in ask("10:00:00")["lines"]] == ["きょうのおだいは三つです", "けんとうします"], "正本が壊れていても、今までの行で答える")
    path.write_text(keep, encoding="utf-8")
    lifelog_mcp.INCLUDE_WORK = False
    try:
        closed = ask("10:00:00")
    finally:
        lifelog_mcp.INCLUDE_WORK = True
    failed += say([x["text"] for x in closed["lines"]] == ["きょうのおだいは三つです", "けんとうします"], "--exclude-work では PLAUD の文を使わない（職場の印が無い）")
    tool = next(t for t in lifelog_mcp.tool_list() if t["name"] == "get_conversation")
    failed += say("raw" in tool["inputSchema"]["properties"] and "voice" in tool["description"], "道具の説明に raw と voice がある")
    return failed


def check_summary(home: Path) -> int:
    failed = 0
    parsed = records.parse_record(json.loads((home / "records" / f"{DAY}.json").read_text(encoding="utf-8")))
    folder = home / notme.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{DAY}.json").write_text(json.dumps({"off": [[ms("12:01:00"), -0.2], [ms("10:05:00"), -0.2]]}), encoding="utf-8")
    names = {r["text"]: r["who"] for r in deepread.app_rows(parsed, notme.off_times(home, DAY))}
    failed += say(names["昼の話"] == "" and names["きょうのおだいは三つです"] == "自分" and names["けんとうします"] == "ハナ",
                  "Opus のまとめ: 声が本人と違う行だけ「自分」と書かない（ほかの名前の行は触らない）")
    failed += say({r["text"]: r["who"] for r in deepread.app_rows(parsed)}["昼の話"] == "自分", "一覧が無ければ今までどおり")
    (home / "config.json").write_text(json.dumps({"not_me": {"enabled": False}}), encoding="utf-8")
    failed += say(notme.off_times(home, DAY) == {}, "config.json で止めると、まとめでも元の札に戻る")
    (home / "config.json").unlink()
    source = Path(deepread.__file__).read_text(encoding="utf-8")
    failed += say("app_rows(parsed, notme.off_times(home, day))" in source, "まとめを作る所が一覧を渡している")
    return failed


def run_all() -> int:
    with tempfile.TemporaryDirectory() as folder:
        home, base = make(folder)
        tools = lifelog_mcp.Tools(home, None, {"lifelog_home": str(base)})
        return check_open(tools, base) + check_summary(home)


if __name__ == "__main__":
    n = run_all()
    print("すべて OK" if n == 0 else f"NG {n}")
    sys.exit(1 if n else 0)
