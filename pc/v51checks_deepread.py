"""2026-12-03（s51）: Opus のまとめ読み（deepread.py）を確かめる。本物の鍵・ネット・本物の HOME は使わない。

    python pc/v51checks_deepread.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）

- 設定: 既定・時刻の順が崩れた組は使わない・上限の範囲
- いつ: 平日の 12:00／16:00・土日は night だけ・枠を過ぎたら飛ばす・前の日の night を 12:00 まで取り戻す・済んだ枠はやらない
- 材料: アプリと PLAUD を時刻の順に 1 本・文の無い間の印・長すぎるときは PLAUD と重なるアプリの文から落とす
- 1 回分: Opus（deep）・用途 deep-read・会社の会話の印・会議ごとに 2 回目・根拠の文が無いものに「要確認」・
  1 日の上限で頼まない・頼み直しても同じ断り（402）は止めて置く・混み（429）は頼み直す
- 見回り: 作った枠を覚えて 2 回作らない・記録に文を書かない・PLAUD が後から届いたら night を作り直す
- 本物を上書きしない: 偽の Drive に目印を置き、全部の確かめのあとで 1 字も変わっていない（2026-12-26。前は本物に書いていた）
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import claude  # noqa: E402
import deepread  # noqa: E402
from v6checks import say  # noqa: E402

SECRET = "ひみつの会話のことば"


def _weekday_recent() -> str:
    day = datetime.date.today() - datetime.timedelta(days=1)
    while day.weekday() >= 5:
        day -= datetime.timedelta(days=1)
    return day.isoformat()


def _ms(day: str, hh: int, mm: int, ss: int = 0) -> int:
    return int((datetime.datetime.strptime(day, "%Y-%m-%d") + datetime.timedelta(hours=hh, minutes=mm, seconds=ss))
               .timestamp() * 1000)


class Store:
    def __init__(self, day: str) -> None:
        lines = []
        for i in range(80):  # 10:00〜10:40 に 30 秒ごと
            lines.append({"time": _ms(day, 10, 0, 30 * i), "speaker": "自分" if i % 3 == 0 else "人物1",
                          "text": f"{SECRET}その{i}番目の発言で、テスト環境の鍵はそれで行きましょう"})
        lines.append({"time": _ms(day, 9, 0), "speaker": "", "text": "テレビの声", "media": "tv"})
        self.parsed = {"conversations": [{"start": _ms(day, 10, 0), "lines": lines}]}
        self.day_name = day

    def day(self, day: str):
        return self.parsed if day == self.day_name else None


class FakeCall:
    def __init__(self, fail: int | None = None) -> None:
        self.calls: list[dict] = []
        self.fail = fail

    def __call__(self, system, prompt, **kwargs):
        self.calls.append({"system": system, "prompt": prompt, **kwargs})
        if self.fail is not None:
            raise claude.ClaudeError(self.fail, "作り物の断り")
        if "--- 文 ---" in prompt and "会議の時間" not in prompt:
            data = {"summary": ["会議があった"],
                    "decided": [{"text": "鍵は先方のものを使う", "level": "決定", "quote": "テスト環境の鍵はそれで行きましょう"},
                                {"text": "根拠の無い決定", "level": "決定", "quote": "どこにも無い発言です"}],
                    "asked": [], "soon": [], "unclear": ["名前のゆれ"],
                    "meetings": [{"start": "10:00", "end": "10:40", "title": "テストの会議"},
                                 {"start": "10:10", "end": "10:30", "title": "重なる会議"},
                                 {"start": "11:00", "end": "11:05", "title": "短すぎる"}]}
        else:
            data = {"title": "鍵の話", "purpose": "鍵の決め方", "topics": [{"title": "鍵", "points": ["先方が作る"]}],
                    "decisions": [{"text": "先方の鍵で進める", "level": "決定", "quote": "鍵はそれで行きましょう"},
                                  {"text": "直すかどうか", "level": "まちがい", "quote": "無い発言"}],
                    "todos": [{"what": "先方に返す", "who": "", "due": "", "quote": "その1番目の発言で"}], "unclear": []}
        return {"text": json.dumps(data, ensure_ascii=False), "data": data, "model": "claude-opus-5-5", "usd": 0.1}


def _config(home: Path, **values) -> None:
    """設定を書く。夜の定額の枠の Fable（s54）は、試す所以外では切っておく（本物の定額の枠を呼ばないため）。
    置く先も、書かなければ一時フォルダの中（無いと、本物の Drive の「Opus のまとめ」を見つけて上書きする）"""
    values.setdefault("deep_read_night_model", None)
    values.setdefault("deep_read_folder", str(home / "drive"))
    path = home / "LifeLogPC" / "claude-config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(values), encoding="utf-8")


def check_settings(root: Path) -> int:
    failed = 0
    _config(root)
    got = deepread.settings()
    failed += say(got["on"] and got["usd"] == deepread.DEFAULT_USD and got["times"] == deepread.DEFAULT_TIMES,
                  "設定: 何も無ければ既定（使う・3.00 ドル・12:00/16:00/23:00）")
    _config(root, deep_read_times={"noon": "17:00"}, deep_read_usd=99)
    got = deepread.settings()
    failed += say(got["times"] == deepread.DEFAULT_TIMES and got["usd"] == deepread.DEFAULT_USD,
                  "設定: 時刻の順が崩れる組・範囲の外の上限は使わない")
    _config(root, deep_read_times={"night": "22:30"}, deep_read=False, deep_read_usd=1)
    got = deepread.settings()
    failed += say(got["times"]["night"] == "22:30" and not got["on"] and got["usd"] == 1.0, "設定: 替えた時刻・止める・上限")
    _config(root)
    return failed


def check_due() -> int:
    failed = 0
    t = deepread.DEFAULT_TIMES
    wed = datetime.datetime(2026, 12, 2, 12, 5)
    failed += say(deepread.due(wed, {"2026-12-01": {"night": {}}}, t) == [("2026-12-02", "noon")], "いつ: 平日 12:05 は午前")
    failed += say(deepread.due(wed.replace(hour=10), {}, t) == [("2026-12-01", "night")],
                  "いつ: 10:00 は前の日の 1 日のまとめを取り戻す（今日の午前はまだ）")
    failed += say(deepread.due(wed.replace(hour=16, minute=30), {"2026-12-01": {"night": {}}}, t) == [("2026-12-02", "four")],
                  "いつ: 16:30 は午後だけ（午前は枠を過ぎたので飛ばす）")
    sat = datetime.datetime(2026, 12, 5, 16, 30)
    failed += say(deepread.due(sat, {}, t) == [], "いつ: 土曜は午前・午後を作らない")
    failed += say(deepread.due(sat.replace(hour=23, minute=10), {}, t) == [("2026-12-05", "night")], "いつ: 土曜も 23:00 は 1 日のまとめ")
    failed += say(deepread.due(wed.replace(hour=23, minute=10), {"2026-12-02": {"night": {}}}, t) == [],
                  "いつ: 済んだ枠はもう作らない")
    return failed


def check_material(day: str) -> int:
    failed = 0
    s = deepread._at(day, "10:00")
    rows = [{"t": s + 60, "src": "A", "who": "自分", "text": "アプリの文"},
            {"t": s + 61, "src": "P", "who": "話者1", "text": "PLAUD の文"},
            {"t": s + 3600, "src": "A", "who": "人物1", "text": "あとの文"},
            {"t": s - 10, "src": "A", "who": "", "text": "範囲の外"}]
    text, counts = deepread.material(rows, s, s + 7200)
    lines = text.splitlines()
    failed += say(lines[0].endswith("A 自分: アプリの文") and lines[1].endswith("P 話者1: PLAUD の文") and "文なし" in lines[2]
                  and counts == {"lines": 3, "app": 2, "plaud": 1, "chars": len(text), "dropped": 0},
                  "材料: 時刻の順に 1 本・範囲の外は入れない・文の無い間に印")
    text, counts = deepread.material(rows, s, s + 7200, budget=60)
    failed += say("アプリの文" not in text and "PLAUD の文" in text and counts["dropped"] >= 1,
                  "材料: 長すぎるときは PLAUD と重なるアプリの文から落とす")
    return failed


def check_run(root: Path, day: str) -> int:
    failed = 0
    home = root / "home"
    out = root / "out"
    fake = FakeCall()
    logged: list[str] = []
    result = deepread.run_slot(home, Store(day), None, day, "night", logged.append, call=fake, out_dir=out)
    first = fake.calls[0] if fake.calls else {}
    failed += say(len(fake.calls) == 2 and first.get("tier") == "deep" and first.get("purpose") == "deep-read"
                  and first.get("work") is True and first.get("effort") == "medium"
                  and "テレビの声" not in first.get("prompt", ""),
                  "1 回分: Opus（deep・考える量 medium）・用途 deep-read・会社の会話の印・テレビの声は渡さない・会議ごとに 2 回目")
    noon_fake = FakeCall()
    noon = deepread.run_slot(root / "home5", Store(day), None, day, "noon", logged.append, call=noon_fake, out_dir=out)
    noon_md = (out / deepread.file_name(noon, deepread.DEFAULT_TIMES)).read_text(encoding="utf-8")
    failed += say(len(noon_fake.calls) == 1 and not noon["minutes"] and "議事録は 1 日のまとめで作ります" in noon_md,
                  "昼: 会議は要点だけ（議事録は夜に 1 回）")
    view = result.get("overview") or {}
    failed += say([m["start"] for m in view.get("meetings") or []] == ["10:00"],
                  "1 回分: 重なる会議・15 分に満たない会議は議事録にしない")
    decided = view.get("decided") or [{}, {}]
    failed += say(decided[0].get("sure") is True and decided[1].get("sure") is False,
                  "1 回分: 根拠の文が材料に無い決定に印（捨てない）")
    minutes = (result.get("minutes") or [{}])[0]
    failed += say(minutes.get("decisions", [{}, {}])[1].get("level") == "意見" and minutes.get("todos", [{}])[0].get("sure") is True,
                  "1 回分: 知らない level は「意見」に・宿題の根拠も確かめる")
    md = out / deepread.file_name(result, deepread.DEFAULT_TIMES)
    body = md.read_text(encoding="utf-8") if md.exists() else ""
    failed += say("要確認" in body and "### 10:00〜10:40" in body and (home / "deep-read" / f"{day}-night.json").exists(),
                  "置く: HOME の json と、ドライブ向けの .md（要確認の印・会議の見出し）")
    failed += say(not any(SECRET in x for x in logged), "記録: 文を書かない")
    _config(root, deep_read_usd=0)
    fake = FakeCall()
    result = deepread.run_slot(root / "home2", Store(day), None, day, "night", logged.append, call=fake, out_dir=out)
    failed += say(not fake.calls and result["stopped"] == "1 日の上限" and not (root / "home2" / "deep-read").exists(),
                  "上限: 1 日の上限を越えるなら頼まない・置かない")
    _config(root)
    result = deepread.run_slot(root / "home3", Store(day), None, day, "night", logged.append, call=FakeCall(402), out_dir=out)
    failed += say(result["stopped"] == "Claude が断りました（402）", "断り: 月の上限（402）は止めて、頼み直さない")
    try:
        deepread.run_slot(root / "home3", Store(day), None, day, "night", logged.append, call=FakeCall(429), out_dir=out)
        failed += say(False, "断り: 混み（429）は頼み直す（Stop を投げる）")
    except deepread.Stop as stop:
        failed += say(not stop.final, "断り: 混み（429）は頼み直す（Stop を投げる）")
    return failed


def fake_drive(root: Path, day: str) -> tuple[Path, dict[str, bytes]]:
    """本物の代わりの Drive。「Opus のまとめ」に、その日の本物のつもりの目印を置いて (フォルダ, 中身) を返す"""
    deepread.DRIVE_LIFELOG = root / "fake-drive" / "LifeLog"     # 絶対パスなので、どのドライブ文字を試してもここになる
    folder = deepread.DRIVE_LIFELOG / deepread.OUT_NAME
    folder.mkdir(parents=True, exist_ok=True)
    for slot in deepread.SLOTS:
        name = deepread.file_name({"day": day, "slot": slot, "label": deepread.LABELS[slot]}, deepread.DEFAULT_TIMES)
        (folder / name).write_bytes(f"目印 {slot}".encode("utf-8"))
    return folder, drive_state(folder)


def drive_state(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def check_drive(root: Path, day: str) -> int:
    """頼む先を替えた試しでは、設定に置く先が無くても、見つけた Drive には書かない。本番の道では今までどおり書く"""
    failed = 0
    folder, before = fake_drive(root, day)
    failed += say(deepread.out_folder({}) == folder, "Drive: 探すと、偽の Drive が見つかる（この確かめが効いている印）")
    _config(root, deep_read_folder="")
    config = deepread.settings()
    result = deepread.run_slot(root / "home-d1", Store(day), None, day, "night", lambda _t: None, call=FakeCall(), config=config)
    failed += say(config["folder"] is None and result["overview"] is not None
                  and (root / "home-d1" / "deep-read" / f"{day}-night.md").exists() and drive_state(folder) == before,
                  "Drive: 頼む先を替えた試しは、置く先が決まっていなければ Drive に書かない（家の PC の控えは書く）")
    now = datetime.datetime.strptime(day, "%Y-%m-%d") + datetime.timedelta(hours=23, minutes=5)
    deepread.State.home, deepread.State.store = root / "home-d2", Store(day)
    deepread.State.base, deepread.State.log, deepread.State.failures = (lambda: None), (lambda _t: None), {}
    made = deepread.tick(now, call=FakeCall())
    deepread.State.home = deepread.State.store = None
    failed += say(made == 1 and drive_state(folder) == before, "Drive: 見回りの試しも、Drive に書かない")
    _config(root)
    deepread.run_slot(root / "home-d3", Store(day), None, day, "night", lambda _t: None, call=FakeCall())
    failed += say(len(list((root / "drive").glob(f"{day} 2300 *.md"))) == 1 and drive_state(folder) == before,
                  "Drive: 設定に置く先があれば、試しでもそこへ書く")
    keep = claude.call
    try:                                                     # 本番の道（頼む先を替えない）は、今までどおり Drive に置く
        claude.call = FakeCall()
        _config(root, deep_read_folder="", deep_read_sub_over=None)
        deepread.run_slot(root / "home-d4", Store(day), None, day, "night", lambda _t: None)
    finally:
        claude.call = keep
    after = drive_state(folder)
    failed += say(set(after) == set(before) and [k for k in after if after[k] != before[k]]
                  == [deepread.file_name({"day": day, "slot": "night", "label": deepread.LABELS["night"]}, deepread.DEFAULT_TIMES)],
                  "Drive: 本番の道は、今までどおり Drive の「1日のまとめ」だけを書く")
    _config(root)
    fake_drive(root, day)                                    # 目印を戻す（あとの確かめのため）
    return failed


def check_tick(root: Path, day: str) -> int:
    failed = 0
    logged: list[str] = []
    deepread.State.home, deepread.State.store = root / "home4", Store(day)
    deepread.State.base, deepread.State.log = (lambda: None), logged.append
    deepread.State.failures = {}
    now = datetime.datetime.strptime(day, "%Y-%m-%d") + datetime.timedelta(hours=23, minutes=5)
    fake = FakeCall()
    made = deepread.tick(now, call=fake)
    again = deepread.tick(now, call=fake)
    state = deepread.read_state(root / "home4")
    failed += say(made == 1 and again == 0 and "night" in state.get(day, {}), "見回り: 作った枠を覚えて 2 回作らない")
    failed += say(not any(SECRET in x for x in logged) and any("Opus のまとめ" in x for x in logged), "見回り: 記録は数だけ")
    # PLAUD が後から届いたら、その日の 1 日のまとめを作り直す
    base = root / "mother"
    folder = base / "archive" / "plaud" / day[:4] / day[5:7]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day[8:10]}_test.md").write_text(
        f"# {day} 10:00:00\n\n- date: {day}\n- startTime: 10:00\n\n話者1 00:00:10\nPLAUD のテストの発言です\n", encoding="utf-8")
    failed += say(deepread.redo_due(base, state, datetime.date.fromisoformat(day)) == [day],
                  "PLAUD: night のあとに届いたら作り直す日に入る")
    rows, recordings, placed = deepread.plaud_rows(root / "home4", base, day)
    failed += say(recordings == 1 and placed == 1 and rows and rows[0]["src"] == "P"
                  and abs(rows[0]["t"] - (deepread._at(day, "10:00") + 30 + 10)) < 1,
                  "PLAUD: 時刻が合わなければ startTime で置く")
    deepread.State.base = lambda: base
    made = deepread.tick(now.replace(hour=23, minute=30), call=FakeCall())
    state = deepread.read_state(root / "home4")
    failed += say(made == 1 and state[day]["night"]["plaud"] == deepread.plaud_signature(base, day)
                  and deepread.redo_due(base, state, datetime.date.fromisoformat(day)) == [],
                  "PLAUD: 作り直したら印を覚えて、もう作り直さない")
    deepread.State.home = deepread.State.store = None
    return failed


class WorkCall(FakeCall):
    """仕事の前提があるときだけ ref・ledger を足して答える"""

    def __call__(self, system, prompt, **kwargs):
        got = super().__call__(system, prompt, **kwargs)
        data = got["data"]
        if "仕事の結びつけ" in (system or ""):
            if "decided" in data:
                data["decided"][0]["ref"] = "W-1"
                data["asked"] = [{"text": "先方に返す", "due": "", "quote": "その1番目の発言で", "ref": "W-999"}]
                data["ledger"] = [{"ref": "W-1", "move": "済んだらしい", "text": "鍵が決まった", "quote": "先方の鍵で進めます"},
                                  {"ref": "W-2", "move": "進んだ", "text": "済んだ項目", "quote": "先方の鍵で進めます"},
                                  {"ref": "W-1", "move": "進んだ", "text": "同じ番号の 2 つ目", "quote": "x"}]
            else:
                data["decisions"][0]["ref"] = "新"
        return got


def _mother(root: Path, day: str) -> Path:
    base = root / "mother"
    (base / "state").mkdir(parents=True, exist_ok=True)
    (base / "state" / "s32_work_guide.md").write_text("# 手引きのテスト\n案件はテストの案件だけ\n", encoding="utf-8")
    (base / "state" / "s36m_refs.json").write_text(json.dumps({"ids": {"w-1": "W-1", "w-2": "W-2", "w-3": "W-3"}}),
                                                   encoding="utf-8")
    (base / "state" / "work_for_app.json").write_text(json.dumps({"projects": [{"name": "テスト案件", "items": [
        {"id": "w-1", "state": "open", "text": "鍵の件", "day": day},
        {"id": "w-2", "state": "open", "auto": "done", "text": "済んだ件", "day": day},
        {"id": "w-3", "state": "closed", "text": "閉じた件", "day": day}]}]}, ensure_ascii=False), encoding="utf-8")
    folder = base / "archive" / "work-digest" / day[:4] / day[5:7]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day[8:10]}.md").write_text("# 仕事のまとめ\n職場のまとめのテスト: 先方の鍵で進めます\n", encoding="utf-8")
    return base


def check_work(root: Path, day: str) -> int:
    failed = 0
    base = _mother(root, day)
    out = root / "out-work"
    fake = WorkCall()
    result = deepread.run_slot(root / "home6", Store(day), base, day, "night", lambda _t: None, call=fake, out_dir=out)
    system, prompt = fake.calls[0]["system"], fake.calls[0]["prompt"]
    failed += say("手引きのテスト" in system and "W-1 " in system and "W-2" not in system and "W-3" not in system
                  and "職場のまとめのテスト" in prompt and fake.calls[1]["system"] == system,
                  "仕事: 夜は手引きと開いている台帳（済み・閉じたものは外す）を前置きに、その日の仕事のまとめを材料に")
    view = result["overview"]
    failed += say(view["decided"][0]["ref"] == "W-1" and view["asked"][0]["ref"] == ""
                  and result["minutes"][0]["decisions"][0]["ref"] == "新",
                  "仕事: W-番号は台帳の一覧にあるものと「新」だけ（無い番号は空に）")
    failed += say([x["ref"] for x in view["ledger"]] == ["W-1"] and view["ledger"][0]["sure"] is True,
                  "仕事: 台帳の動きは一覧にある番号を 1 回だけ・根拠は仕事のまとめの文でもよい")
    body = (out / deepread.file_name(result, deepread.DEFAULT_TIMES)).read_text(encoding="utf-8")
    failed += say("台帳とのつながり" in body and "W-1【済んだらしい】" in body and "（W-1）" in body
                  and result.get("work", {}).get("ledger") == 1,
                  "仕事: .md に番号と「台帳とのつながり」・数を残す")
    fake = WorkCall()
    deepread.run_slot(root / "home7", Store(day), base, day, "noon", lambda _t: None, call=fake, out_dir=out)
    failed += say("手引きのテスト" not in fake.calls[0]["system"] and "職場のまとめのテスト" not in fake.calls[0]["prompt"],
                  "仕事: 昼・夕方には仕事の前提を入れない（夜だけ）")
    saturday = datetime.date.fromisoformat(day)
    while saturday.weekday() != 5:
        saturday -= datetime.timedelta(days=1)
    fake = WorkCall()
    deepread.run_slot(root / "home8", Store(saturday.isoformat()), base, saturday.isoformat(), "night", lambda _t: None,
                      call=fake, out_dir=out)
    failed += say("手引きのテスト" not in fake.calls[0]["system"], "仕事: 土日は、その日の仕事のまとめが無ければ入れない")
    _config(root, deep_read_work=False)
    fake = WorkCall()
    deepread.run_slot(root / "home9", Store(day), base, day, "night", lambda _t: None, call=fake, out_dir=out)
    failed += say("手引きのテスト" not in fake.calls[0]["system"], "仕事: deep_read_work: false で入れない")
    _config(root)
    return failed


def check_links(root: Path, day: str) -> int:
    """34-22: night だけ、その日の確かな繋がりを短く足す。たぶん・職場は足さない。deep_read_links: false で足さない。上限を守る"""
    failed = 0
    base = _mother(root, day)
    events = [
        {"id": "e1", "day": day, "start": f"{day}T09:00", "kind": "talk", "title": "朝の話（3行）", "extra": {}},
        {"id": "e2", "day": day, "start": f"{day}T09:05", "kind": "payment", "title": "300円 ラーメン屋（カードのメール）｜位置: 渋谷駅近く", "extra": {}},
        {"id": "e3", "day": day, "start": f"{day}T09:10", "kind": "photo", "title": "写真たぶんの結び", "extra": {}},
        {"id": "e4", "day": day, "start": f"{day}T09:15", "kind": "work_meeting", "title": "週次の打合せ", "extra": {}},
    ] + [{"id": f"m{i}", "day": day, "start": f"{day}T10:{i:02d}", "kind": "photo", "title": f"写真{i}枚", "extra": {}} for i in range(20)]
    links = [{"a": "e1", "b": "e2", "tier": "確か", "status": "auto"}, {"a": "e1", "b": "e3", "tier": "たぶん", "status": "auto"},
             {"a": "e1", "b": "e4", "tier": "確か", "status": "auto"}] \
        + [{"a": "e1", "b": f"m{i}", "tier": "確か", "status": "auto"} for i in range(20)]
    for sub, rows in (("events", events), ("links", links)):
        folder = base / "digests" / sub
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{day}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    out = root / "out-links"
    _config(root)
    failed += say(deepread.settings()["links"] is True and deepread.settings()["links_max"] == 12,
                  "34-22 設定: 既定は使う・12 本まで")
    fake = FakeCall()
    result = deepread.run_slot(root / "home-l1", Store(day), base, day, "night", lambda _t: None, call=fake, out_dir=out)
    prompt = fake.calls[0]["prompt"]
    failed += say("確かな繋がり" in prompt and "ラーメン屋" in prompt and "たぶんの結び" not in prompt and "週次の打合せ" not in prompt,
                  "34-22: night の頼みに確かな繋がりを足す（たぶん・職場は足さない）")
    failed += say(prompt.count("・09:") + prompt.count("・10:") <= 12 and result.get("links") == 12, "34-22: 12 本で切る")
    failed += say("確かな繋がり" not in fake.calls[1]["prompt"], "34-22: 会議ごとの 2 回目には足さない")
    fake = FakeCall()
    deepread.run_slot(root / "home-l2", Store(day), base, day, "noon", lambda _t: None, call=fake, out_dir=out)
    failed += say("確かな繋がり" not in fake.calls[0]["prompt"], "34-22: 昼・夕方には足さない（夜だけ）")
    _config(root, deep_read_links=False)
    fake = FakeCall()
    deepread.run_slot(root / "home-l3", Store(day), base, day, "night", lambda _t: None, call=fake, out_dir=out)
    failed += say("確かな繋がり" not in fake.calls[0]["prompt"], "34-22: deep_read_links: false で足さない")
    _config(root, deep_read_links_max=2)
    fake = FakeCall()
    result = deepread.run_slot(root / "home-l4", Store(day), base, day, "night", lambda _t: None, call=fake, out_dir=out)
    failed += say(result.get("links") == 2, "34-22: deep_read_links_max で本数を替えられる")
    fake = FakeCall()
    _config(root)
    deepread.run_slot(root / "home-l5", Store(day), None, day, "night", lambda _t: None, call=fake, out_dir=out)
    failed += say("確かな繋がり" not in fake.calls[0]["prompt"], "34-22: 母艦が無ければ足さない（今までどおり）")
    return failed


class FakeSub:
    """定額の枠の作り物（FakeCall と同じ答えを、文で返す）"""

    def __init__(self, fail: bool = False, fail_model: str | None = None) -> None:
        self.inner = FakeCall()
        self.fail = fail
        self.fail_model = fail_model
        self.models: list = []

    def __call__(self, system, prompt, model=None):
        self.models.append(model)
        if self.fail or (model and model == self.fail_model):
            raise RuntimeError("作り物のログイン切れ")
        got = self.inner(system, prompt)
        return json.dumps(got["data"], ensure_ascii=False), f"claude-{model or 'opus'}", 0.25


def check_sub(root: Path, day: str) -> int:
    failed = 0
    failed += say(deepread.settings()["sub_over"] == 80.0, "定額の枠: 既定は今月の API が 80 ドル以上で回す")
    _config(root, deep_read_sub_over=None)
    off = deepread.settings()["sub_over"]
    _config(root, deep_read_sub_over=50)
    failed += say(off is None and deepread.settings()["sub_over"] == 50.0, "定額の枠: null で使わない・額を替えられる")
    _config(root)
    claude.append_ledger({"purpose": "check", "model": "claude-opus-5-5", "usd": 85.0})
    api, sub = FakeCall(), FakeSub()
    logged: list[str] = []
    result = deepread.run_slot(root / "home10", Store(day), None, day, "night", logged.append, call=api, sub=sub,
                               out_dir=root / "out-sub")
    rows = [json.loads(x) for x in claude.ledger_path().read_text(encoding="utf-8").splitlines() if x.strip()]
    mine = [r for r in rows if r.get("purpose") == "deep-read"]
    failed += say(not api.calls and len(sub.inner.calls) == 2 and result["via"] == ["subscription", "subscription"]
                  and result["usd"] == 0.0 and len(mine) == 2
                  and all(r.get("via") == "subscription" and r.get("usd") == 0.0 and r.get("usd_equiv") == 0.25 for r in mine),
                  "定額の枠: 今月の API が 80 ドル以上なら API を使わず定額の枠で・帳簿は usd 0 と via・目安")
    body = (root / "out-sub" / deepread.file_name(result, deepread.DEFAULT_TIMES)).read_text(encoding="utf-8")
    failed += say("定額の枠（Claude Code）で作りました" in body and not any(SECRET in x for x in logged),
                  "定額の枠: .md に印・記録に文を書かない")
    try:
        deepread.run_slot(root / "home11", Store(day), None, day, "night", logged.append, call=api,
                          sub=FakeSub(fail=True), out_dir=root / "out-sub")
        failed += say(False, "定額の枠: だめなら API に戻さず、頼み直す（Stop）")
    except deepread.Stop as stop:
        failed += say(not stop.final and not api.calls, "定額の枠: だめなら API に戻さず、頼み直す（Stop）")
    _config(root, deep_read_sub_over=None)
    api = FakeCall()
    deepread.run_slot(root / "home12", Store(day), None, day, "night", logged.append, call=api, sub=FakeSub(),
                      out_dir=root / "out-sub")
    failed += say(len(api.calls) == 2, "定額の枠: 使わない設定なら、80 ドルを越えていても API")
    _config(root)
    return failed


def check_night(root: Path, day: str) -> int:
    """s54: 夜は定額の枠の Fable を先に。だめならその回だけ今までの道。昼・夕方は今までどおり"""
    failed = 0
    path = root / "LifeLogPC" / "claude-config.json"
    path.write_text("{}", encoding="utf-8")
    failed += say(deepread.settings()["night_model"] == "fable", "夜: 既定は定額の枠の Fable")
    path.write_text(json.dumps({"deep_read_night_model": "gpt"}), encoding="utf-8")
    failed += say(deepread.settings()["night_model"] == "fable", "夜: 知らない名前は使わない（既定のまま）")
    path.write_text(json.dumps({"deep_read_night_model": "opus"}), encoding="utf-8")
    failed += say(deepread.settings()["night_model"] == "opus", "夜: opus に替えられる")
    # 前の確かめで今月の API が 85 ドルになっているので、80 ドル越えの定額の枠は切って「今までの道」を API にする
    path.write_text(json.dumps({"deep_read_sub_over": None}), encoding="utf-8")
    api, sub = FakeCall(), FakeSub()
    logged: list[str] = []
    result = deepread.run_slot(root / "home20", Store(day), None, day, "night", logged.append, call=api, sub=sub,
                               out_dir=root / "out-night")
    failed += say(not api.calls and sub.models == ["fable", "fable"] and result["via"] == ["subscription:fable"] * 2
                  and result["usd"] == 0.0, f"夜: 1 回目も議事録も定額の枠の Fable で・API は使わない {sub.models} {result['via']}")
    body = (root / "out-night" / deepread.file_name(result, deepread.DEFAULT_TIMES)).read_text(encoding="utf-8")
    failed += say("（Fable）" in body.splitlines()[0] and "定額の枠（Claude Code）の Fable で作りました" in body,
                  "夜: .md の題と印に Fable")
    api, sub = FakeCall(), FakeSub(fail_model="fable")
    result = deepread.run_slot(root / "home21", Store(day), None, day, "night", logged.append, call=api, sub=sub,
                               out_dir=root / "out-night")
    failed += say(len(api.calls) == 2 and result["via"] == ["api", "api"] and result["overview"] is not None
                  and any("今までの道で作ります" in x for x in logged),
                  f"夜: 定額の枠の Fable がだめなら、その回は今までの道（API の Opus）で作る {result['via']}")
    api, sub = FakeCall(), FakeSub()
    deepread.run_slot(root / "home22", Store(day), None, day, "noon", logged.append, call=api, sub=sub,
                      out_dir=root / "out-night")
    failed += say(len(api.calls) == 1 and sub.models == [], "夜: 昼のまとめは今までどおり API の Opus")
    _config(root, deep_read_sub_over=None)
    api, sub = FakeCall(), FakeSub()
    deepread.run_slot(root / "home23", Store(day), None, day, "night", logged.append, call=api, sub=sub,
                      out_dir=root / "out-night")
    failed += say(len(api.calls) == 2 and sub.models == [], "夜: null なら今までの道だけ")
    _config(root)
    seen = {}
    import subscription

    keep = subscription.config, subscription.status, subscription.ask
    try:
        subscription.config = lambda: {"exe": __file__, "models": {"deep": "opus"}}
        subscription.status = lambda: {}

        def fake_ask(system, prompt, tier, schema, route, purpose, effort=None):
            seen.update(model=route["models"][tier], effort=effort)
            return "{}", "claude-fable", 0.1
        subscription.ask = fake_ask
        deepread.subscription_ask("s", "p", model="fable")
    finally:
        subscription.config, subscription.status, subscription.ask = keep
    failed += say(seen == {"model": "fable", "effort": "medium"}, f"夜: 定額の枠には --model fable・考える深さは medium {seen}")
    return failed


def check_rules() -> int:
    return say("さん" not in deepread.SYSTEM_RULES and "@" not in deepread.SYSTEM_RULES,
               "指示文: 人の名前・宛先を入れない（公開のリポジトリ）")


def run_all() -> int:
    failed = 0
    keep = os.environ.get("LOCALAPPDATA")
    keep_drive = deepread.DRIVE_LIFELOG
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        os.environ["LOCALAPPDATA"] = str(root)
        try:
            day = _weekday_recent()
            folder, before = fake_drive(root, day)           # ほかの何より先に。ここから本物の Drive は見えない
            for check in (lambda: check_drive(root, day), lambda: check_settings(root), check_due, lambda: check_material(day),
                          lambda: check_run(root, day), lambda: check_tick(root, day), lambda: check_work(root, day), lambda: check_links(root, day),
                          lambda: check_sub(root, day), lambda: check_night(root, day), check_rules):
                try:
                    failed += check()
                except Exception as error:  # noqa: BLE001 — 1 つが落ちても、ほかは確かめる
                    import traceback

                    traceback.print_exc()
                    failed += say(False, f"deepread の確かめが途中で落ちました: {error!r}")
            failed += say(drive_state(folder) == before, "Drive: 全部の確かめのあとも、目印は 1 字も変わっていない")
        finally:
            deepread.DRIVE_LIFELOG = keep_drive
            if keep is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = keep
            claude.LEDGER.reset(None)
            time.sleep(0)
    return failed


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(main())
