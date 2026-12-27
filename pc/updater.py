"""LifeLog PC 版 6: 自分で新しい版に入れ替える（と、見守りの画面の「再起動」）。

GitHub の off53jub/Applewatch のリリースのうち、名前が pc-v で始まるもの（例 pc-v6-123。最後の数が作った回の番号）を見て、
自分の番号（BUILD.txt）より新しければ、LifeLogPC.zip と LifeLogPC.zip.sha256 を <home>/update/ に取ってくる。
ハッシュが合えば、入っているフォルダの隣に展開し、文字にしている最中のものが無いときに、
.cmd の手順（入っているフォルダの隣に書く）に入れ替えを任せて終わる。.cmd は
1. この PC の LifeLog PC が終わるのを待つ
2. 入っているフォルダを「<フォルダ> 前の版」に名前を変える（前の「前の版」は消す）
3. 新しい版のフォルダをもとの名前にする
4. タスク スケジューラの Lifelog-HomePC-Autostart で起動し直す（無ければ同じ引数で直接起動する）
5. 自分を消す
Python のまま動かしているとき（exe でないとき）は、新しい版があるかを確かめるだけで、入れ替えない。

s59（2026-12-05）で足したもの（本人の頼み「運用で俺に手間がかからないように」）:
- 夜の窓: 自動の入れ替えは日本時間の 03:00〜05:00 だけ（config.json の "update_window": "03:00-05:00"。
  false か "off" で窓なし＝いつでも）。取ってきて展開するのはいつでも。窓の中でも、文字にしている最中は待つ（今のまま）。
  見守りの画面の「更新を確かめる」は窓を見ずにすぐ入れ替える。窓の中で手が空かない夜が続いても止まりきらないよう、
  今の番号のまま "update_window_max_days"（既定 3 日・仮）待ったら、窓の外でも手が空いたときに入れ替える（0 か false でしない）。
- 起動の確かめと自動の戻し: 入れ替えた .cmd が、起動し直したあと GET http://127.0.0.1:<番号>/ が
  {"app": "LifeLogPC", "build": <新しい番号>} を返すかを "update_health_seconds"（既定 900 秒・仮）まで見る。
  返らなければ、新しい版を止めて「<フォルダ> 動かなかった版」に移し、「前の版」をもとの名前に戻して起動し直し、
  <home>/update/hold-<番号>.txt を置く（その番号は、もっと新しい番号が出るまで取らない）。
  120 秒にしなかったのは、実測で起動から受け付けまで 1 分 47 秒〜6 分 37 秒かかっていたため（2026-11-29〜12-05 の 8 回）。
  "update_health": false で確かめない（前と同じ）。
- 2026-12-27: 受け口（番号）を開いているのにまだ返事が無いのは「モデルを読み込んでいる最中」なので、そのあいだは 3 倍（仮・
  既定で 2700 秒）まで待つ。Windows の更新で起動し直した夜に、読み込みだけで 900 秒を超えて、動く版を 2 回戻していた。
  受け口が無い・前の番号が答えるときは、前と同じ秒で戻す。
- 結果は <home>/update/outcome-<番号>.txt（ok・rolledback・stuck・kept・unknown）に置き、次に確かめるときに log.txt と
  quality-daily.json（update_ok・update_rollback・update_stuck・update_kept・update_unchecked）に 1 行・1 つ足して消す。
  知らせは出さない。
- 2026-12-25: 入れ替えの前に、番号を持たず止まったままの LifeLogPC.exe を片づける（left_script）。入れ替えられなかった
  ときは、もう動いているものがあれば 2 つ目を起動しない（listening_command）。

s76（2026-12-13。docs/s76-swap-with-queue.md）で変えたもの: 待ちが残っていても入れ替えられるようにした。
- 前は「手が空いた瞬間」を 30 秒おきに見ていたので、文字起こしの列に待ちが何百個もあると、係が区切りを終えてすぐ次に
  入るため、空いた瞬間をまず捕まえられなかった（12/12・12/13 の 2 晩、夜の窓の中で一度も入れ替えられなかった）。
- 今は、入れ替えてよい時になったら先に pause（次の区切りを始めない・新しい /transcribe を断る）をして、今の区切りと
  今の /transcribe が終わるのを "update_drain_seconds"（既定 900 秒・仮）まで待ち、終わったら入れ替える。
  待ちの列は jobs/ に残り、起動し直したあと続きから文字にする。区切りの途中で止めないので interrupted は増えない。
- 上限までに終わらなければ、resume（列を動かし直す）して、次の見回り（1 時間ごと）でもう一度。途中で切らない。
  待つあいだに夜の窓が過ぎたら、resume して次の夜に。
- 学び直し（long_busy）は pause では終わらないので、列を止めずに終わるのを待つ（今までどおり 30 秒おき）。
- 遅れている時の形（s79 33-23 から既定はオン＝ 300 個・仮。"update_backlog_jobs": 0 でオフ）: "update_backlog_jobs" が 1 以上で、待ちがその数以上あり、新しい版を用意してから
  "update_backlog_hours"（既定 6 時間・仮）たっていたら、夜の窓の外でも入れ替える。0 なら夜の窓だけ（s79 33-23 から既定は 300 個・仮）。
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable

API = "https://api.github.com/repos/off53jub/Applewatch/releases?per_page=30"
TASK = "Lifelog-HomePC-Autostart"
ZIP_NAME = "LifeLogPC.zip"
SHA_NAME = "LifeLogPC.zip.sha256"
EXE_NAME = "LifeLogPC.exe"
FIRST_CHECK = 600.0          # 起動してから 10 分後に1回目
CHECK_EVERY = 3600.0         # そのあとは 1 時間ごと（s21 使12。前は 6 時間。GitHub の数の枠は 1 時間 60 回）
IDLE_RETRY = 30.0            # 学び直しの最中なら、この間をおいて待つ（s76 まで: 文字にしている最中も、これで待っていた）
DOWNLOAD_MAX = 3_000_000_000
TAG = re.compile(r"pc-v(\d+)-(\d+)")
SHA = re.compile(r"\b([0-9a-fA-F]{64})\b")
# s59: 夜の窓・起動の確かめ・保留
JST = datetime.timezone(datetime.timedelta(hours=9), "JST")   # この PC の時計の地域に左右されないよう、日本時間を決め打ち
WINDOW = "03:00-05:00"       # 自動の入れ替えをしてよい時間（日本時間）
WINDOW_MAX_DAYS = 3.0        # 仮: 同じ版をこれだけ待ったら、窓の外でも手が空いたときに入れ替える
HEALTH_SECONDS = 900         # 仮: 起動し直してから、新しい版が答えるのを待つ秒（実測の起動は最長 6 分 37 秒）
HEALTH_LIMITS = (30, 3600)
HEALTH_STRETCH = 3           # 仮: 受け口を開いたまま読み込んでいるあいだは、上の秒の何倍まで待つか（HEALTH_LIMITS の上まで）
DEFAULT_PORT = 47615         # lifelog_pc.PORT と同じ（起動の確かめで、この PC の中から聞く番号）
HOLD = re.compile(r"hold-(\d+)\.txt")
OUTCOME = re.compile(r"outcome-(\d+)\.txt")
OUTCOMES = {"ok": ("update_ok", "新しい版が答えました"),
            "rolledback": ("update_rollback", "新しい版が答えなかったので、前の版に戻しました"),
            "stuck": ("update_stuck", "新しい版が答えませんでしたが、フォルダを動かせず新しい版のままです"),
            "kept": ("update_kept", "フォルダを使っているものがあり、入れ替えられませんでした（前の版のままです）"),
            "unknown": ("update_unchecked", "新しい版が答えるかを確かめられませんでした（新しい版のままです）")}
HEALTH_FAIL = 7              # 起動の確かめの PowerShell が「答えなかった」ときの終わりの番号（ほかの番号は「確かめられなかった」）
# s76: 待ちが残っていても入れ替える（先に pause して、今の区切りの終わりを待つ）
DRAIN_SECONDS = 900          # 仮: pause してから、今の区切りと /transcribe が終わるのを待つ上限（秒）。
                             #     実測（2026-12-13 の jobs の 2,879 個）で 1 区切りは中央 3 秒・95% が 266 秒・99% が 747 秒
DRAIN_LIMITS = (30, 3600)
DRAIN_POLL = 2.0             # pause のあと、終わったかを見る間（秒）
# s79 33-23（2026-12-13）: 既定をオン（300 個・仮）にした。12/12 と 12/13 の 2 晩、手が空かず夜の窓を逃したため。
# config.json の "update_backlog_jobs": 0 で前と同じ（夜の窓だけ）
BACKLOG_JOBS = 0             # s76 案 A・33-23 は本人の決定待ち（2026-12-14 のレビューで既定オフに戻した）。
                             # 待ちがこの数以上なら夜の窓の外でも入れ替える。config.json の "update_backlog_jobs": 300（仮）でオン
# s79 33-16: 入れ替え・起動し直しの手順が前の LifeLog PC を止めるときに置く印（gpu.PLANNED_FILE と同じ名前。
# 次の起動で「GPU で落ちた」に数えない）
PLANNED_FILE = "planned-exit.txt"
BACKLOG_HOURS = 6.0          # 仮: そのとき、新しい版を用意してからこれだけたっていること（"update_backlog_hours"）


# MARK: - 決まり（テストできるよう、外に触れない関数にしてある）


def parse_tag(tag) -> tuple[int, int] | None:
    """"pc-v6-123" → (6, 123)。違う形なら None。"""
    match = TAG.fullmatch(str(tag or ""))
    return (int(match.group(1)), int(match.group(2))) if match else None


def asset_url(release: dict, name: str) -> tuple[str, int] | None:
    for asset in release.get("assets") or []:
        if isinstance(asset, dict) and asset.get("name") == name and asset.get("browser_download_url"):
            return str(asset["browser_download_url"]), int(asset.get("size") or 0)
    return None


def pick_release(releases, build: int, skip=()) -> dict | None:
    """リリースの一覧から、build より新しい pc-v* のうちいちばん新しいもの（zip と sha256 があるもの）。
    下書きと、skip の番号（s59: 前に入れ替えて動かなかった番号）は除く。答えは {"tag", "version", "build", "zip", "zip_size", "sha"}。"""
    best = None
    skip = set(skip or ())
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        parsed = parse_tag(release.get("tag_name"))
        if not parsed or parsed[1] <= build or parsed[1] in skip:
            continue
        zipped, sha = asset_url(release, ZIP_NAME), asset_url(release, SHA_NAME)
        if not zipped or not sha:
            continue
        if best is None or parsed[1] > best["build"]:
            best = {"tag": release["tag_name"], "version": parsed[0], "build": parsed[1],
                    "zip": zipped[0], "zip_size": zipped[1], "sha": sha[0]}
    return best


def parse_sha256(text: str) -> str | None:
    """sha256sum の形（"ハッシュ  LifeLogPC.zip"）からハッシュを取り出す（小文字）"""
    match = SHA.search(text or "")
    return match.group(1).lower() if match else None


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256(path: Path, expected: str | None) -> bool:
    return bool(expected) and Path(path).is_file() and file_sha256(path) == expected.lower()


def read_build(folder: Path) -> int:
    """フォルダの BUILD.txt の番号（無ければ 0）"""
    try:
        return int((Path(folder) / "BUILD.txt").read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def safe_extract(archive: Path, dest: Path) -> None:
    """zip を dest に展開する。dest の外を指すもの（../ や絶対の場所）があれば何もせず ValueError。"""
    dest = Path(dest).resolve()
    with zipfile.ZipFile(archive) as z:
        members = z.infolist()
        for member in members:
            target = (dest / member.filename).resolve()
            if member.filename.startswith(("/", "\\")) or ":" in member.filename or \
                    (target != dest and dest not in target.parents):
                raise ValueError(f"zip の中に、展開先の外を指すものがあります: {member.filename}")
        z.extractall(dest)


def find_root(folder: Path) -> Path | None:
    """LifeLogPC.exe のあるフォルダ（展開したフォルダそのものか、その中のただ1つのフォルダ）"""
    folder = Path(folder)
    if (folder / EXE_NAME).is_file():
        return folder
    subs = [p for p in folder.iterdir() if p.is_dir()]
    if len(subs) == 1 and (subs[0] / EXE_NAME).is_file():
        return subs[0]
    return None


def backup_dir(install: Path) -> Path:
    return Path(install).with_name(Path(install).name + " 前の版")


def staging_dir(install: Path) -> Path:
    return Path(install).with_name(Path(install).name + " 新しい版")


def failed_dir(install: Path) -> Path:
    """s59: 起動の確かめで答えなかった版を、前の版に戻すあいだ置いておく所（戻して起動したら消す）"""
    return Path(install).with_name(Path(install).name + " 動かなかった版")


# MARK: - s59 夜の窓・保留


def parse_window(value) -> tuple[int, int] | None:
    """"03:00-05:00" → (180, 300)（日本時間の 0 時からの分）。false・null・""・"off" は窓なし（いつでも）→ None。
    形が違えば ValueError。始まりと終わりが同じなら窓なし。"23:00-02:00" のように日をまたいでもよい。"""
    if value is None or value is False or (isinstance(value, str) and value.strip().lower() in ("", "off", "none")):
        return None
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", value) if isinstance(value, str) else None
    if not match:
        raise ValueError(f"update_window の形が違います: {value!r}（例 \"03:00-05:00\"）")
    h1, m1, h2, m2 = (int(g) for g in match.groups())
    if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59:
        raise ValueError(f"update_window の時刻が違います: {value!r}")
    start, end = (h1 * 60 + m1) % 1440, (h2 * 60 + m2) % 1440
    return None if start == end else (start, end)


def in_window(epoch: float, window: tuple[int, int] | None) -> bool:
    """epoch（秒）が、日本時間で窓の中か（窓なしなら いつでも True）。この PC・CI の時計の地域は見ない。"""
    if window is None:
        return True
    moment = datetime.datetime.fromtimestamp(float(epoch), JST)
    minute = moment.hour * 60 + moment.minute
    start, end = window
    return start <= minute < end if start < end else (minute >= start or minute < end)


def window_text(window: tuple[int, int] | None) -> str:
    if window is None:
        return "いつでも"
    return "{:02d}:{:02d}〜{:02d}:{:02d}".format(window[0] // 60, window[0] % 60, window[1] // 60, window[1] % 60)


def held_builds(folder: Path) -> set[int]:
    """<home>/update/hold-<番号>.txt の番号（前に入れ替えて動かなかった番号）"""
    try:
        names = [p.name for p in Path(folder).iterdir()]
    except OSError:
        return set()
    return {int(m.group(1)) for m in (HOLD.fullmatch(n) for n in names) if m}


def read_settings(config: dict | None) -> dict:
    """config.json の s59 の設定を読む（形が違えば既定に。"bad" に違った鍵の名前）"""
    config = config if isinstance(config, dict) else {}
    bad = []
    try:
        window = parse_window(config.get("update_window", WINDOW))
    except ValueError:
        window, bad = parse_window(WINDOW), bad + ["update_window"]
    seconds = config.get("update_health_seconds", HEALTH_SECONDS)
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) \
            or not HEALTH_LIMITS[0] <= seconds <= HEALTH_LIMITS[1]:
        seconds, bad = HEALTH_SECONDS, bad + (["update_health_seconds"] if "update_health_seconds" in config else [])
    days = config.get("update_window_max_days", WINDOW_MAX_DAYS)
    if days is False or days is None:
        days = 0.0
    elif isinstance(days, bool) or not isinstance(days, (int, float)) or days < 0:
        days, bad = WINDOW_MAX_DAYS, bad + ["update_window_max_days"]
    # s76: 今の区切りの終わりを待つ上限・遅れている時の形（既定はオフ）
    drain = config.get("update_drain_seconds", DRAIN_SECONDS)
    if isinstance(drain, bool) or not isinstance(drain, (int, float)) \
            or not DRAIN_LIMITS[0] <= drain <= DRAIN_LIMITS[1]:
        drain, bad = DRAIN_SECONDS, bad + (["update_drain_seconds"] if "update_drain_seconds" in config else [])
    jobs = config.get("update_backlog_jobs", BACKLOG_JOBS)
    if jobs is False or jobs is None:
        jobs = 0
    elif isinstance(jobs, bool) or not isinstance(jobs, (int, float)) or jobs < 0:
        jobs, bad = BACKLOG_JOBS, bad + ["update_backlog_jobs"]
    hours = config.get("update_backlog_hours", BACKLOG_HOURS)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours < 0:
        hours, bad = BACKLOG_HOURS, bad + (["update_backlog_hours"] if "update_backlog_hours" in config else [])
    return {"window": window, "health": config.get("update_health") is not False, "health_seconds": int(seconds),
            "max_days": float(days), "drain_seconds": int(drain), "backlog_jobs": int(jobs),
            "backlog_hours": float(hours), "bad": bad}


def _cmd_quote(text: str) -> str:
    """.cmd に書く引数（% は %% にする。" を含むものは使わない）"""
    text = str(text).replace("%", "%%")
    if '"' in text:
        raise ValueError(f"\" を含む引数は .cmd に書けません: {text}")
    return f'"{text}"'


