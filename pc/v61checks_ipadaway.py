"""2026-12-05（s61）: 外出中に家の iPad が拾った行に夜に印を付ける分を確かめる（s61away.py・s58sound.merged_feed・s29pc の夜の 1 段）。
本物の HOME・母艦・同期フォルダは使わない（一時フォルダ）。時差に頼らない（時刻はすべて +09:00 か Z を書いた形）。

    python pc/v61checks_ipadaway.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

- 外出のあいだ: 家の滞在の終わり〜次の家の滞在の始まりで、あいだに外の滞在があるときだけ。切れ目が長ければ切る。
  「たぶん自宅」も家。日をまたぐ滞在（〜00:00）も読む
- 印を付ける幅: 出てから 10 分のあと・戻る 5 分前まで（仮）
- iPad の行: iPad の音声の一覧にあり、ほかの端末の一覧に無い名前だけ。時計（-w）・iPhone・両方にある名前・名前の無い行には付けない。
  自分・名前のある人の行にも付ける。もう放送の印のある行はそのまま
- 夜の 1 段: HOME/s61away/<日>.json に印と数だけ（文は書かない）。変わらなければ前の答え。止める・同期フォルダが無い・iPad が無い
- GET /media-marks: s53・s58 の印に足す（同じ行は前のものを残す）。s58 を止めても出す。s61 を止めれば出さない
名前・文・音声の名前はすべて作り物。
"""

from __future__ import annotations

import datetime
import inspect
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if not any(mark in os.environ.get("LOCALAPPDATA", "")
           for mark in ("v25s", "v26s", "v27s", "v30s", "v31s", "v32s", "v33s", "v34s", "v35s", "v55s", "v57s", "v60s", "v61s")):
    os.environ["LOCALAPPDATA"] = str(Path(tempfile.mkdtemp(prefix="v61s-local-")))

import s61away as A  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text + (f"（{detail}）" if detail and not ok else ""))

DAY = "2030-01-02"
PAD, PHONE = "aaaa1111", "bbbb2222"


