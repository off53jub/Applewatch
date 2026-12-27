"""2026-12-05（s59）: 自分で入れ替える仕組みの「夜の窓」と「起動の確かめ・自動の戻し」を確かめる（updater.py）。

    python pc/v59checks_updater.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の GitHub・本物の LifeLog PC・この PC の %LOCALAPPDATA%\\LifeLogPC には触れない（一時フォルダ・作り物のリリース・作り物の時計）。
時刻はすべて日本時間を決め打ちした epoch で渡すので、CI（UTC）でもこの PC でも同じ答えになる。
- 窓の読み方（"03:00-05:00"・日またぎ・false/"off"・形の違い）と、日本時間での窓の中か外か
- config.json の設定の読み方（既定 03:00-05:00・900 秒・3 日。形が違えば既定）
- 保留（hold-<番号>.txt）の番号は選ばない・もっと新しい番号は選ぶ・今の番号以下の保留は消す
- 結果（outcome-<番号>.txt）を log と品質の記録（update_ok・update_rollback…）に 1 つ書いて消す
- apply: 窓の外の自動は入れ替えない／窓の中は入れ替える／ボタン（manual）は窓の外でもすぐ／
  手が空かないうちに窓が過ぎたら次の夜／今の番号のまま 3 日待ったら窓の外でも／窓なしの設定／確かめなしの設定
- .cmd の中身: ラベルが重ならない・確かめの PowerShell の中身・戻す手順の順番（消すのは置けたあとだけ）
- Windows だけ: .cmd を本当に動かす。答える作り物（同じ番号）なら新しい版のまま・答えなければ前の版に戻して起動し直す
  （この PC で動いている LifeLogPC.exe には触れないよう、止める名前は作り物にし、--mcp を止める行も入れない）

2026-12-13（s76。docs/s76-swap-with-queue.md）: 待ちが残っていても入れ替えられるか（本物の jobqueue.JobQueue と作り物の係で）。
- 待ちが続いていても入れ替えに進む・今の区切りは終わってから止まる・列が残る・起動し直したあと interrupted が増えない
  （比べるために、区切りの途中で止めたときは interrupted が 1 増えることも見る）
- 上限（update_drain_seconds）までに終わらなければ、resume して入れ替えない（途中で切らない）・ボタンのときの文
- 待つあいだに夜の窓が過ぎたら、resume して次の夜
- 学び直し（long_busy）のあいだは pause しない・途中で始まったら resume して待つ
- pause のあいだ: 待ち合わせ（wait=1）は closing（＝pending を返す）・新しく預かった区切りは待ちのまま・resume で続き
- 遅れている時の形（update_backlog_jobs・update_backlog_hours）: 既定はオフ・数と時間の両方がそろったときだけ窓の外でも

2026-12-25: 止まったままの 1 つがフォルダをつかんで入れ替えられなかった夜のこと（作り物の exe・一時フォルダで）。
- 番号が使われていて始められなかった LifeLog PC は、窓が見えなくても自分で終わる（前は Enter をいつまでも待った）
- 番号を持たず止まったままの exe は、入れ替えの前に片づける。番号を持っているもの・新しいもの・道具（--mcp）は止めない
- 入れ替えられなかったとき、もう動いているものがあれば 2 つ目を起動しない。結果に kept を残す
"""

from __future__ import annotations

import base64
import datetime
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jobqueue  # noqa: E402
import updater  # noqa: E402
from v6checks import say  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="v59u-"))
JST = datetime.timezone(datetime.timedelta(hours=9))
FAKE_IMAGE = "LifeLogPC-v59check-none.exe"   # 本物の LifeLogPC.exe を止めないための作り物の名前


def jst(y: int, mo: int, d: int, h: int, mi: int = 0) -> float:
    return datetime.datetime(y, mo, d, h, mi, tzinfo=JST).timestamp()


def release(build: int, base: str = "http://x") -> dict:
    return {"tag_name": f"pc-v10-{build}", "assets": [
        {"name": "LifeLogPC.zip", "browser_download_url": f"{base}/z{build}", "size": 10},
        {"name": "LifeLogPC.zip.sha256", "browser_download_url": f"{base}/s{build}"}]}


class Clock:
    def __init__(self, at: float) -> None:
        self.at = at

    def now(self) -> float:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.at += seconds


# MARK: - 窓・設定


def check_window() -> int:
    failed = 0
    pw = updater.parse_window
    bad = []
    for value in ("3-5", "03:00", "25:00-05:00", "03:60-05:00", 3, ["03:00", "05:00"]):
        try:
            pw(value)
            bad.append(value)
        except ValueError:
            pass
    ok = pw("03:00-05:00") == (180, 300) and pw(" 3:00 - 5:30 ") == (180, 330) and pw("23:00-02:00") == (1380, 120) \
        and pw(False) is None and pw(None) is None and pw("off") is None and pw("") is None and pw("04:00-04:00") is None \
        and pw("00:00-24:00") is None and not bad
    failed += say(ok, f"窓の読み方（\"03:00-05:00\"・日またぎ・false/\"off\" は窓なし・形の違いは断る {bad or 'なし'}）")
    win = updater.parse_window(updater.WINDOW)
    cases = [(jst(2026, 12, 5, 2, 59), False), (jst(2026, 12, 5, 3, 0), True), (jst(2026, 12, 5, 4, 59), True),
             (jst(2026, 12, 5, 5, 0), False), (jst(2026, 12, 5, 12, 0), False), (jst(2026, 12, 6, 3, 30), True)]
    got = [updater.in_window(t, win) == want for t, want in cases]
    # 同じ時刻を UTC で書いても同じ（03:30 JST = 前の日の 18:30 UTC）。この PC・CI の時計の地域は見ない
    utc = datetime.datetime(2026, 12, 4, 18, 30, tzinfo=datetime.timezone.utc).timestamp()
    wrap = updater.parse_window("23:00-02:00")
    ok = all(got) and updater.in_window(utc, win) \
        and not updater.in_window(datetime.datetime(2026, 12, 5, 3, 30, tzinfo=datetime.timezone.utc).timestamp(), win) \
        and updater.in_window(jst(2026, 12, 5, 23, 30), wrap) and updater.in_window(jst(2026, 12, 5, 1, 0), wrap) \
        and not updater.in_window(jst(2026, 12, 5, 2, 0), wrap) and updater.in_window(jst(2026, 12, 5, 12, 0), None) \
        and updater.window_text(win) == "03:00〜05:00" and updater.window_text(None) == "いつでも"
    failed += say(ok, f"日本時間で窓の中か（02:59 外・03:00 中・04:59 中・05:00 外・UTC 18:30＝JST 03:30 は中）: {got}")
    rs = updater.read_settings
    default = rs({})
    ok = default == {"window": (180, 300), "health": True, "health_seconds": 900, "max_days": 3.0,
                     "drain_seconds": 900, "backlog_jobs": 0, "backlog_hours": 6.0, "bad": []} \
        and rs({"update_drain_seconds": 300})["drain_seconds"] == 300 and rs({"update_drain_seconds": 5})["drain_seconds"] == 900 \
        and rs({"update_drain_seconds": 5})["bad"] == ["update_drain_seconds"] and rs({"update_drain_seconds": True})["drain_seconds"] == 900 \
        and rs({"update_backlog_jobs": 300})["backlog_jobs"] == 300 and rs({"update_backlog_jobs": False})["backlog_jobs"] == 0 \
        and rs({"update_backlog_jobs": "many"})["backlog_jobs"] == 0 and rs({"update_backlog_jobs": 0})["backlog_jobs"] == 0 and rs({"update_backlog_jobs": -1})["bad"] == ["update_backlog_jobs"] \
        and rs({"update_backlog_hours": 2})["backlog_hours"] == 2.0 and rs({"update_backlog_hours": "x"})["backlog_hours"] == 6.0 \
        and rs({"update_window": False})["window"] is None and rs({"update_window": "off"})["window"] is None \
        and rs({"update_window": "1:00-2:00"})["window"] == (60, 120) \
        and rs({"update_window": "nope"})["window"] == (180, 300) and rs({"update_window": "nope"})["bad"] == ["update_window"] \
        and rs({"update_health": False})["health"] is False and rs({"update_health_seconds": 300})["health_seconds"] == 300 \
        and rs({"update_health_seconds": 5})["health_seconds"] == 900 and rs({"update_health_seconds": True})["health_seconds"] == 900 \
        and rs({"update_window_max_days": 0})["max_days"] == 0 and rs({"update_window_max_days": False})["max_days"] == 0 \
        and rs({"update_window_max_days": -1})["max_days"] == 3.0 and rs(None) == default and rs([1]) == default
    failed += say(ok, f"config.json の読み方（既定 {default}・形が違えば既定・窓なし・確かめなし・待つ日数 0）")
    return failed