def start_lines(task: str | None, argv: list[str], cwd: Path, log: Path, prefix: str = "") -> list[str]:
    """起動し直す行。task があればタスク スケジューラで起動し、20 秒たっても exe が見えなければ（タスクが無ければ）
    同じ引数で直接起動する。（ラベルの名前は、ほかのラベルの頭と重ならないものにしてある。
    s59: 1 つの .cmd に 2 回書くときは prefix でラベルを分ける）"""
    direct = f'start "LifeLog PC" /D {_cmd_quote(cwd)} ' + " ".join(_cmd_quote(a) for a in argv)
    if not task:
        return [direct]
    image = Path(argv[0]).name
    return [f"schtasks /run /tn {_cmd_quote(task)} >nul 2>&1",
            f"if errorlevel 1 goto {prefix}directstart",
            "set /a k=0",
            f":{prefix}checkup",
            "ping -n 3 127.0.0.1 >nul",
            f'tasklist /FI "IMAGENAME eq {image}" /NH 2>nul | findstr /I /C:"{image}" >nul',
            f"if not errorlevel 1 goto {prefix}launched",
            "set /a k+=1",
            f"if %k% LSS 10 goto {prefix}checkup",
            _say(log, "起動の手順: タスクで起動できなかったので、直接起動します"),
            f":{prefix}directstart",
            direct,
            f":{prefix}launched"]


