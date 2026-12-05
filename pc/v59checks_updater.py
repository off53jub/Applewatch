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
"""

from __future__ import annotations

import base64
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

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
    ok = default == {"window": (180, 300), "health": True, "health_seconds": 900, "max_days": 3.0, "bad": []} \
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
            and "AddSeconds(900)" in decoded and "'http://127.0.0.1:47615/'" in decoded and "$j.app -eq 'LifeLogPC'" in decoded \
            and "[int]$j.build -eq 310" in decoded and decoded.endswith(f"exit {updater.HEALTH_FAIL}") \
            and 'if "%hc%"=="7" goto unhealthy' in text and 'if "%hc%"=="0" goto healthok' in text \
            and order == sorted(order) and -1 not in order \
            and 'if exist "C:\\x\\LifeLogPC (1)" if exist "C:\\x\\LifeLogPC (1) 動かなかった版" rmdir' in text \
            and 'taskkill /IM "LifeLogPC.exe" /F' in text and text.count("-EncodedCommand") == 3
        failed += say(ok, f".cmd の中身（タスク {task or 'なし'}）: ラベル {len(names)} 個が重ならない {not overlap}・"
                          f"飛び先がある {jumps <= set(lower)}・確かめ→戻すの順 {order == sorted(order)}")
    plain = updater.update_script(1, install, updater.staging_dir(install), updater.backup_dir(install), None, ["a"],
                                  install, Path(r"C:\l.txt"))
    quiet = updater.update_script(1, install, updater.staging_dir(install), updater.backup_dir(install), None, ["a"],
                                  install, Path(r"C:\l.txt"), health={**health, "stop_mcp": False}, stop_mcp=False)
    ok = ":unhealthy" not in plain and plain.count(":swapped") == 1 and "-EncodedCommand" in plain \
        and quiet.count("-EncodedCommand") == 1 and "--mcp" not in quiet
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
        self.end_headers()
        self.wfile.write(body)


def run_script(name: str, port: int, seconds: int) -> dict:
    root = TMP / name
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
    waiter = subprocess.Popen(["ping", "-n", "2", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    script = root / "LifeLogPC-update.cmd"
    health = {"port": port, "build": 31, "seconds": seconds, "state": state, "failed": updater.failed_dir(install),
              "image": FAKE_IMAGE, "stop_mcp": False}
    script.write_text(updater.update_script(waiter.pid, install, staging, backup, None, [str(starter)], install, log,
                                            health=health, stop_mcp=False), encoding="utf-8")
    started = time.time()
    updater.launch(script, root)
    while time.time() - started < seconds + 150 and script.exists():
        time.sleep(0.5)
    time.sleep(1.0)
    read = (lambda p: p.read_text(encoding="utf-8", errors="replace").strip() if p.exists() else None)
    return {"seconds": time.time() - started, "finished": not script.exists(), "install": read(install / "版.txt"),
            "backup": read(backup / "版.txt"), "staging": staging.exists(), "failed": updater.failed_dir(install).exists(),
            "outcome": read(state / "outcome-31.txt"), "hold": (state / "hold-31.txt").exists(),
            "started": len((read(root / "started.txt") or "").splitlines()), "log": read(log) or "", "home": root / "home"}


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
    failed += say(ok, f"本当に動かす（前の番号が答える）: 新しい番号でなければ戻す（結果 {got['outcome']}）")
    return failed


CHECKS = (check_window, check_hold_and_outcomes, check_apply_window, check_script_text)


def run_all() -> int:
    failed = 0
    checks = CHECKS + ((check_real_script,) if os.name == "nt" else ())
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