# MARK: - 保留・結果


def check_hold_and_outcomes() -> int:
    failed = 0
    releases = [release(31), release(32), release(33)]
    ok = updater.pick_release(releases, 30)["build"] == 33 and updater.pick_release(releases, 30, skip={33})["build"] == 32 \
        and updater.pick_release(releases, 30, skip={31, 32, 33}) is None \
        and updater.pick_release(releases, 31, skip=[33])["build"] == 32
    failed += say(ok, "保留の番号は選ばない・もっと新しい番号は選ぶ")
    home = TMP / "outcomes"
    folder = home / "update"
    folder.mkdir(parents=True)
    (folder / "outcome-31.txt").write_text("rolledback\r\n", encoding="utf-8")
    (folder / "outcome-29.txt").write_text("ok\r\n", encoding="utf-8")
    (folder / "outcome-28.txt").write_text("", encoding="utf-8")
    for build in (25, 30, 31, 40):
        (folder / f"hold-{build}.txt").write_text("x", encoding="utf-8")
    (folder / "hold-x.txt").write_text("x", encoding="utf-8")
    logs: list[str] = []
    records: list[dict] = []
    up = updater.Updater(home, 30, False, TMP / "outcomes-install", True, lambda: False, lambda: None, lambda: None,
                         logs.append, task=None, api="http://127.0.0.1:9/none", exit=lambda: None, record=records.append)
    done = up.report_outcomes()
    left = sorted(p.name for p in folder.iterdir())
    ok = sorted(done) == [(28, "unknown"), (29, "ok"), (31, "rolledback")] \
        and sorted(json.dumps(r) for r in records) == sorted(json.dumps(r) for r in (
            {"update_unchecked": 1}, {"update_ok": 1}, {"update_rollback": 1})) \
        and left == ["hold-31.txt", "hold-40.txt", "hold-x.txt"] \
        and any("31 の入れ替えの結果: 新しい版が答えなかったので、前の版に戻しました" in line for line in logs) \
        and updater.held_builds(folder) == {31, 40} and up.status()["held"] == [31, 40] and up.status()["window"] == "03:00〜05:00"
    failed += say(ok, f"結果を記録に書いて消す・今の番号（30）以下の保留は消す: 残り {left}・品質の記録 {records}")
    # 品質の記録に書けなくても止まらない
    (folder / "outcome-33.txt").write_text("ok", encoding="utf-8")
    up.record = lambda values: (_ for _ in ()).throw(OSError("disk"))
    done = up.report_outcomes()
    ok = done == [(33, "ok")] and not (folder / "outcome-33.txt").exists() and any("書けませんでした" in x for x in logs)
    failed += say(ok, "品質の記録に書けなくても、結果は読んで消す")
    # check_and_apply: 保留の番号を飛ばす（Python のままなので入れ替えはしない）
    up.fetch_releases = lambda: [release(31), release(40)]
    up.check_and_apply()
    ok = up.latest is None and "40" in up.state and "飛ばしています" in up.state
    up.fetch_releases = lambda: [release(31), release(40), release(41)]
    up.check_and_apply()
    ok = ok and (up.latest or {}).get("build") == 41 and "入れ替えません" in up.state
    failed += say(ok, f"確かめるとき保留（31・40）を飛ばし、もっと新しい 41 は選ぶ: {up.state}")
    return failed


# MARK: - apply（夜の窓）


def make_updater(name: str, clock: Clock, config: dict, busy=lambda: False) -> tuple[updater.Updater, Path, list]:
    root = TMP / name
    install = root / "LifeLogPC"
    install.mkdir(parents=True)
    (install / "LifeLogPC.exe").write_bytes(b"old")
    staging = updater.staging_dir(install)
    staging.mkdir()
    (staging / "LifeLogPC.exe").write_bytes(b"new")
    logs: list[str] = []
    up = updater.Updater(root / "home", 30, True, install, True, busy, lambda: None, lambda: None, logs.append,
                         task=None, api="http://127.0.0.1:9/none", exit=lambda: None, config=lambda: config,
                         port=47999, now=clock.now, sleep=clock.sleep)
    return up, staging, logs