def mark_planned(home: Path, why: str) -> None:
    """s79 33-16: これから自分で終わる（入れ替え・起動し直し）ことを、次の起動に知らせる印を置く"""
    try:
        (Path(home) / PLANNED_FILE).write_text(f"{os.getpid()} {why}\n", encoding="utf-8")
    except OSError:
        pass


# s79 33-16（2026-12-13 夜の本人の決定。docs/s79-pc.md の「版の入れ方」）: 入れ替え・起動し直しの手順（.cmd）は、
# 前の LifeLog PC がまだ動いていたら、いきなり止めない。まず HOME に EXIT_REQUEST を置いて「区切りで終わって」と頼み、
# アプリが今の区切りを終えて自分で終わるのを待つ（Updater.leave_if_asked）。それでも終わらないときだけ、印を置いてから止める。
# 12/13 は、外から動かした手順が 2 分で taskkill /F し、文字にしている最中の終了が「GPU で落ちた」に 2 回数えられて、
# 約 11.5 時間 Whisper 抜きになった。ふだんの入れ替え（Updater.apply）はアプリが先に自分で終わるので、頼む所までは来ない。
EXIT_REQUEST = "exit-request.txt"
EXIT_ASK_AFTER = 10        # この回数（1 回が約 1 秒）待っても動いていたら頼む
EXIT_FORCE_AFTER = 1000    # ここまで待っても終わらなければ止める（区切りを待つ上限 900 秒 ＋ 余り。仮）
EXIT_KEEP = 1800.0         # これより古い頼みは使わない（秒）


def take_exit_request(home: Path, now: float | None = None, pid: int | None = None) -> bool:
    """手順からの「区切りで終わって」を読んで消す。自分あての新しい頼みなら True"""
    path = Path(home) / EXIT_REQUEST
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
        head = path.read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        return False
    try:
        path.unlink()
    except OSError:
        pass
    return bool(head) and head[0] == str(os.getpid() if pid is None else pid) and -60.0 <= age <= EXIT_KEEP