def iso(hm: str, day: str = DAY) -> str:
    """日本時間の時刻を Z の形に（2030-01-02 10:00 +09:00 → 2030-01-02T01:00:00.000Z）"""
    t = datetime.datetime.fromisoformat(f"{day}T{hm}:00+09:00").astimezone(datetime.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def stays() -> dict:
    # 前の日の夜から家 → 08:00 に出る → 外（駅・職場）→ 19:00 に家
    return {"2030-01-01": {"stays": [{"s": "20:00", "e": "00:00", "label": "自宅"}]},
            DAY: {"stays": [{"s": "07:00", "e": "08:00", "label": "自宅"},
                            {"s": "08:10", "e": "08:30", "label": "見本駅から100m"},
                            {"s": "08:40", "e": "18:30", "label": "職場"},
                            {"s": "18:40", "e": "18:50", "label": "見本駅から50m"},
                            {"s": "19:00", "e": "23:00", "label": "たぶん自宅"}]}}


def line(hm: str, audio: str | None, speaker: str = "人物100001", sid: str | None = "100001", media: str | None = None) -> dict:
    out = {"time": iso(hm), "text": "見本の文", "speaker": speaker, "speakerID": sid}
    if audio is not None:
        out["audio"] = audio
    if media:
        out["media"] = media
    return out


def record() -> dict:
    return {"conversations": [
        {"start": iso("07:30"), "place": "たぶん自宅", "lines": [
            line("07:30", "20300102-073000.m4a"),                     # 家にいたとき（iPad）→ 付けない
            line("08:05", "20300102-080500.m4a")]},                   # 出てすぐ（10 分以内）→ 付けない
        {"start": iso("10:00"), "place": "たぶん自宅", "lines": [
            line("10:00", "20300102-100000.m4a"),                     # 外出中の iPad → 付ける
            line("10:01", "20300102-100000.m4a", "自分", "me"),       # iPad が自分と聞いた → 付ける
            line("10:02", "20300102-100200.m4a", media="テレビ"),    # もう印 → そのまま
            line("10:03", "20300102-100300.m4a")]},                   # 両方の一覧にある名前 → 付けない
        {"start": iso("12:00"), "place": "職場", "lines": [
            line("12:00", "20300102-120000-w.m4a", "自分", "me"),    # 時計 → 付けない
            line("12:01", "20300102-120100.m4a", "見本A", "7"),       # iPhone → 付けない
            line("12:02", None),                                      # 名前の無い行 → 付けない
            line("12:03", "20300102-120300.m4a")]},                   # だれの音声か分からない → 付けない
        {"start": iso("18:57"), "place": "たぶん自宅", "lines": [
            line("18:57", "20300102-185700.m4a")]},                   # 帰りぎわ（5 分前から）→ 付けない
        {"start": iso("21:00"), "place": "たぶん自宅", "lines": [
            line("21:00", "20300102-210000.m4a")]},                   # 帰ってから → 付けない
    ]}


def make(tmp: Path, with_pad: bool = True) -> tuple[Path, Path, Path]:
    home, base, sync = tmp / "home", tmp / "mother", tmp / "sync"
    (home / "records").mkdir(parents=True)
    (base / "state").mkdir(parents=True)
    sync.mkdir()
    (home / "records" / f"{DAY}.json").write_text(json.dumps(record(), ensure_ascii=False), encoding="utf-8")
    (base / A.STAYS_FILE).write_text(json.dumps({"days": stays()}, ensure_ascii=False), encoding="utf-8")
    pad_names = ["20300102-073000.m4a", "20300102-080500.m4a", "20300102-100000.m4a", "20300102-100200.m4a",
                 "20300102-100300.m4a", "20300102-185700.m4a", "20300102-210000.m4a"]
    phone_names = ["20300102-100300.m4a", "20300102-120000-w.m4a", "20300102-120100.m4a"]
    (sync / f"audio-{PAD}.json").write_text(json.dumps({n: "id" for n in pad_names}), encoding="utf-8")
    (sync / f"audio-{PHONE}.json").write_text(json.dumps({n: "id" for n in phone_names}), encoding="utf-8")
    (sync / f"アプリの状態（{PHONE}）.json").write_text(json.dumps({"device": PHONE, "kind": "iPhone"}), encoding="utf-8")
    if with_pad:
        (sync / f"アプリの状態（{PAD}）.json").write_text(json.dumps({"device": PAD, "kind": "iPad"}), encoding="utf-8")
    return home, base, sync


def check_spans() -> int:
    failed = 0
    spans = A.away_spans(A.stays_list(stays()))
    leave, back = A._clock(DAY, "08:00"), A._clock(DAY, "19:00")
    failed += say(spans == [(leave, back)], "外出のあいだは 家の終わり〜次の家の始まり（「たぶん自宅」も家）", f"{spans}")
    over = A.stays_list({"2030-01-01": {"stays": [{"s": "20:00", "e": "00:00", "label": "自宅"}]}})
    failed += say(over[0][1] - over[0][0] == 4 * 3600, "〜00:00 は日をまたぐ")
    # 家の滞在だけ（夜の切れ目があっても外が無ければ外出にしない）
    only_home = {DAY: {"stays": [{"s": "00:10", "e": "01:00", "label": "自宅"}, {"s": "07:00", "e": "08:00", "label": "自宅"}]}}
    failed += say(A.away_spans(A.stays_list(only_home)) == [], "外の滞在が無ければ外出にしない")
    # 外の滞在のあと長い切れ目 → そこで切る
    hole = {DAY: {"stays": [{"s": "08:00", "e": "08:30", "label": "自宅"}, {"s": "09:00", "e": "10:00", "label": "見本の店"},
                            {"s": "20:00", "e": "21:00", "label": "自宅"}]}}
    got = A.away_spans(A.stays_list(hole))
    failed += say(got == [(A._clock(DAY, "08:30"), A._clock(DAY, "10:00"))], "滞在の切れ目が長ければ、分かる所で切る", f"{got}")
    # まだ帰っていない → 分かる所まで
    out = {DAY: {"stays": [{"s": "07:00", "e": "08:00", "label": "自宅"}, {"s": "08:10", "e": "12:00", "label": "職場"}]}}
    failed += say(A.away_spans(A.stays_list(out)) == [(A._clock(DAY, "08:00"), A._clock(DAY, "12:00"))], "帰っていなければ分かる所まで")
    wins = A.windows([(0.0, 800.0), (0.0, 1200.0)])
    failed += say(wins == [(600.0, 900.0)], "幅は出て 10 分のあと〜戻る 5 分前（短い外出は幅なし）", f"{wins}")
    failed += say(A._clock(DAY, "24:00") == A._clock("2030-01-03", "00:00") and A._clock(DAY, "x") is None
                  and A._clock("12/3", "10:00") is None, "時刻の読み")
    failed += say(A.stays_list({DAY: {"stays": [None, {"s": "ab"}, {"s": "10:00", "label": None}]}}) ==
                  [(A._clock(DAY, "10:00"), A._clock(DAY, "10:00"), False)], "おかしな滞在でも落ちない")
    return failed


def check_marks() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home, base, sync = make(Path(folder))
        kinds = A.device_kinds(sync)
        failed += say(kinds == {PAD: "pad", PHONE: "phone"}, "端末の種類は「アプリの状態」の kind から", f"{kinds}")
        pad, other, _ = A.audio_names(sync, kinds)
        wins = A.windows(A.away_spans(A.stays_list(stays())))
        got = A.marks_for_day(record(), wins, pad, other)
        times = [m["time"] for m in got["marks"]]
        failed += say(times == [iso("10:00"), iso("10:01")], "外出中の iPad の行だけ（自分と聞いた行も）", f"{times}")
        failed += say(all(m["kind"] == A.KIND for m in got["marks"]), "種類は「家の iPad（外出中）」")
        c = got["counts"]
        failed += say(c["already_media"] == 1 and c["both_names"] == 1 and c["conversations"] == 1 and c["marked"] == 2
                      and c["watch_or_phone_in_away"] == 2, "数（もう印・両方の名前・時計と iPhone は付けない）", f"{c}")
        failed += say(not A.is_pad_audio("x-i.m4a", {"x-i.m4a"}, set()) and not A.is_pad_audio(None, set(), set()),
                      "取り込み・名前の無い行は iPad の行ではない")
        failed += say(A.device_kinds(sync, {"s61_pad_devices": ["cccc3333", "だめ"]}).get("cccc3333") == "pad",
                      "config で iPad の印を足せる")
        big = {"conversations": [{"lines": [line("10:00", "20300102-100000.m4a") for _ in range(A.MAX_MARKS + 1)]}]}
        failed += say(A.marks_for_day(big, wins, pad, other)["marks"] == [], "1 日の上限を越える答えは出さない")
        failed += say(A.marks_for_day({"conversations": [None, {"lines": [None, {"time": "きのう"}]}]}, wins, pad, other)["marks"] == [],
                      "おかしな記録でも落ちない")

        cfg = {"sync_folder": str(sync)}
        today = datetime.date(2030, 1, 3)
        res = A.nightly(home, base, today, cfg)
        out = home / A.FOLDER / f"{DAY}.json"
        failed += say(res["status"] == "ok" and out.is_file() and res["days"][DAY]["marked"] == 2, "夜の 1 段: 日ごとに置く", f"{res}")
        body = json.loads(out.read_text(encoding="utf-8"))
        failed += say("見本の文" not in json.dumps(body, ensure_ascii=False) and "20300102" not in json.dumps(body["marks"]),
                      "置くのは印と数だけ（文・音声の名前は書かない）")
        again = A.nightly(home, base, today, cfg)
        failed += say(again["days"][DAY].get("same") is True, "変わらなければ前の答えを使う")
        failed += say(A.nightly(home, base, today, dict(cfg, s61_ipad_away=False)) == {"status": "off"}, "止められる")
        failed += say(A.nightly(home, base, today, {"sync_folder": str(Path(folder) / "無い")})["status"] == "no_sync",
                      "同期フォルダが無ければ何もしない")
        failed += say(A.nightly(home, None, today, cfg)["status"] == "no_stays", "滞在が無ければ何もしない")

        items = A.items(home, today)
        failed += say([x["line_time"] for x in items] == [iso("10:00"), iso("10:01")]
                      and all(set(x) == {"id", "day", "line_time", "kind", "source"} and x["source"] == "ipad_away"
                              and x["id"] == f"{DAY}|{x['line_time']}" for x in items), "GET /media-marks に足す形", f"{items}")
        failed += say(A.items(home, datetime.date(2030, 2, 1)) == [] and A.items(None) == [], "古い日・HOME 無しは出さない")

        import s58sound
        feed = s58sound.merged_feed(home, {}, today)
        failed += say(feed["available"] and sum(1 for x in feed["items"] if x.get("source") == "ipad_away") == 2,
                      "merged_feed に s61 の印が入る", f"{feed}")
        only = s58sound.merged_feed(home, {"s58_sound_marks": False, "s53_opus": False}, today)
        failed += say(only["available"] and len(only["items"]) == 2, "s53・s58 を止めても s61 の印は出す", f"{only}")
        off = s58sound.merged_feed(home, {"s61_ipad_away": False}, today)
        failed += say(not any(x.get("source") == "ipad_away" for x in off.get("items") or []), "\"s61_ipad_away\": false なら出さない")

    with tempfile.TemporaryDirectory() as folder:
        home, base, sync = make(Path(folder), with_pad=False)
        failed += say(A.nightly(home, base, datetime.date(2030, 1, 3), {"sync_folder": str(sync)})["status"] == "no_pad",
                      "iPad が無ければ何もしない")
    return failed


def check_wiring() -> int:
    import s29pc
    import s58sound

    failed = 0
    src = inspect.getsource(s29pc.night)
    failed += say("s61away.nightly" in src and "s61_ipad_away" in src, "s29pc の夜の 1 段に入っている（止められる）")
    failed += say("s61away" in inspect.getsource(s58sound), "GET /media-marks の答えに足している")
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_spans, check_marks, check_wiring):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001 — 1 つが落ちても、ほかは確かめる
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    return failed


if __name__ == "__main__":
    n = run_all()
    print("ぜんぶ OK" if not n else f"NG の数: {n}", flush=True)
    sys.exit(1 if n else 0)