def check_apply_window() -> int:
    failed = 0
    launched: list[Path] = []
    saved = updater.launch
    updater.launch = lambda script, cwd: launched.append(Path(script))
    rel = {"tag": "pc-v10-31", "build": 31}
    try:
        # 1. 昼の自動: 入れ替えない（展開したまま待つ）
        clock = Clock(jst(2026, 12, 5, 12, 0))
        up, staging, logs = make_updater("noon", clock, {})
        result = up.apply(staging, rel)
        script = up.install.parent / "LifeLogPC-update.cmd"
        ok = result is False and not launched and not script.exists() and "03:00〜05:00" in up.state and staging.exists()
        failed += say(ok, f"昼（12:00）の自動の確かめでは入れ替えない: {up.state}")
        # 2. 夜の窓の中: 入れ替える（確かめと戻しの手順つき）
        clock.at = jst(2026, 12, 6, 3, 30)
        result = up.apply(staging, rel)
        text = script.read_text(encoding="utf-8") if script.exists() else ""
        ok = result is True and launched == [script] and ":unhealthy" in text and "hold-31.txt" in text \
            and str(up.folder) in text and "動かなかった版" in text and any("夜の窓" in line for line in logs)
        failed += say(ok, "夜（03:30）の自動では入れ替える（.cmd に起動の確かめと戻しが入る）")
        # 3. ボタン: 昼でもすぐ
        launched.clear()
        clock2 = Clock(jst(2026, 12, 5, 13, 0))
        up2, staging2, _ = make_updater("manual", clock2, {})
        ok = up2.apply(staging2, rel, manual=True) is True and len(launched) == 1
        failed += say(ok, "見守りの画面のボタン（manual）は、昼でもすぐ入れ替える")
        # 4. 手が空かないうちに 05:00 を過ぎたら次の夜
        launched.clear()
        clock3 = Clock(jst(2026, 12, 6, 4, 50))
        up3, staging3, logs3 = make_updater("busy", clock3, {}, busy=lambda: True)
        result = up3.apply(staging3, rel)
        ok = result is False and not launched and clock3.at >= jst(2026, 12, 6, 5, 0) \
            and clock3.at < jst(2026, 12, 6, 5, 1) and any("次の夜" in line for line in logs3)
        failed += say(ok, "窓の中でも手が空かないまま 05:00 を過ぎたら、入れ替えずに次の夜にする")
        # 5. 今の番号のまま 3 日待ったら、窓の外でも手が空いたときに
        launched.clear()
        clock4 = Clock(jst(2026, 12, 5, 12, 0))
        up4, staging4, logs4 = make_updater("maxdays", clock4, {})
        first = up4.apply(staging4, rel)
        clock4.at = jst(2026, 12, 7, 12, 0)
        second = up4.apply(staging4, rel)
        clock4.at = jst(2026, 12, 8, 12, 1)
        third = up4.apply(staging4, rel)
        waiting = json.loads((up4.folder / "waiting.json").read_text(encoding="utf-8"))
        ok = first is False and second is False and third is True and len(launched) == 1 \
            and waiting == {"build": 30, "since": jst(2026, 12, 5, 12, 0)} and any("3 日待っても" in x for x in logs4)
        # 入れ替わって今の番号が変われば数え直す
        up4.build = 31
        ok = ok and up4.waited_days() == 0.0
        failed += say(ok, "今の番号のまま 3 日待ったら、窓の外でも入れ替える（2 日では入れ替えない・番号が変われば数え直す）")
        # 6. 窓なし・確かめなしの設定
        launched.clear()
        clock5 = Clock(jst(2026, 12, 5, 15, 0))
        up5, staging5, _ = make_updater("nowindow", clock5, {"update_window": False, "update_health": False})
        result = up5.apply(staging5, rel)
        text = (up5.install.parent / "LifeLogPC-update.cmd").read_text(encoding="utf-8")
        ok = result is True and len(launched) == 1 and ":unhealthy" not in text and "hold-" not in text \
            and up5.status()["window"] == "いつでも"
        failed += say(ok, "\"update_window\": false なら昼でも入れ替える・\"update_health\": false なら確かめない（前と同じ）")
        # 7. 秒の設定が .cmd に入る
        launched.clear()
        clock6 = Clock(jst(2026, 12, 6, 3, 0))
        up6, staging6, _ = make_updater("seconds", clock6, {"update_health_seconds": 300})
        up6.apply(staging6, rel)
        text = (up6.install.parent / "LifeLogPC-update.cmd").read_text(encoding="utf-8")
        decoded = decode_health(text)
        ok = "AddSeconds(300)" in decoded and "127.0.0.1:47999/" in decoded and "-eq 31" in decoded
        failed += say(ok, "\"update_health_seconds\" と聞く番号・新しい番号が確かめの手順に入る")
    finally:
        updater.launch = saved
    return failed


# MARK: - .cmd の中身


def decode_health(text: str) -> str:
    for match in re.finditer(r"-EncodedCommand (\S+)", text):
        decoded = base64.b64decode(match.group(1)).decode("utf-16-le")
        if "Invoke-RestMethod" in decoded:
            return decoded
    return ""


def labels(text: str) -> list[str]:
    return [line[1:].strip() for line in text.split("\r\n") if line.startswith(":")]


def check_script_text() -> int:
    failed = 0
    install = Path(r"C:\x\LifeLogPC (1)")
    health = {"port": 47615, "build": 310, "seconds": 900, "state": Path(r"C:\h\update"),
              "failed": updater.failed_dir(install), "image": "LifeLogPC.exe"}
    for task in ("Lifelog-HomePC-Autostart", None):
        text = updater.update_script(1234, install, updater.staging_dir(install), updater.backup_dir(install), task,
                                     [r"C:\x\LifeLogPC (1)\LifeLogPC.exe", "--port", "47615"], install,
                                     Path(r"C:\log.txt"), health=health)
        lines = text.split("\r\n")
        names = labels(text)
        lower = [n.lower() for n in names]
        overlap = [(a, b) for a in lower for b in lower if a != b and b.startswith(a)]
        jumps = set(re.findall(r"goto (\w+)", text)) - {"eof"}
        decoded = decode_health(text)
        # 確かめ → 保留を置く → 新しい版をよける → 前の版をもとの名前に → 起動し直す → 消す、の順に並んでいるか
        order, pos = [], 0
        for step in ("goto healthok", ":unhealthy", "hold-310.txt",
                     'move "C:\\x\\LifeLogPC (1)" "C:\\x\\LifeLogPC (1) 動かなかった版"',
                     'move "C:\\x\\LifeLogPC (1) 前の版" "C:\\x\\LifeLogPC (1)"', ":relaunch", ":finish"):
            pos = text.find(step, pos)
            order.append(pos)
            if pos < 0:
                break
        ok = lines[0] == "@echo off" and lines[1] == "chcp 65001 >nul" and 'del "%~f0"' in lines[-2] \
            and len(names) == len(set(lower)) and not overlap and jumps <= set(lower) \
            and "$end=(Get-Date).AddSeconds(900)" in decoded and "$max=(Get-Date).AddSeconds(2700)" in decoded \
            and "-LocalPort 47615 -State Listen" in decoded and "'http://127.0.0.1:47615/'" in decoded and "$j.app -eq 'LifeLogPC'" in decoded \
            and "[int]$j.build -eq 310" in decoded and decoded.endswith(f"exit {updater.HEALTH_FAIL}") \
            and 'if "%hc%"=="7" goto unhealthy' in text and 'if "%hc%"=="0" goto healthok' in text \
            and order == sorted(order) and -1 not in order \
            and 'if exist "C:\\x\\LifeLogPC (1)" if exist "C:\\x\\LifeLogPC (1) 動かなかった版" rmdir' in text \
            and 'taskkill /IM "LifeLogPC.exe" /F' in text and text.count("-EncodedCommand") == 5 \
            and 0 < text.find("outcome-310.txt\" echo kept") < text.find(":relaunch") < text.find(":startagain") < text.find(":finish")
        failed += say(ok, f".cmd の中身（タスク {task or 'なし'}）: ラベル {len(names)} 個が重ならない {not overlap}・"
                          f"飛び先がある {jumps <= set(lower)}・確かめ→戻すの順 {order == sorted(order)}")
    plain = updater.update_script(1, install, updater.staging_dir(install), updater.backup_dir(install), None, ["a"],
                                  install, Path(r"C:\l.txt"))
    quiet = updater.update_script(1, install, updater.staging_dir(install), updater.backup_dir(install), None, ["a"],
                                  install, Path(r"C:\l.txt"), health={**health, "stop_mcp": False}, stop_mcp=False)
    ok = ":unhealthy" not in plain and plain.count(":swapped") == 1 and "-EncodedCommand" in plain \
        and quiet.count("-EncodedCommand") == 3 and "--mcp" not in quiet
    failed += say(ok, "確かめなしの .cmd は前と同じ形・確かめ用（stop_mcp=False）は --mcp を止める行を入れない")
    return failed