def _wait_lines(pid: int, log: Path, force_after: int | None = None) -> list[str]:
    pid = int(pid)
    force = max(EXIT_ASK_AFTER + 20, int(EXIT_FORCE_AFTER if force_after is None else force_after))
    planned = Path(log).parent / PLANNED_FILE
    request = Path(log).parent / EXIT_REQUEST
    return [
        "set /a n=0",
        ":waitloop",
        # tasklist の表の PID は前後に空白がある。見つからなければ（終わっていれば）次へ
        f'tasklist /FI "PID eq {pid}" /NH 2>nul | findstr /C:" {pid} " >nul',
        "if errorlevel 1 goto exited",
        "set /a n+=1",
        # s79 33-16: まず「区切りで終わって」と頼む（アプリが今の区切りを終えて自分で終わる）
        f"if %n% EQU {EXIT_ASK_AFTER} >{_cmd_quote(request)} echo {pid} cmd",
        f"if %n% EQU {EXIT_ASK_AFTER} " + _say(log, "手順: 前の LifeLog PC がまだ動いているので、今の区切りで終わるよう頼みました"),
        # それでも終わらないときだけ止める。止める前に印を置く（次の起動が「GPU で落ちた」に数えないように。HOME に置く）
        f"if %n% GEQ {force} >{_cmd_quote(planned)} echo {pid} cmd",
        f"if %n% GEQ {force} taskkill /PID {pid} /F >nul 2>&1",
        f"if %n% GEQ {force} " + _say(log, "手順: 前の LifeLog PC が終わらないので止めました"),
        f"if %n% GEQ {force + 5} goto exited",
        "ping -n 2 127.0.0.1 >nul",
        "goto waitloop",
        ":exited",
        f"if exist {_cmd_quote(request)} del {_cmd_quote(request)} >nul 2>&1",
    ]


def _say(log: Path, text: str) -> str:
    return f">>{_cmd_quote(log)} echo %date% %time% {text}"


def _encoded(script: str) -> str:
    """PowerShell の文を動かす .cmd の 1 行（.cmd の中の引用符の扱いに左右されないよう -EncodedCommand で渡す）"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return f"powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {encoded} >nul 2>&1"


def _stop_mcp_lines() -> list[str]:
    """入れ替えの前に、Claude の道具として動いている LifeLogPC.exe --mcp を止める .cmd の行。"""
    script = ("Get-CimInstance Win32_Process -Filter \"Name='LifeLogPC.exe'\" -ErrorAction SilentlyContinue | "
              "Where-Object { $_.CommandLine -match '--mcp' } | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    return [_encoded(script), "ping -n 2 127.0.0.1 >nul"]


LEFT_AFTER = 120             # 起動してからこの秒数たっても番号を持っていない LifeLogPC.exe は「止まったまま」と見る（仮。
                             #     ふつうは、モデルを読み込む前の数秒で番号を持つ）


def left_script(install: Path, port: int, after: int = LEFT_AFTER) -> str:
    """入れ替えの前に、止まったままの LifeLogPC.exe を片づける PowerShell の文。
    番号が使われていて始められなかったものが、見えない窓で Enter を待ったまま残り、フォルダをつかみ続けたことがある
    （2026-12-25 の夜に 3 回続けて入れ替えられなかった）。止めるのは次の 4 つが全部そろうものだけ:
    このフォルダの exe・道具や試し（--mcp・--test・--download）でない・番号を持っていない・after 秒より前に起動した。
    番号を持っているもの（文字にしている LifeLog PC）は、ここでは止めない。"""
    exe = str(Path(install) / EXE_NAME).replace("'", "''")
    return (f"$own=@(Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue | "
            "ForEach-Object { $_.OwningProcess });"
            f"Get-CimInstance Win32_Process -Filter \"Name='{EXE_NAME}'\" -ErrorAction SilentlyContinue | "
            f"Where-Object {{ $_.ExecutablePath -eq '{exe}' -and $_.CommandLine -notmatch '--(mcp|test|download)' -and "
            f"$own -notcontains $_.ProcessId -and $_.CreationDate -lt (Get-Date).AddSeconds(-{int(after)}) }} | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")


def listening_command(port: int) -> str:
    """番号で待っているものがあれば 0、無ければ HEALTH_FAIL で終わる行（モデルを読み込んでいる最中でも分かるよう、
    つながるかだけを見る）。PowerShell が動かないときは、そのほかの番号（＝無いとみなして起動する）。"""
    return _encoded("try{$c=New-Object System.Net.Sockets.TcpClient;"
                    f"$c.Connect('127.0.0.1',{int(port)});$c.Close();exit 0}}catch{{exit {HEALTH_FAIL}}}")


def health_limit(seconds: int) -> int:
    """読み込んでいる最中の版を、いちばん長く待つ秒"""
    return max(int(seconds), min(int(seconds) * HEALTH_STRETCH, HEALTH_LIMITS[1]))


def health_command(port: int, build: int, seconds: int) -> str:
    """s59: 起動の確かめの PowerShell の行。seconds のあいだ 3 秒おきに GET http://127.0.0.1:<port>/ を聞き、
    {"app": "LifeLogPC", "build": <build>} が返れば 0、返らなければ HEALTH_FAIL（7）で終わる。
    PowerShell が無い・動かないときは、そのほかの番号になる（.cmd は「確かめられなかった」として新しい版のままにする）。
    seconds を過ぎても、番号で待っているものがあり、まだ何も答えていなければ（モデルの読み込み中）、health_limit まで待つ。"""
    script = ("$ProgressPreference='SilentlyContinue';"
              "try{[System.Net.WebRequest]::DefaultWebProxy=$null}catch{};"
              f"$end=(Get-Date).AddSeconds({int(seconds)});$max=(Get-Date).AddSeconds({health_limit(seconds)});$other=$false;"
              "while((Get-Date) -lt $max){"
              f"if((Get-Date) -ge $end -and ($other -or -not (Get-NetTCPConnection -LocalPort {int(port)} -State Listen "
              "-ErrorAction SilentlyContinue))){break};"
              f"try{{$j=Invoke-RestMethod -UseBasicParsing -TimeoutSec 5 -Uri 'http://127.0.0.1:{int(port)}/';"
              f"if($j.app -eq 'LifeLogPC' -and [int]$j.build -eq {int(build)}){{exit 0}};$other=$true}}catch{{}};"
              "Start-Sleep -Seconds 3};"
              f"exit {HEALTH_FAIL}")
    return _encoded(script)


def _health_lines(health: dict, install: Path, backup: Path, task: str | None, argv: list[str], cwd: Path,
                  log: Path) -> list[str]:
    """s59: 入れ替えたあとの行（起動 → 確かめ → 答えなければ前の版に戻して起動し直す）。
    どの時点でも、まるごとの版がどこかのフォルダに 1 つは残るよう、フォルダは名前を変える（move）だけで動かし、
    消すのは「戻した前の版をもとの名前に置けた」あとだけ。"""
    q = _cmd_quote
    build = int(health["build"])
    seconds = int(health["seconds"])
    state = Path(health["state"])
    failed = Path(health["failed"])
    image = str(health.get("image") or EXE_NAME)
    outcome = state / f"outcome-{build}.txt"
    hold = state / f"hold-{build}.txt"
    return [
        _say(log, "更新の手順: 入れ替えました"),
        *start_lines(task, argv, cwd, log),
        _say(log, f"更新の手順: 起動しました。新しい版 {build} が答えるかを最大 {seconds} 秒（読み込み中なら {health_limit(seconds)} 秒）見ます"),
        health_command(int(health["port"]), build, seconds),
        "set hc=%errorlevel%",
        'if "%hc%"=="0" goto healthok',
        f'if "%hc%"=="{HEALTH_FAIL}" goto unhealthy',
        _say(log, "更新の手順: 答えるかを確かめられませんでした（PowerShell が動かないかもしれません）。新しい版のままにします"),
        f">{q(outcome)} echo unknown",
        "goto finish",
        ":healthok",
        _say(log, f"更新の手順: 新しい版 {build} が答えました"),
        f">{q(outcome)} echo ok",
        "goto finish",
        ":unhealthy",
        _say(log, f"更新の手順: 新しい版 {build} が、待っても答えないので、前の版に戻します"),
        f">{q(hold)} echo %date% %time%",
        f"if not exist {q(backup)} goto stuck",
        "set /a r=0",
        ":tryback",
        # s79 33-16: 答えない新しい版を止めるのも手順なので、印を置く（番号は分からないので "any"）
        f">{q(Path(log).parent / PLANNED_FILE)} echo any cmd",
        f"taskkill /IM {q(image)} /F >nul 2>&1",
        *(_stop_mcp_lines() if health.get("stop_mcp", True) else []),
        f"if exist {q(failed)} rmdir /s /q {q(failed)}",
        f"move {q(install)} {q(failed)} >nul 2>&1",
        "if not errorlevel 1 goto backout",
        "set /a r+=1",
        "if %r% GEQ 30 goto stuck",
        "ping -n 3 127.0.0.1 >nul",
        "goto tryback",
        ":backout",
        "set /a b=0",
        ":putback",
        f"move {q(backup)} {q(install)} >nul 2>&1",
        "if not errorlevel 1 goto restored",
        "set /a b+=1",
        "if %b% GEQ 10 goto putnew",
        "ping -n 3 127.0.0.1 >nul",
        "goto putback",
        ":putnew",
        _say(log, "更新の手順: 前の版をもとの名前に置けませんでした。新しい版をもとに戻して起動します"),
        f"move {q(failed)} {q(install)} >nul 2>&1",
        f">{q(outcome)} echo stuck",
        "goto relaunch",
        ":restored",
        _say(log, f"更新の手順: 前の版に戻しました（{build} は、もっと新しい版が出るまで取りません）"),
        f">{q(outcome)} echo rolledback",
        "goto relaunch",
        ":stuck",
        _say(log, "更新の手順: 前の版に戻せないので、新しい版のまま起動します"),
        f">{q(outcome)} echo stuck",
    ]


def update_script(pid: int, install: Path, staging: Path, backup: Path, task: str | None, argv: list[str],
                  cwd: Path, log: Path, health: dict | None = None, stop_mcp: bool = True) -> str:
    """入れ替えの .cmd の中身。1行目と2行目は英数字だけ（chcp 65001 のあとから UTF-8 の名前が読める）。
    s59: health（{"port", "build", "seconds", "state", "failed", "image"}）があれば、入れ替えて起動したあと答えるかを確かめ、
    答えなければ前の版に戻す（_health_lines）。無ければ前と同じ中身。
    stop_mcp=False（と health の "stop_mcp": False）は確かめ用（この PC で動いている LifeLogPC.exe --mcp を止めない）。"""
    q = _cmd_quote
    if health is not None:
        failed = Path(health["failed"])
        kept = Path(health["state"]) / f"outcome-{int(health['build'])}.txt"
        tail = [*_health_lines(health, install, backup, task, argv, cwd, log),
                ":relaunch",
                # 2026-12-25: 見張りなどがもう起こしていたら、2 つ目を起動しない（番号がぶつかって、止まったまま残る）
                listening_command(int(health["port"])),
                "if errorlevel 1 goto startagain",
                _say(log, "更新の手順: LifeLog PC はもう動いているので、起動しません"),
                "goto finish",
                ":startagain",
                *start_lines(task, argv, cwd, log, prefix="bk"),
                _say(log, "更新の手順: 起動しました"),
                ":finish",
                # 動かなかった版は、もとの名前に何かが置けているときだけ消す（置けていなければ、それが残る唯一の版）
                f"if exist {q(install)} if exist {q(failed)} rmdir /s /q {q(failed)}",
                '(goto) 2>nul & del "%~f0"']
    else:
        tail = [":swapped",
                _say(log, "更新の手順: 入れ替えました"),
                ":relaunch",
                *start_lines(task, argv, cwd, log),
                _say(log, "更新の手順: 起動しました"),
                '(goto) 2>nul & del "%~f0"']
    lines = ["@echo off", "chcp 65001 >nul", *_wait_lines(pid, log),
             _say(log, "更新の手順: 前の版を終えました。入れ替えます"),
             # この PC の Claude が使う道具（LifeLogPC.exe --mcp）も同じフォルダを使うので、先に止める
             # （止めないと入れ替えられず、今の版のままになる。2026-11-07）
             *(_stop_mcp_lines() if stop_mcp else []),
             *([_encoded(left_script(install, int(health["port"]), int(health.get("left_after", LEFT_AFTER))))]
               if health is not None else []),
             f"if exist {q(backup)} rmdir /s /q {q(backup)}",
             f"if exist {q(backup)} goto keepold",
             "set /a m=0",
             ":trymove",
             f"move {q(install)} {q(backup)} >nul 2>&1",
             "if not errorlevel 1 goto moved",
             "set /a m+=1",
             "if %m% GEQ 30 goto keepold",
             "ping -n 3 127.0.0.1 >nul",
             "goto trymove",
             ":moved",
             f"move {q(staging)} {q(install)} >nul 2>&1",
             "if not errorlevel 1 goto swapped",
             _say(log, "更新の手順: 新しい版を置けませんでした。前の版に戻します"),
             f"move {q(backup)} {q(install)} >nul 2>&1",
             "goto relaunch",
             ":keepold",
             _say(log, "更新の手順: 入れ替えられませんでした（フォルダを使っているソフトがあるかもしれません）。今の版のまま起動します"),
             *([f">{q(kept)} echo kept"] if health is not None else []),
             "goto relaunch",
             *([":swapped"] if health is not None else []),
             *tail]
    return "\r\n".join(lines) + "\r\n"


def restart_script(pid: int, task: str | None, argv: list[str], cwd: Path, log: Path) -> str:
    """起動し直すだけの .cmd の中身"""
    lines = ["@echo off", "chcp 65001 >nul", *_wait_lines(pid, log), *start_lines(task, argv, cwd, log),
             _say(log, "再起動の手順: 起動しました"), '(goto) 2>nul & del "%~f0"']
    return "\r\n".join(lines) + "\r\n"


def task_exists(task: str | None) -> bool:
    if not task or os.name != "nt":
        return False
    try:
        out = subprocess.run(["schtasks", "/query", "/tn", task], capture_output=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def launch(script: Path, cwd: Path) -> None:
    """.cmd を、この PC の LifeLog PC とは切り離して動かす（こちらが終わっても続くように）。
    窓の無い自分用の画面で動かすので、中で使う ping・tasklist の窓は出ない（start で起動する LifeLog PC には窓が出る）。"""
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
    command = [os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", str(script)]
    try:
        subprocess.Popen(command, cwd=str(cwd), creationflags=flags | breakaway, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        # 切り離しが許されていないところ（ジョブの中）では、そのまま動かす
        subprocess.Popen(command, cwd=str(cwd), creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def https_context() -> ssl.SSLContext:
    """暗号の設定。SSLKEYLOGFILE が使えない場所を指していても落ちないよう、自分で作る。"""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    return context


def self_command() -> list[str]:
    """今と同じ起動のしかた（exe と引数。Python なら python とファイルと引数）"""
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    return [sys.executable, str(Path(sys.argv[0]).resolve()), *sys.argv[1:]]


# MARK: - 確かめる・取ってくる・入れ替える


class Updater:
    def __init__(self, home: Path, build: int, frozen: bool, install: Path, auto: bool,
                 busy: Callable[[], bool], pause: Callable[[], None], resume: Callable[[], None],
                 log: Callable[[str], None], task: str | None = TASK, api: str = API,
                 exit: Callable[[], None] | None = None, config: Callable[[], dict] | None = None,
                 port: int = DEFAULT_PORT, record: Callable[[dict], object] | None = None,
                 now: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None,
                 long_busy: Callable[[], bool] | None = None, backlog: Callable[[], int] | None = None) -> None:
        self.home = Path(home)
        self.folder = self.home / "update"
        self.build = build
        self.frozen = frozen
        self.install = Path(install)
        self.auto = auto
        self.busy = busy
        self.pause = pause
        self.resume = resume
        self.log = log
        self.task = task
        self.api = api
        self.exit = exit or (lambda: os._exit(0))
        self.cwd = Path.cwd()
        self.running = threading.Lock()
        self.state = "まだ確かめていません"
        self.checked: float | None = None
        self.latest: dict | None = None
        self.error: str | None = None
        # s59: config.json を読む関数（毎回読むので、書き換えれば起動し直さなくても効く）・起動の確かめで聞く番号・
        # 結果を quality-daily.json に足す関数・時計（試すときに作り物にする）
        self.config = config or (lambda: {})
        self.port = int(port or DEFAULT_PORT)
        self.record = record or (lambda values: None)
        self.now = now or time.time
        self.sleep = sleep or time.sleep
        # s76: pause しても終わらない長い仕事（学び直し）をしている最中か・文字起こしの列で待っている数
        # （どちらも渡されなければ「していない」「0 個」＝前と同じ見方）
        self.long_busy = long_busy or (lambda: False)
        self.backlog = backlog or (lambda: 0)
        self.warned: set[str] = set()
        self.import_urllib()

    @staticmethod
    def import_urllib() -> None:
        import urllib.request  # noqa: F401 — exe に入るように

    def status(self) -> dict:
        settings = self.settings()
        return {"build": self.build, "auto": self.auto, "frozen": self.frozen, "state": self.state,
                "checked": self.checked, "latest": (self.latest or {}).get("tag"), "error": self.error,
                "window": window_text(settings["window"]), "held": sorted(held_builds(self.folder))}

    # MARK: s59 夜の窓・結果・保留

    def settings(self) -> dict:
        try:
            config = self.config()
        except Exception:  # noqa: BLE001 — 読めなければ既定で
            config = {}
        settings = read_settings(config)
        for key in settings["bad"]:
            if key not in self.warned:
                self.warned.add(key)
                self.log(f"更新: config.json の {key} の形が違うので、既定を使います")
        return settings

    def waited_days(self) -> float:
        """今の番号のまま、新しい版を入れ替えずに待っている日数（新しい版が続けて出ても数え直さない。
        入れ替わって今の番号が変われば数え直す）。<home>/update/waiting.json に、初めて待った時刻を置く。"""
        path = self.folder / "waiting.json"
        now = self.now()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("build") == self.build and isinstance(data.get("since"), (int, float)):
                return max(0.0, (now - float(data["since"])) / 86400.0)
        except (OSError, ValueError):
            pass
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"build": self.build, "since": now}), encoding="utf-8")
        except OSError:
            pass
        return 0.0

    def may_swap(self, release: dict, settings: dict) -> tuple[bool, str]:
        """自動で入れ替えてよいか（夜の窓の中か、同じ版を max_days 日より長く待ったか）と、その理由"""
        window = settings["window"]
        if window is None:
            return True, "窓なし"
        if in_window(self.now(), window):
            return True, f"夜の窓（{window_text(window)}）の中"
        days = settings["max_days"]
        if days > 0 and self.waited_days() >= days:
            return True, f"{days:g} 日待っても夜に入れ替えられなかった"
        # s76: 遅れている時の形（既定はオフ）。待ちが多く、新しい版を用意してから時間がたっていれば、窓の外でも
        jobs = settings.get("backlog_jobs", 0)
        if jobs > 0:
            waiting = self.backlog_count()
            hours = self.ready_hours(release)
            if waiting >= jobs and hours >= settings.get("backlog_hours", BACKLOG_HOURS):
                return True, f"待ちが {waiting} 個あり、新しい版を用意してから {hours:.1f} 時間たった"
        return False, f"夜の窓（{window_text(window)}）の外"

    def backlog_count(self) -> int:
        """文字起こしの列で待っている数（数えられなければ 0＝遅れている時の形は働かない）"""
        try:
            return max(0, int(self.backlog()))
        except Exception:  # noqa: BLE001
            return 0

    def ready_hours(self, release: dict) -> float:
        """その番号の新しい版を用意してから（初めて apply に来てから）の時間。<home>/update/ready.json に、
        初めて用意できた時刻を置く（新しい番号が出たら数え直す）。読めない・書けないときは 0 時間。"""
        path = self.folder / "ready.json"
        now = self.now()
        build = int(release.get("build") or 0)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("build") == build and isinstance(data.get("since"), (int, float)):
                return max(0.0, (now - float(data["since"])) / 3600.0)
        except (OSError, ValueError):
            pass
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"build": build, "since": now}), encoding="utf-8")
        except OSError:
            pass
        return 0.0

    def report_outcomes(self) -> list[tuple[int, str]]:
        """入れ替えの .cmd が残した結果（outcome-<番号>.txt）を log.txt と quality-daily.json に書いて消す。
        今の番号以下の保留（hold-<番号>.txt）も消す（もう使わない）。書いた (番号, 結果) を返す。"""
        done: list[tuple[int, str]] = []
        try:
            files = sorted(self.folder.iterdir()) if self.folder.is_dir() else []
        except OSError:
            return done
        for path in files:
            match = OUTCOME.fullmatch(path.name)
            if not match:
                continue
            try:
                words = path.read_text(encoding="utf-8", errors="replace").split()
            except OSError:
                continue
            word = words[0].lower() if words else "unknown"
            key, label = OUTCOMES.get(word, OUTCOMES["unknown"])
            build = int(match.group(1))
            self.log(f"更新: {build} の入れ替えの結果: {label}")
            try:
                self.record({key: 1})
            except Exception as error:  # noqa: BLE001 — 品質の記録に書けなくても続ける
                self.log(f"更新: 結果を品質の記録に書けませんでした: {type(error).__name__}")
            path.unlink(missing_ok=True)
            done.append((build, word if word in OUTCOMES else "unknown"))
        for build in held_builds(self.folder):
            if build <= self.build:
                (self.folder / f"hold-{build}.txt").unlink(missing_ok=True)
        return done

    def open(self, url: str, timeout: float = 30.0):
        import urllib.request

        request = urllib.request.Request(url, headers={"User-Agent": f"LifeLogPC/{self.build}",
                                                       "Accept": "application/vnd.github+json"})
        context = https_context() if url.startswith("https:") else None
        return urllib.request.urlopen(request, timeout=timeout, context=context)

    def fetch_releases(self) -> list:
        import urllib.error

        try:
            with self.open(self.api) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code in (403, 429) and error.headers.get("X-RateLimit-Remaining") == "0":
                reset = error.headers.get("X-RateLimit-Reset")
                when = time.strftime("%H:%M", time.localtime(int(reset))) if reset and reset.isdigit() else "しばらく"
                raise RuntimeError(f"GitHub に問い合わせられる回数を使い切りました（{when} まで待ちます）") from error
            raise

    def start(self) -> None:
        """起動して 10 分後に1回、そのあとは 1 時間ごとに確かめる（auto_update が false なら確かめない）"""
        if not self.auto:
            self.state = "自動の更新はオフです（見守りの画面のボタンで確かめられます）"
            self.log("自動の更新はオフです")
            return

        def loop() -> None:
            time.sleep(FIRST_CHECK)
            while True:
                self.run()
                time.sleep(CHECK_EVERY)

        threading.Thread(target=loop, name="updater", daemon=True).start()

    def trigger(self) -> bool:
        """見守りの画面のボタン。裏で確かめる。すでに確かめている最中なら False。"""
        if self.running.locked():
            return False
        # s59: ボタンからは夜の窓を見ずに、すぐ入れ替える（急ぎの直し用）
        threading.Thread(target=self.run, kwargs={"manual": True}, name="updater-now", daemon=True).start()
        return True

    def run(self, manual: bool = False) -> None:
        if not self.running.acquire(blocking=False):
            return
        try:
            self.check_and_apply(manual)
        except Exception as error:  # noqa: BLE001 — 更新できなくても、いつもどおり動く
            self.error = str(error) or repr(error)
            self.state = "確かめられませんでした"
            self.log(f"更新: うまくいきませんでした: {error!r}")
        finally:
            self.running.release()

    def check_and_apply(self, manual: bool = False) -> None:
        self.state = "確かめています"
        try:  # s59: 前の入れ替えの結果（.cmd が置いたもの）を記録に書く
            self.report_outcomes()
        except Exception as error:  # noqa: BLE001
            self.log(f"更新: 前の入れ替えの結果を読めませんでした: {type(error).__name__}")
        self.log(f"更新: 新しい版があるか確かめます（今の番号 {self.build}）")
        releases = self.fetch_releases()
        self.checked = time.time()
        self.error = None
        held = {b for b in held_builds(self.folder) if b > self.build}
        release = pick_release(releases, self.build, skip=held)
        self.latest = release
        if release is None:
            note = f"（{'・'.join(map(str, sorted(held)))} は前に動かなかったので飛ばしています）" if held else ""
            self.state = "今の版がいちばん新しい版です" + note
            self.log("更新: 今の版がいちばん新しい版です" + note)
            return
        self.log(f"更新: 新しい版 {release['tag']} があります")
        if not self.frozen:
            self.state = f"新しい版 {release['tag']} があります（Python のまま動いているので、入れ替えません）"
            self.log("更新: Python のまま動いているので、入れ替えません")
            return
        staging = self.prepare(release, self.install)
        self.apply(staging, release, manual)

    def download(self, release: dict) -> Path:
        """zip と sha256 を <home>/update/ に取ってきて、ハッシュを確かめる。合わなければ消して RuntimeError。"""
        self.folder.mkdir(parents=True, exist_ok=True)
        if release.get("zip_size") and shutil.disk_usage(self.folder).free < release["zip_size"] * 4:
            raise RuntimeError("ディスクの空きが足りないので、新しい版を取ってきません")
        with self.open(release["sha"]) as response:
            expected = parse_sha256(response.read(4096).decode("utf-8", "replace"))
        if not expected:
            raise RuntimeError("sha256 のファイルが読めませんでした")
        target = self.folder / f"LifeLogPC-{release['build']}.zip"
        if not verify_sha256(target, expected):
            for old in self.folder.glob("LifeLogPC-*.zip*"):
                old.unlink(missing_ok=True)
            self.state = f"新しい版 {release['tag']} を取ってきています"
            self.log(f"更新: {release['tag']} を取ってきます（{release.get('zip_size', 0) / 1e6:.0f}MB）")
            part = target.with_name(target.name + ".part")
            size = 0
            with self.open(release["zip"], timeout=120) as response, part.open("wb") as f:
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > DOWNLOAD_MAX:
                        raise RuntimeError("新しい版の zip が大きすぎます")
                    f.write(chunk)
            part.replace(target)
        if not verify_sha256(target, expected):
            target.unlink(missing_ok=True)
            raise RuntimeError("取ってきた zip のハッシュが合いません（消しました）")
        (self.folder / SHA_NAME).write_text(f"{expected}  {ZIP_NAME}\n", encoding="utf-8")
        self.log(f"更新: ハッシュが合いました（{expected[:12]}…）")
        return target

    def prepare(self, release: dict, install: Path) -> Path:
        """取ってきて、入っているフォルダの隣（「<フォルダ> 新しい版」）に展開する。そのフォルダを返す。"""
        staging = staging_dir(install)
        if read_build(staging) == release["build"] and (staging / EXE_NAME).is_file():
            self.log(f"更新: 展開したものがもうあります（{staging}）")
            return staging
        archive = self.download(release)
        temp = staging.with_name(staging.name + ".tmp")
        for old in (temp, staging):
            if old.exists():
                shutil.rmtree(old)
        temp.mkdir(parents=True)
        self.state = f"新しい版 {release['tag']} を展開しています"
        safe_extract(archive, temp)
        root = find_root(temp)
        if root is None:
            shutil.rmtree(temp, ignore_errors=True)
            raise RuntimeError(f"zip の中に {EXE_NAME} がありません")
        root.replace(staging)
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)
        got = read_build(staging)
        if got != release["build"]:
            shutil.rmtree(staging, ignore_errors=True)
            raise RuntimeError(f"展開した版の番号が {got} です（{release['build']} のはず）")
        archive.unlink(missing_ok=True)
        self.log(f"更新: 展開しました（{staging}）")
        return staging

    def make_idle(self, release: dict, settings: dict, manual: bool = False) -> bool:
        """s76: 入れ替えの前に手を空ける。空いたら True（pause したまま返る＝次の区切りは始まらない）。
        空かなければ resume して False（途中で切らない。次の見回りか次の夜にもう一度）。
        前は「空いた瞬間」を 30 秒おきに見ていたので、待ちの列が長いと捕まえられなかった。今は先に pause して、
        今の区切りと今の /transcribe の終わりだけを "update_drain_seconds" まで待つ（列が空くのは待たない）。
        学び直し（long_busy）は pause では終わらず何時間もかかるので、そのあいだは列を止めずに待つ（今までどおり）。"""
        tag = release["tag"]
        limit = float(settings.get("drain_seconds", DRAIN_SECONDS))

        def too_late() -> bool:  # 自動のとき、待つあいだに入れ替えてよい時（夜の窓など）が過ぎたか
            return not manual and not self.may_swap(release, settings)[0]

        def next_night() -> bool:
            self.state = (f"新しい版 {tag} を用意しました（手が空かないうちに時間が過ぎたので、"
                          f"次の {window_text(settings['window'])} に入れ替えます）")
            self.log(f"更新: 手が空かないうちに入れ替えの時間が過ぎたので、{tag} は次の夜にします")
            return False

        while True:
            while self.long_busy():
                if too_late():
                    return next_night()
                self.sleep(IDLE_RETRY)
            outcome = "idle"
            try:
                self.pause()
                began = self.now()
                while self.busy():
                    if self.long_busy():
                        outcome = "long"
                    elif too_late():
                        outcome = "late"
                    elif self.now() - began >= limit:
                        outcome = "slow"
                    else:
                        self.sleep(DRAIN_POLL)
                        continue
                    break
            except BaseException:
                self.resume()
                raise
            if outcome == "idle":
                return True
            self.resume()
            if outcome == "long":
                self.log(f"更新: 学び直しが始まったので、列を動かし直して終わるのを待ちます（{tag}）")
                continue
            if outcome == "late":
                return next_night()
            if manual:
                self.state = (f"新しい版 {tag} を用意しました（今の仕事が {limit:.0f} 秒たっても終わらないので、"
                              "入れ替えませんでした。少したってから、もう一度「更新を確かめる」を押してください）")
            else:
                self.state = (f"新しい版 {tag} を用意しました（今の仕事が {limit:.0f} 秒たっても終わらないので、"
                              "次の見回りでもう一度試します）")
            self.log(f"更新: 今の仕事が {limit:.0f} 秒たっても終わらないので、列を動かし直しました"
                     f"（途中では止めません）。{tag} への入れ替えは次の見回りでもう一度試します")
            return False

    def leave_if_asked(self) -> bool:
        """s79 33-16: 手順（.cmd）から「区切りで終わって」と頼まれていたら、列を止めて今の区切りの終わりを待ち、印を置いて
        自分で終わる（15 秒ごとの見回りから呼ぶ。待つのは別の糸で）。頼まれていなければ False。
        止める: config.json の "exit_on_request": false（そのときは手順が上限まで待ってから止める。前と同じ）"""
        if getattr(self, "leaving", False):
            return True
        try:
            if (self.config() or {}).get("exit_on_request", True) is False:
                return False
        except Exception:  # noqa: BLE001
            pass
        if not take_exit_request(self.home):   # ファイルの時刻と比べるので、本物の時計で見る
            return False
        self.leaving = True
        threading.Thread(target=self.leave, name="leave", daemon=True).start()
        return True

    def leave(self) -> None:
        limit = float(self.settings().get("drain_seconds", DRAIN_SECONDS))
        self.log("手順から頼まれたので、今の区切りが終わったら終わります（待ちの列は残したまま。起動し直したあと続きから文字にします）")
        self.state = "手順から頼まれたので、今の区切りが終わったら終わります"
        try:
            self.pause()
            began = self.now()
            while self.busy() and self.now() - began < limit:
                self.sleep(DRAIN_POLL)
            drained = not self.busy()
        except Exception:  # noqa: BLE001 — 待てなくても、印を置いて終わる（手順が待っている）
            drained = False
        mark_planned(self.home, "asked")
        self.log("手順から頼まれたので、いったん終わります" if drained else
                 f"今の仕事が {limit:.0f} 秒たっても終わらないので、ここで終わります（手順から頼まれたため。印を置きました）")
        self.sleep(0.5)
        self.exit()

    def apply(self, staging: Path, release: dict, manual: bool = False) -> bool:
        """今の仕事（文字にしている最中の区切り・/transcribe）が終わるのを待ってから、.cmd に入れ替えを任せて終わる。
        s59: 自動のとき（manual でないとき）は夜の窓の中だけ。窓の外なら展開したまま待つ（False を返す）。
        待つあいだに窓が過ぎたら、次の夜にする。
        s76: 待ちの列が空くのは待たない。先に pause して今の仕事の終わりだけを待つ（make_idle）。"""
        settings = self.settings()
        self.ready_hours(release)  # s76: この番号を初めて用意できた時刻を置いておく（遅れている時の形が見る）
        if not manual:
            allowed, why = self.may_swap(release, settings)
            if not allowed:
                self.state = (f"新しい版 {release['tag']} を用意しました（入れ替えは日本時間の "
                              f"{window_text(settings['window'])} に行います）")
                self.log(f"更新: {release['tag']} は用意できました。{why}なので、入れ替えは日本時間の "
                         f"{window_text(settings['window'])} に行います")
                return False
            self.log(f"更新: {why}なので、今の仕事が終わったら {release['tag']} に入れ替えます"
                     "（待ちの列は残したまま。起動し直したあと続きから文字にします）")
        self.state = f"新しい版 {release['tag']} に入れ替える時を待っています"
        if not self.make_idle(release, settings, manual):
            return False
        # ここからは pause したまま（次の区切りを始めない・新しい /transcribe を断る）。うまくいかなければ resume する
        try:
            task = self.task if self.frozen and task_exists(self.task) else None
            log_file = self.home / "log.txt"
            script = self.install.parent / "LifeLogPC-update.cmd"
            health = None
            if settings["health"]:
                self.folder.mkdir(parents=True, exist_ok=True)
                health = {"port": self.port, "build": int(release["build"]), "seconds": settings["health_seconds"],
                          "state": self.folder, "failed": failed_dir(self.install), "image": EXE_NAME}
            text = update_script(os.getpid(), self.install, staging, backup_dir(self.install), task,
                                 self_command(), self.cwd if self.cwd.exists() else self.install, log_file,
                                 health=health)
            script.write_text(text, encoding="utf-8")
            launch(script, self.install.parent)
        except Exception:
            self.resume()
            raise
        self.state = f"{release['tag']} に入れ替えるため、終わります"
        self.log(f"更新: {release['tag']} に入れ替えるため、いったん終わります（手順: {script}、"
                 + (f"タスク {task} で起動し直します）" if task else "同じ引数で起動し直します）")
                 + (f"。起動したあと {health['seconds']} 秒まで答えるかを見て、答えなければ前の版に戻します" if health else ""))
        mark_planned(self.home, "update")  # s79 33-16
        self.sleep(0.5)
        self.exit()
        return True


def restart(home: Path, task: str | None, log: Callable[[str], None], exit: Callable[[], None] | None = None,
            folder: Path | None = None) -> str:
    """終わってから起動し直す .cmd を動かし、終わる。exe でタスクがあればタスクで、無ければ（Python なら）同じ引数で。"""
    task = task if getattr(sys, "frozen", False) and task_exists(task) else None
    folder = Path(folder) if folder else (Path(sys.executable).parent.parent if getattr(sys, "frozen", False)
                                          else Path(home) / "update")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / "LifeLogPC-restart.cmd"
        script.write_text(restart_script(os.getpid(), task, self_command(), Path.cwd(), Path(home) / "log.txt"),
                          encoding="utf-8")
    except OSError:
        folder = Path(home) / "update"
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / "LifeLogPC-restart.cmd"
        script.write_text(restart_script(os.getpid(), task, self_command(), Path.cwd(), Path(home) / "log.txt"),
                          encoding="utf-8")
    launch(script, folder)
    mark_planned(Path(home), "restart")  # s79 33-16
    how = f"タスク {task} で" if task else "同じ引数で"
    log(f"見守りの画面から再起動します（{how}起動し直します）")
    threading.Thread(target=lambda: (time.sleep(1.0), (exit or (lambda: os._exit(0)))()), daemon=True).start()
    return how