# MARK: - Windows だけ: .cmd を本当に動かす


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakePC(BaseHTTPRequestHandler):
    build = 31

    def log_message(self, format: str, *args) -> None:
        pass

    def do_GET(self) -> None:
        # 本物と同じ形（dashboard.send_json: 日本語のまま・charset=utf-8）
        body = json.dumps({"app": "LifeLogPC", "version": 10, "build": self.build, "model": "見本のモデル"},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:  # 聞いた側が待ちきれずに切った（読み込みが長い試し）
            pass


def run_script(name: str, port: int, seconds: int, left_after: int | None = None) -> dict:
    """left_after を渡すと、入っているフォルダの中の exe（ping の写しに LifeLogPC.exe の名前を付けたもの）を 1 つ動かしたまま試す"""
    root = TMP.resolve() / name
    root.mkdir(parents=True)
    install = root / "LifeLogPC (1)"
    staging = updater.staging_dir(install)
    backup = updater.backup_dir(install)
    for folder, mark in ((install, "今の版"), (staging, "新しい版"), (backup, "古い前の版")):
        folder.mkdir()
        (folder / "版.txt").write_text(mark, encoding="utf-8")
    state = root / "home" / "update"
    state.mkdir(parents=True)
    starter = root / "起動.cmd"
    starter.write_text('@echo off\r\nchcp 65001 >nul\r\n>> "%~dp0started.txt" echo %CD%\r\nexit\r\n', encoding="utf-8")
    log = root / "log.txt"
    left = None
    if left_after is not None:
        exe = install / updater.EXE_NAME
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", exe)
        left = subprocess.Popen([str(exe), "-n", "600", "127.0.0.1"], cwd=install, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        time.sleep(1.5)
    waiter = subprocess.Popen(["ping", "-n", "2", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    script = root / "LifeLogPC-update.cmd"
    health = {"port": port, "build": 31, "seconds": seconds, "state": state, "failed": updater.failed_dir(install),
              "image": FAKE_IMAGE, "stop_mcp": False}
    if left_after is not None:
        health["left_after"] = left_after
    script.write_text(updater.update_script(waiter.pid, install, staging, backup, None, [str(starter)], install, log,
                                            health=health, stop_mcp=False), encoding="utf-8")
    started = time.time()
    updater.launch(script, root)
    while time.time() - started < seconds + 150 and script.exists():
        time.sleep(0.5)
    time.sleep(1.0)
    left_alive = left is not None and left.poll() is None
    if left_alive:
        left.kill()
        left.wait()
    read = (lambda p: p.read_text(encoding="utf-8", errors="replace").strip() if p.exists() else None)
    return {"seconds": time.time() - started, "finished": not script.exists(), "install": read(install / "版.txt"),
            "backup": read(backup / "版.txt"), "staging": staging.exists(), "failed": updater.failed_dir(install).exists(),
            "outcome": read(state / "outcome-31.txt"), "hold": (state / "hold-31.txt").exists(),
            "started": len((read(root / "started.txt") or "").splitlines()), "log": read(log) or "", "home": root / "home",
            "left": left_alive}


def check_real_script() -> int:
    failed = 0
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), FakePC)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        got = run_script("healthy", port, 60)
    finally:
        server.shutdown()
        server.server_close()
    ok = got["finished"] and got["install"] == "新しい版" and got["backup"] == "今の版" and not got["staging"] \
        and not got["failed"] and got["outcome"] == "ok" and not got["hold"] and got["started"] == 1 \
        and "答えました" in got["log"]
    failed += say(ok, f"本当に動かす（答える作り物）: {got['seconds']:.1f} 秒・入っている版 {got['install']}・"
                      f"前の版 {got['backup']}・結果 {got['outcome']}・保留 {got['hold']}・起動 {got['started']} 回")
    # 答えない（番号に誰もいない）→ 前の版に戻して起動し直す
    got = run_script("unhealthy", free_port(), 8)
    ok = got["finished"] and got["install"] == "今の版" and got["backup"] is None and not got["failed"] \
        and not got["staging"] and got["outcome"] == "rolledback" and got["hold"] and got["started"] == 2 \
        and "前の版に戻しました" in got["log"]
    failed += say(ok, f"本当に動かす（答えない）: {got['seconds']:.1f} 秒・入っている版 {got['install']}・"
                      f"動かなかった版が残っていない {not got['failed']}・結果 {got['outcome']}・保留 {got['hold']}・"
                      f"起動 {got['started']} 回")
    # 戻した版の Updater は、結果を記録に書き、31 を飛ばす
    records: list[dict] = []
    up = updater.Updater(got["home"], 30, False, TMP / "x", True, lambda: False, lambda: None, lambda: None,
                         lambda line: None, task=None, api="http://127.0.0.1:9/none", exit=lambda: None,
                         record=records.append)
    up.fetch_releases = lambda: [release(31)]
    up.check_and_apply()
    ok = records == [{"update_rollback": 1}] and up.latest is None and "飛ばしています" in up.state
    failed += say(ok, f"戻したあと: 品質の記録 {records}・31 は取らない（{up.state}）")
    # 古い版が答えている（番号が違う）ときも「答えなかった」に入る
    server = ThreadingHTTPServer(("127.0.0.1", free_port()), type("OldPC", (FakePC,), {"build": 30}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        got = run_script("oldbuild", server.server_address[1], 8)
    finally:
        server.shutdown()
        server.server_close()
    ok = got["install"] == "今の版" and got["outcome"] == "rolledback"
    failed += say(ok, f"本当に動かす（前の番号が答える）: 新しい番号でなければ戻す（結果 {got['outcome']}・{got['seconds']:.1f} 秒）")
    # 受け口を開いたまま読み込んでいる（決めた秒を過ぎてから答える）→ 待って、新しい版のまま
    server = ThreadingHTTPServer(("127.0.0.1", free_port()), FakePC)
    began = threading.Event()

    def late() -> None:
        time.sleep(17)
        began.set()
        server.serve_forever()

    threading.Thread(target=late, daemon=True).start()
    try:
        got = run_script("slowload", server.server_address[1], 8)
        began.wait(30)  # 答え始める前に shutdown しない
        time.sleep(0.5)
    finally:
        server.shutdown()
        server.server_close()
    ok = got["install"] == "新しい版" and got["outcome"] == "ok" and not got["hold"] and got["started"] == 1
    failed += say(ok, f"本当に動かす（読み込みが長い）: 受け口が開いていれば待つ（結果 {got['outcome']}・{got['seconds']:.1f} 秒）")
    # 受け口を開いたまま、いつまでも答えない → 上限で戻す
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        s.listen(5)
        got = run_script("stuckload", s.getsockname()[1], 8)
    ok = got["install"] == "今の版" and got["outcome"] == "rolledback" and got["hold"]
    failed += say(ok, f"本当に動かす（読み込みが終わらない）: 上限で前の版に戻す（結果 {got['outcome']}・{got['seconds']:.1f} 秒）")
    ok = [updater.health_limit(n) for n in (30, 900, 2000, 3600)] == [90, 2700, 3600, 3600]
    failed += say(ok, "待つ長さの上限: 3 倍まで・1 時間は超えない")
    return failed


# MARK: - 2026-12-25 止まったままの 1 つがフォルダをつかんでいるとき


def decode_all(text: str) -> list[str]:
    return [base64.b64decode(m).decode("utf-16-le") for m in re.findall(r"-EncodedCommand (\S+)", text)]


def check_left_text() -> int:
    install = Path(r"C:\x\it's (1)")
    text = updater.left_script(install, 47615)
    ok = "$_.ExecutablePath -eq 'C:\\x\\it''s (1)\\LifeLogPC.exe'" in text and "-notmatch '--(mcp|test|download)'" in text \
        and "-LocalPort 47615 -State Listen" in text and "$own -notcontains $_.ProcessId" in text \
        and f"AddSeconds(-{updater.LEFT_AFTER})" in text
    failed = say(ok, "止まったままのものを片づける文: このフォルダの exe だけ・道具と試しは除く・番号を持つものと新しいものは除く")
    health = {"port": 47615, "build": 310, "seconds": 900, "state": Path(r"C:\h"), "failed": Path(r"C:\f")}
    script = updater.update_script(1, install, Path(r"C:\s"), Path(r"C:\b"), None, ["a"], install, Path(r"C:\l.txt"),
                                   health=health)
    plain = updater.update_script(1, install, Path(r"C:\s"), Path(r"C:\b"), None, ["a"], install, Path(r"C:\l.txt"))
    decoded = decode_all(script)
    ok = text in decoded and any("TcpClient" in d and "'127.0.0.1',47615" in d for d in decoded) \
        and text not in decode_all(plain) and max(map(len, script.split("\r\n"))) < 8000
    failed += say(ok, "手順の中に、片づける行と、もう動いているかを見る行が入る（1 行の長さは cmd の上限より短い）")
    return failed


def check_real_left() -> int:
    """本当に動かす: 止まったままの exe があるとき"""
    got = run_script("left-stopped", free_port(), 8, left_after=0)
    # 答える相手がいないので最後は前の版に戻るが、見たいのは「入れ替えられた」こと（止まったままの exe が片づいた）
    ok = got["finished"] and not got["left"] and "更新の手順: 入れ替えました" in got["log"] and got["outcome"] == "rolledback"
    failed = say(ok, f"本当に動かす（止まったままの exe がある）: 片づけて入れ替えに進む（残っている {got['left']}・結果 {got['outcome']}）")
    # 片づけてよいものではない（起動したばかり）とき: 入れ替えられない。もう動いているものがあるので 2 つ目は起動しない
    server = ThreadingHTTPServer(("127.0.0.1", free_port()), type("OldPC", (FakePC,), {"build": 30}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        got = run_script("left-new", server.server_address[1], 8, left_after=100000)
    finally:
        server.shutdown()
        server.server_close()
    ok = got["finished"] and got["left"] and got["install"] == "今の版" and got["staging"] and got["outcome"] == "kept" \
        and got["started"] == 0 and "もう動いているので" in got["log"]
    failed += say(ok, f"本当に動かす（新しい exe がある）: 止めない {got['left']}・今の版のまま {got['install']}・"
                      f"2 つ目を起動しない（起動 {got['started']} 回）・結果 {got['outcome']}")
    records: list[dict] = []
    up = updater.Updater(got["home"], 30, False, TMP / "x", True, lambda: False, lambda: None, lambda: None,
                         lambda line: None, task=None, api="http://127.0.0.1:9/none", exit=lambda: None,
                         record=records.append)
    done = up.report_outcomes()
    failed += say(records == [{"update_kept": 1}] and done == [(31, "kept")], f"入れ替えられなかったことが品質の記録に残る {records}")
    return failed


def check_port_taken() -> int:
    """番号が使われているとき、窓を見せずに起動した LifeLog PC（exe の形・作り物のモデル）が自分で終わるか"""
    home = TMP / "port-taken"
    home.mkdir(parents=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("0.0.0.0", 0))
        s.listen(5)
        code = (f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parent)!r}); import lifelog_pc; "
                "lifelog_pc.HOLD_SECONDS = 1.0; sys.frozen = True; "
                f"sys.argv = ['LifeLogPC.exe', '--fake-models', '--port', '{s.getsockname()[1]}']; lifelog_pc.main()")
        info = subprocess.STARTUPINFO()
        info.dwFlags = subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        started = time.time()
        process = subprocess.Popen([sys.executable, "-B", "-c", code], startupinfo=info,
                                   creationflags=subprocess.CREATE_NEW_CONSOLE,
                                   env={**os.environ, "LOCALAPPDATA": str(home), "PYTHONIOENCODING": "utf-8"})
        try:
            code_ = process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            code_ = None
            process.kill()
    log = home / "LifeLogPC" / "log.txt"
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    ok = code_ not in (None, 0) and "はほかのソフトが使っています" in text
    return say(ok, f"番号が使われている: 窓が見えなくても自分で終わる（{time.time() - started:.1f} 秒・終わりの番号 {code_}）")


# MARK: - s76 待ちが残っていても入れ替える（本物の JobQueue・作り物の係。モデルは読み込まない）


def wait_until(test, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if test():
            return True
        time.sleep(0.01)
    return bool(test())


class Worker:
    """作り物の係。hold を立てると、次に始めた区切りの途中で go を待つ（＝文字にしている最中のまま止まっている）。
    hold_at を渡すと、その番目に始めた区切りの途中でも go を待つ（何個目で止まるかを決めておく）"""

    def __init__(self, seconds: float = 0.03, hold_at: int = 0) -> None:
        self.seconds = seconds
        self.hold_at = hold_at
        self.hold = threading.Event()
        self.inside = threading.Event()
        self.go = threading.Event()
        self.started: list[str] = []

    def __call__(self, audio, params, name):
        self.started.append(name)
        if self.hold.is_set() or len(self.started) == self.hold_at:
            self.inside.set()
            self.go.wait(30)
        else:
            time.sleep(self.seconds)
        return {"lines": [{"start": 0.0, "end": 1.0, "text": name}]}, {"audio_seconds": 1.0}


def fill(queue: jobqueue.JobQueue, count: int, prefix: str = "20261213-03") -> list[str]:
    """列に count 個の区切りを預ける（POST /jobs と同じ begin → 音声を書く → commit）"""
    names = []
    for index in range(count):
        name = f"{prefix}{index:02d}00-s76.m4a"
        state, _ = queue.begin(name)
        assert state == "ok", state
        queue.part_path(name).write_bytes(b"audio")
        queue.commit(name, {}, 5)
        names.append(name)
    return names


def disk_metas(folder: Path) -> dict[str, dict]:
    """jobs/ に残っている状態（起動し直したときに読まれるもの）"""
    out: dict[str, dict] = {}
    for path in Path(folder).glob("*.json"):
        meta = json.loads(path.read_text(encoding="utf-8"))
        out[meta["id"]] = meta
    return out


def interrupted(metas: dict[str, dict]) -> list[str]:
    return sorted(name for name, meta in metas.items() if meta.get("interrupted"))


def check_swap_with_queue() -> int:
    failed = 0
    launched: list[Path] = []
    saved = (updater.launch, updater.DRAIN_POLL)
    updater.launch = lambda script, cwd: launched.append(Path(script))
    updater.DRAIN_POLL = 0.02
    rel = {"tag": "pc-v10-31", "build": 31}
    worker = Worker(hold_at=4)   # 3 個を文字にし終え、4 個目の途中で止まる（後ろに 36 個が待っている）
    queue = jobqueue.JobQueue(TMP / "swapq" / "jobs", worker, lambda line: None)
    try:
        fill(queue, 40)
        base, t0 = jst(2026, 12, 13, 3, 24), time.time()
        up, staging, logs = make_updater("swapq-up", Clock(base), {})
        events: list[str] = []
        snap: dict = {}
        up.busy = queue.busy
        up.pause = lambda: (queue.pause(), events.append("pause"))
        up.resume = lambda: (queue.resume(), events.append("resume"))
        up.now = lambda: base + (time.time() - t0)   # 夜の窓の中（03:24〜）。本物の時計と同じ速さで進む
        up.sleep = time.sleep
        up.backlog = lambda: queue.counts()["queued"]
        up.exit = lambda: snap.update(working=queue.working, paused=queue.paused, counts=queue.counts(),
                                      disk=disk_metas(queue.folder), launched=len(launched))
        queue.start()
        # 係が 4 個目の途中で止まるのを待つ（＝入れ替えの時に、文字にしている最中の区切りがあり、後ろに待ちが並んでいる）
        inside = worker.inside.wait(10)
        moving = queue.counts()["done"] == 3
        current = queue.working
        box: dict = {}
        thread = threading.Thread(target=lambda: box.update(result=up.apply(staging, rel)), daemon=True)
        thread.start()
        paused = wait_until(lambda: queue.paused)
        time.sleep(0.3)
        waiting = queue.counts()["queued"]
        # 今の区切りが終わるまでは、入れ替えに進まない（.cmd を動かさない・終わらない）
        held = thread.is_alive() and not launched and not snap and current is not None and queue.working == current
        failed += say(moving and inside and paused and held and waiting == 36,
                      f"待ちが {waiting} 個残っていても pause する。今の区切りが終わるまでは入れ替えない"
                      f"（係が動いていた {moving}・途中の区切りあり {inside}・pause {paused}・待っている {held}）")
        worker.go.set()
        thread.join(10)
        script = up.install.parent / "LifeLogPC-update.cmd"
        text = script.read_text(encoding="utf-8") if script.exists() else ""
        disk = snap.get("disk") or {}
        ok = box.get("result") is True and launched == [script] and snap.get("working") is None \
            and snap.get("paused") is True and events == ["pause"] \
            and any("今の仕事が終わったら" in line for line in logs)
        failed += say(ok, f"今の区切りが終わったら、待ちが残ったまま入れ替えに進む（resume しない・{events}）")
        counts = snap.get("counts") or {}
        ok = counts.get("queued") == waiting and waiting > 0 and counts.get("working") == 0 \
            and (disk.get(current) or {}).get("status") == "done" \
            and not [n for n, m in disk.items() if m.get("status") == "working"] and not interrupted(disk)
        failed += say(ok, f"終わる時: 列に {counts.get('queued')} 個残っている・途中の区切りは無い・"
                          f"最後の区切りはでき上がっている（{counts}）")
        ok = ":unhealthy" in text and "hold-31.txt" in text and "動かなかった版" in text
        failed += say(ok, "入れ替えの .cmd には、今までどおり起動の確かめと巻き戻しが入っている")
        # 起動し直したつもりで、同じ jobs/ を読み込む: 途中で止まった区切りは無く、続きから全部文字にする
        worker.hold.clear()
        relogs: list[str] = []
        again = jobqueue.JobQueue(queue.folder, worker, relogs.append)
        clean = again.counts() == counts and not interrupted(disk_metas(again.folder)) \
            and not any("途中で止まっていた" in line for line in relogs)
        again.start()
        finished = wait_until(lambda: again.counts()["queued"] == 0 and again.working is None, 30)
        after = again.counts()
        ok = clean and finished and after["done"] == 40 and after["failed"] == 0 \
            and not interrupted(disk_metas(again.folder))
        failed += say(ok, f"起動し直したあと: interrupted が増えていない・続きから全部文字にする（{after}）")
        # 比べる: 区切りの途中で止められると（手で入れた時の taskkill）、起動し直したとき interrupted が 1 増える
        cutter = Worker()
        cutter.hold.set()
        cut = jobqueue.JobQueue(TMP / "cutq" / "jobs", cutter, lambda line: None)
        fill(cut, 3)
        cut.start()
        cutter.inside.wait(10)
        victim = cut.working
        copy = TMP / "cutq-copy" / "jobs"
        shutil.copytree(cut.folder, copy)
        cutter.go.set()
        reloaded = jobqueue.JobQueue(copy, cutter, relogs.append)
        ok = victim is not None and reloaded.jobs[victim].get("interrupted") == 1 \
            and reloaded.jobs[victim]["status"] == "queued" and interrupted(disk_metas(copy)) == [victim]
        failed += say(ok, "比べる: 区切りの途中で止めると interrupted が 1 増える（上の入れ替えでは増えていない）")
    finally:
        worker.hold.clear()
        worker.go.set()
        updater.launch, updater.DRAIN_POLL = saved
    return failed


def check_swap_limits() -> int:
    """終わらないとき（上限・夜の窓）は resume して入れ替えない。学び直しのあいだは pause しない。時計は作り物"""
    failed = 0
    launched: list[Path] = []
    saved = updater.launch
    updater.launch = lambda script, cwd: launched.append(Path(script))
    rel = {"tag": "pc-v10-31", "build": 31}
    worker = Worker()
    worker.hold.set()
    queue = jobqueue.JobQueue(TMP / "slowq" / "jobs", worker, lambda line: None)
    try:
        fill(queue, 5)
        queue.start()
        worker.inside.wait(10)
        current = queue.working   # この区切りは、go を立てるまで終わらない（長い区切りの作り物）

        def wire(name: str, at: float, config: dict):
            clock = Clock(at)
            up, staging, logs = make_updater(name, clock, config)
            events: list[str] = []
            up.busy = queue.busy
            up.pause = lambda: (queue.pause(), events.append("pause"))
            up.resume = lambda: (queue.resume(), events.append("resume"))
            up.backlog = lambda: queue.counts()["queued"]
            return up, staging, logs, events, clock

        def untouched() -> bool:  # 列は動かし直してあり、途中の区切りはそのまま続いている
            return queue.paused is False and queue.working == current and queue.jobs[current]["status"] == "working" \
                and queue.counts()["queued"] == 4

        # 1. 上限（既定 900 秒）までに今の区切りが終わらない
        start = jst(2026, 12, 13, 3, 24)
        up, staging, logs, events, clock = wire("slow", start, {})
        result = up.apply(staging, rel)
        took = clock.at - start
        ok = result is False and not launched and events == ["pause", "resume"] and 900 <= took < 905 and untouched() \
            and any("次の見回りでもう一度" in line and "途中では止めません" in line for line in logs) \
            and "次の見回りでもう一度" in up.state and not (up.install.parent / "LifeLogPC-update.cmd").exists()
        failed += say(ok, f"今の区切りが上限（900 秒）までに終わらなければ、resume して入れ替えない（{took:.0f} 秒・{events}）")
        # 2. ボタン（manual）・上限を 60 秒にした設定
        start = jst(2026, 12, 13, 13, 0)
        up, staging, logs, events, clock = wire("slow-manual", start, {"update_drain_seconds": 60})
        result = up.apply(staging, rel, manual=True)
        took = clock.at - start
        ok = result is False and not launched and events == ["pause", "resume"] and 60 <= took < 65 and untouched() \
            and "もう一度「更新を確かめる」" in up.state
        failed += say(ok, f"ボタンのときも上限（\"update_drain_seconds\": 60）で resume する（{took:.0f} 秒）: {up.state}")
        # 3. 待つあいだに夜の窓が過ぎる
        up, staging, logs, events, clock = wire("late", jst(2026, 12, 13, 4, 50), {})
        result = up.apply(staging, rel)
        ok = result is False and not launched and events == ["pause", "resume"] and untouched() \
            and jst(2026, 12, 13, 5, 0) <= clock.at < jst(2026, 12, 13, 5, 0) + 5 \
            and any("次の夜にします" in line for line in logs)
        failed += say(ok, "pause して待つあいだに 05:00 を過ぎたら、resume して次の夜にする")
        # どれも途中で切っていない: 区切りを終わらせると、5 個ともでき上がり、interrupted は無い
        worker.go.set()
        done = wait_until(lambda: queue.counts()["done"] == 5, 20)
        ok = done and not interrupted(disk_metas(queue.folder)) and worker.started.count(current) == 1
        failed += say(ok, f"入れ替えなかったあと、列は続きから全部文字にする（やり直しなし・{queue.counts()}）")
        # 4. 学び直し（pause では終わらない）のあいだは pause しない。終わってから pause して入れ替える
        start = jst(2026, 12, 13, 3, 24)
        clock = Clock(start)
        up, staging, logs = make_updater("train", clock, {})
        marks: list[tuple[str, float]] = []
        up.long_busy = lambda: clock.at < start + 90
        up.busy = lambda: up.long_busy()
        up.pause = lambda: marks.append(("pause", clock.at - start))
        up.resume = lambda: marks.append(("resume", clock.at - start))
        result = up.apply(staging, rel)
        ok = result is True and len(launched) == 1 and marks == [("pause", 90.0)]
        failed += say(ok, f"学び直しのあいだ（90 秒）は列を止めずに待ち、終わってから pause して入れ替える: {marks}")
        # 5. pause して待つあいだに学び直しが始まったら、resume して終わるのを待ち、もう一度 pause する
        launched.clear()
        clock = Clock(start)
        up, staging, logs = make_updater("train-mid", clock, {})
        marks = []
        up.long_busy = lambda: start + 10 <= clock.at < start + 70
        up.busy = lambda: clock.at < start + 20 or up.long_busy()
        up.pause = lambda: marks.append(("pause", clock.at - start))
        up.resume = lambda: marks.append(("resume", clock.at - start))
        result = up.apply(staging, rel)
        ok = result is True and len(launched) == 1 and marks == [("pause", 0.0), ("resume", 10.0), ("pause", 70.0)] \
            and any("学び直しが始まった" in line for line in logs)
        failed += say(ok, f"待つあいだに学び直しが始まったら resume して待つ: {marks}")
        # 6. 学び直しが夜の窓の終わりまで続いたら、一度も pause せずに次の夜にする
        launched.clear()
        clock = Clock(jst(2026, 12, 13, 4, 50))
        up, staging, logs = make_updater("train-late", clock, {})
        marks = []
        up.long_busy = lambda: True
        up.busy = lambda: True
        up.pause = lambda: marks.append(("pause", clock.at))
        up.resume = lambda: marks.append(("resume", clock.at))
        result = up.apply(staging, rel)
        ok = result is False and not launched and not marks and any("次の夜にします" in line for line in logs)
        failed += say(ok, "学び直しが 05:00 まで続いたら、列を一度も止めずに次の夜にする")
        # 7. 待つあいだに何かが落ちても、pause したままにしない
        clock = Clock(start)
        up, staging, logs = make_updater("boom", clock, {})
        marks = []
        up.busy = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
        up.pause = lambda: marks.append(("pause", 0.0))
        up.resume = lambda: marks.append(("resume", 0.0))
        try:
            up.apply(staging, rel)
            raised = False
        except RuntimeError:
            raised = True
        ok = raised and not launched and [m[0] for m in marks] == ["pause", "resume"]
        failed += say(ok, "待つあいだにつまずいても、resume してから知らせる（列を止めたままにしない）")
    finally:
        worker.go.set()
        updater.launch = saved
    return failed


def check_pause_for_clients() -> int:
    """pause のあいだ、iPhone にはどう見えるか（jobqueue の今の作りを確かめるだけ。s76 では変えていない）。
    /transcribe（直の頼み）を断る所は lifelog_pc.py にあるので、--check-v8（v8checks.check_wait）で確かめる。"""
    failed = 0
    worker = Worker()
    worker.hold.set()
    notified: list[str] = []
    queue = jobqueue.JobQueue(TMP / "clientq" / "jobs", worker, lambda line: None)
    queue.on_done = lambda name, meta: notified.append(name)
    try:
        names = fill(queue, 2)
        queue.start()
        worker.inside.wait(10)
        current = queue.working
        queue.enter_wait(current)                      # iPhone が POST /jobs?wait=1 で、でき上がりを待っている
        before = queue.wait_change(current, 0.05)
        queue.pause()
        asked = time.time()
        state = queue.wait_change(current, 5.0)        # "closing" なら、待ち合わせの口は pending を書いて閉じる
        quick = time.time() - asked
        queue.leave_wait(current, False)
        late = fill(queue, 1, prefix="20261213-04")[0]  # pause のあいだに新しく預かった区切り
        queue.enter_wait(late)
        state_late = queue.wait_change(late, 5.0)
        queue.leave_wait(late, False)
        worker.go.set()
        idle = queue.wait_idle(10.0)                   # 今の区切りの終わりを待つ
        wait_until(lambda: notified == [current], 5)
        time.sleep(0.2)                                # 預かっただけの区切りが、このあいだに始まらないこと
        counts = queue.counts()
        ok = before == "waiting" and state == "closing" and quick < 1.0 and state_late == "closing" and idle \
            and counts == {"queued": 2, "working": 0, "done": 1, "failed": 0} and notified == [current]
        failed += say(ok, f"pause のあいだ: 待ち合わせはすぐ {state}（pending を返す）・今の区切りは終わって「できた」を知らせる・"
                          f"新しい区切りは預かるだけで始めない（{counts}）")
        queue.resume()
        done = wait_until(lambda: queue.counts()["done"] == 3 and len(notified) == 3, 10)
        ok = done and sorted(notified) == sorted(names + [late]) and not interrupted(disk_metas(queue.folder))
        failed += say(ok, f"resume すると、預かっていた区切りを続きから文字にして知らせる（{len(notified)} 個）")
    finally:
        worker.go.set()
    return failed


def check_backlog() -> int:
    """遅れている時の形（update_backlog_jobs・update_backlog_hours）。既定はオフ（s76 案 A・33-23 は本人の決定待ち）。
    "update_backlog_jobs": 300 でオン"""
    failed = 0
    launched: list[Path] = []
    saved = updater.launch
    updater.launch = lambda script, cwd: launched.append(Path(script))
    rel = {"tag": "pc-v10-31", "build": 31}
    try:
        start = jst(2026, 12, 13, 8, 0)
        clock = Clock(start)
        up, staging, logs = make_updater("backlog-off", clock, {"update_backlog_jobs": 0})
        up.backlog = lambda: 480
        first = up.apply(staging, rel)
        clock.at = start + 12 * 3600
        second = up.apply(staging, rel)
        ready = json.loads((up.folder / "ready.json").read_text(encoding="utf-8"))
        ok = first is False and second is False and not launched and ready == {"build": 31, "since": start} \
            and not any("待ちが" in line for line in logs)
        failed += say(ok, "オフ（update_backlog_jobs 0）: 待ちが 480 個で 12 時間たっても、夜の窓の外では入れ替えない（今までどおり）")
        # s79 33-23: 何も書かなければ（既定）、待ちが 300 個以上で 6 時間たったら窓の外でも入れ替える
        clock = Clock(start)
        up, staging, logs = make_updater("backlog-default", clock, {})
        up.backlog = lambda: 480
        early = up.apply(staging, rel)
        clock.at = start + 6 * 3600
        late = up.apply(staging, rel)
        ok = early is False and late is False and not launched
        failed += say(ok, f"既定（何も書かない）: 本人が決めるまでオフ。待ちが 480 個で 6 時間たっても窓の外では入れ替えない"
                          f"（すぐ {early}・6 時間 {late}）")
        launched.clear()
        waiting = [480]
        clock = Clock(start)
        up, staging, logs = make_updater("backlog-on", clock, {"update_backlog_jobs": 300, "update_backlog_hours": 6})
        up.backlog = lambda: waiting[0]
        soon = up.apply(staging, rel)                       # 用意してすぐ
        clock.at = start + 6 * 3600 - 60
        almost = up.apply(staging, rel)                     # 5 時間 59 分
        clock.at = start + 6 * 3600
        waiting[0] = 299
        few = up.apply(staging, rel)                        # 時間はたったが、待ちが足りない
        waiting[0] = 300
        both = up.apply(staging, rel)                       # 両方そろった
        ok = soon is False and almost is False and few is False and both is True and len(launched) == 1 \
            and any("待ちが 300 個あり、新しい版を用意してから 6.0 時間たった" in line for line in logs) \
            and (up.home / updater.PLANNED_FILE).is_file()          # 「終わります」の印を置く（s79 33-16）
        failed += say(ok, f"オン（300 個・6 時間）: 両方そろったときだけ窓の外（14:00）で入れ替える "
                          f"（すぐ {soon}・5:59 {almost}・299 個 {few}・300 個 {both}）")
        # 新しい番号が出たら時間を数え直す・待ちを数えられないときは働かない
        fresh = up.ready_hours({"tag": "pc-v10-32", "build": 32})
        up.backlog = lambda: (_ for _ in ()).throw(RuntimeError("no queue"))
        ok = fresh == 0.0 and up.backlog_count() == 0 \
            and up.may_swap({"tag": "pc-v10-32", "build": 32}, up.settings())[0] is False
        failed += say(ok, "新しい番号が出たら用意してからの時間を数え直す・待ちを数えられなければ入れ替えない")
    finally:
        updater.launch = saved
    return failed


CHECKS = (check_window, check_hold_and_outcomes, check_apply_window, check_script_text, check_left_text,
          check_swap_with_queue, check_swap_limits, check_pause_for_clients, check_backlog)


def run_all() -> int:
    failed = 0
    checks = CHECKS + ((check_real_script, check_real_left, check_port_taken) if os.name == "nt" else ())
    for check in checks:
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001 — 1 つが落ちても、ほかは確かめる
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が途中で落ちました: {error!r}")
    return failed


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(main())
