"""LifeLog PC: s61（2026-12-05）外出中に家の iPad が拾った行に、夜に印を付ける（案 3・0 円・言語モデルなし）。

なぜ
----
一人暮らしの家に置いた iPad が 24 時間録っていると、本人が出かけているあいだもテレビ・物音のかけらを拾う。
それが iPhone の同期で記録に混ざり、まとめ・人物N に入っていた（12/4 は駅にいたあいだに「たぶん自宅」の会話が 131 行）。
アプリは新しい版から、外出中は iPad の録音を止め（案 1）、届いた iPad の行にも印を付ける（案 2）。
ここは、もう記録に入っている前の分（直近 BACK_DAYS 日）に、同じ印を夜に付ける分。

決まり（数はすべて仮。PR の本文に直近 7 日の数）
- 外出のあいだ: 母艦の滞在（state/stays_labeled.json。アプリの位置の書き出しから母艦が作る）で、
  名前に「自宅」が入る滞在を「家」、ほかを「外」とする。家の滞在が終わってから次の家の滞在が始まるまでに
  外の滞在が 1 つでもあれば、そのあいだを外出とする。滞在の切れ目が MAX_HOLE_S より長く空いたら、そこで外出を切る
  （分からない時間に印を付けない）。記録の会話の「場所」は使わない（iPad の会話はいつも「たぶん自宅」で、外出の手がかりにならない）。
- 印を付ける幅: 外出が始まってから LEAD_S のあと・終わる TAIL_S 前まで（出がけ・帰りぎわの声は残す）。
- iPad の行: 行の音声の名前が、同期フォルダの iPad の音声の一覧（audio-<iPad の印>.json）にあり、ほかの端末の一覧に無いもの。
  時計（-w）・取り込み（-i）の音声は除く。端末が iPad かは同期フォルダの「アプリの状態（<印>）.json」の kind で見る。
  行の device 欄（s39）は使わない（iPad が家の PC に直接送っていないと、iPad の行も iPhone の印で届くため）。
  人物N の番号（100000 から）も使わない（名前の無い人だけの決まりで、iPhone の人物N とも重なる）。
- 付ける行: まだ放送の印の無い行（自分・名前のある人の行も。本人はそこにいなかった）。1 日 MAX_MARKS を越えたら出さない。
- GET /media-marks（s58sound.merged_feed）に種類 KIND・source "ipad_away" で足す。アプリは S53MediaBook の道で付ける（戻せる・音声は消さない）。
- 置き場所は HOME/s61away/<日>.json（印・数だけ。文・名前は書かない）。記録・滞在・音声の一覧が変わらなければ前の答えを使う。
- 止めるのは config.json の "s61_ipad_away": false（書かなければオン）。同期フォルダは "sync_folder" で変えられる
  （無ければドライブ文字を順に「マイドライブ/LifeLog/同期」を探す）。iPad の印を "s61_pad_devices": ["..."] で足せる。

    python pc/s61away.py measure [日数]   （数だけを出す。何も書かない）
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

SWITCH = "s61_ipad_away"
KIND = "家の iPad（外出中）"
SOURCE = "ipad_away"
BACK_DAYS = 14               # 仮: 見る日数（今日を入れて）
LEAD_S = 600.0               # 仮: 出てからこれだけは付けない
TAIL_S = 300.0               # 仮: 戻るこれだけ前からは付けない
MAX_HOLE_S = 3 * 3600.0      # 仮: 滞在の切れ目がこれより長ければ、外出をそこで切る
MAX_MARKS = 3000             # s53 と同じ。多すぎる答えは怪しいので出さない
HOME_WORD = "自宅"
FOLDER = "s61away"
STAYS_FILE = Path("state") / "stays_labeled.json"
SYNC_DIR = Path("マイドライブ") / "LifeLog" / "同期"
DEVICE = re.compile(r"[0-9a-z]{8}")
STATUS = re.compile(r"アプリの状態（([0-9a-z]{8})）\.json")
AUDIO = re.compile(r"audio-([0-9a-z]{8})\.json")
JST = datetime.timezone(datetime.timedelta(hours=9))


def on(config: dict | None) -> bool:
    return (config or {}).get(SWITCH) is not False


def folder(home: Path) -> Path:
    return Path(home) / FOLDER


def _read(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _write(path: Path, body) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)


def _stamp(path: Path) -> list:
    try:
        st = Path(path).stat()
        return [st.st_mtime_ns, st.st_size]
    except OSError:
        return [None, None]


# MARK: - 同期フォルダ（iPad の音声の名前）


def sync_folder(config: dict | None) -> Path | None:
    value = str((config or {}).get("sync_folder") or "").strip()
    if value:
        path = Path(value)
        return path if path.is_dir() else None
    for letter in "GHIJKLMNOPQRSTUVWXYZDEF":
        path = Path(f"{letter}:\\") / SYNC_DIR
        try:
            if path.is_dir():
                return path
        except OSError:
            continue
    return None


def device_kinds(sync: Path, config: dict | None = None) -> dict[str, str]:
    """{端末の印: "pad" | "phone"}。「アプリの状態（印）.json」の kind（iPad・iPhone）と config の s61_pad_devices"""
    out: dict[str, str] = {}
    try:
        names = [p for p in Path(sync).iterdir() if STATUS.fullmatch(p.name)]
    except OSError:
        names = []
    for p in names:
        body = _read(p, {})
        device = STATUS.fullmatch(p.name).group(1)
        kind = body.get("kind") if isinstance(body, dict) else None
        if kind == "iPad":
            out[device] = "pad"
        elif kind == "iPhone":
            out[device] = "phone"
    for device in (config or {}).get("s61_pad_devices") or []:
        if isinstance(device, str) and DEVICE.fullmatch(device):
            out[device] = "pad"
    return out


def audio_names(sync: Path, kinds: dict[str, str]) -> tuple[set[str], set[str], list]:
    """(iPad の音声の名前, ほかの端末の音声の名前, 読んだファイルの印)。種類の分からない端末は「ほか」"""
    pad: set[str] = set()
    other: set[str] = set()
    stamps = []
    try:
        files = sorted(p for p in Path(sync).iterdir() if AUDIO.fullmatch(p.name))
    except OSError:
        files = []
    for p in files:
        body = _read(p, {})
        if not isinstance(body, dict):
            continue
        names = {k for k in body if isinstance(k, str)}
        (pad if kinds.get(AUDIO.fullmatch(p.name).group(1)) == "pad" else other).update(names)
        stamps.append([p.name] + _stamp(p))
    return pad, other, stamps


def is_pad_audio(name, pad: set[str], other: set[str]) -> bool:
    if not isinstance(name, str) or not name or name.endswith("-w.m4a") or name.endswith("-i.m4a"):
        return False
    return name in pad and name not in other


# MARK: - 外出のあいだ（母艦の滞在）


def _clock(day: str, hm) -> float | None:
    """「日」と「HH:MM」→ 1970 年からの秒（日本時間）。24:00 も読む"""
    if not isinstance(hm, str) or not re.fullmatch(r"\d{1,2}:\d{2}", hm):
        return None
    try:
        base = datetime.datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=JST)
    except ValueError:
        return None
    h, m = (int(x) for x in hm.split(":"))
    if h > 24 or m > 59:
        return None
    return base.timestamp() + h * 3600 + m * 60


def stays_list(days: dict) -> list[tuple[float, float, bool]]:
    """母艦の滞在 {日: {"stays": [{s, e, label}]}} → [(始まり, 終わり, 家か)]（始まりの順）"""
    out = []
    for day, entry in (days or {}).items():
        if not isinstance(entry, dict):
            continue
        for s in entry.get("stays") or []:
            if not isinstance(s, dict):
                continue
            a, b = _clock(day, s.get("s")), _clock(day, s.get("e"))
            if a is None:
                continue
            if b is None:
                b = a
            if b < a:
                b += 86400  # 「19:37〜00:00」は日をまたぐ
            out.append((a, b, HOME_WORD in str(s.get("label") or "")))
    out.sort()
    return out


def away_spans(stays: list[tuple[float, float, bool]], max_hole: float = MAX_HOLE_S) -> list[tuple[float, float]]:
    """外出のあいだ [(始まり, 終わり)]。家の滞在の終わり〜次の家の滞在の始まりで、あいだに外の滞在があるもの。
    滞在の切れ目が max_hole より長ければ、そこで切る（分からない時間を外出にしない）"""
    out: list[tuple[float, float]] = []
    start: float | None = None
    last_end: float | None = None
    for a, b, home in stays:
        if home:
            if start is not None:
                end = a if last_end is not None and a - last_end <= max_hole else last_end
                if end is not None and end > start:
                    out.append((start, end))
                start = None
        elif start is None:
            start = last_end if last_end is not None and a - last_end <= max_hole else a
        elif last_end is not None and a - last_end > max_hole:
            if last_end > start:
                out.append((start, last_end))
            start = a
        last_end = b if last_end is None else max(last_end, b)
    if start is not None and last_end is not None and last_end > start:
        out.append((start, last_end))  # まだ帰っていない（滞在の分かる所まで）
    return out


def windows(spans: list[tuple[float, float]], lead: float = LEAD_S, tail: float = TAIL_S) -> list[tuple[float, float]]:
    return [(a + lead, b - tail) for a, b in spans if b - tail > a + lead]


# MARK: - 印を付ける


def _when(text) -> float | None:
    if not isinstance(text, str):
        return None
    try:
        t = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=JST)
    return t.timestamp()


def _inside(t: float, wins: list[tuple[float, float]]) -> bool:
    return any(a <= t <= b for a, b in wins)


def marks_for_day(data: dict, wins: list[tuple[float, float]], pad: set[str], other: set[str]) -> dict:
    """{"marks": [{"time", "kind"}], "counts": {...}}（数だけ。文・名前は入れない）"""
    counts = {"lines": 0, "pad_lines": 0, "away_lines": 0, "marked": 0, "conversations": 0, "already_media": 0,
              "watch_or_phone_in_away": 0, "both_names": 0}
    marks = []
    for conv in (data or {}).get("conversations") or []:
        if not isinstance(conv, dict):
            continue
        hit = False
        for line in conv.get("lines") or []:
            if not isinstance(line, dict):
                continue
            counts["lines"] += 1
            t = _when(line.get("time"))
            audio = line.get("audio")
            mine = is_pad_audio(audio, pad, other)
            counts["pad_lines"] += mine
            if t is None or not _inside(t, wins):
                continue
            counts["away_lines"] += 1
            if not mine:
                if isinstance(audio, str) and audio in pad and audio in other:
                    counts["both_names"] += 1
                elif isinstance(audio, str) and audio in other:
                    counts["watch_or_phone_in_away"] += 1
                continue
            if line.get("media"):
                counts["already_media"] += 1
                continue
            marks.append({"time": line["time"], "kind": KIND})
            hit = True
        counts["conversations"] += hit
    counts["marked"] = len(marks)
    if len(marks) > MAX_MARKS:
        return {"marks": [], "counts": dict(counts, marked=0, too_many=len(marks))}
    return {"marks": marks, "counts": counts}


def nightly(home: Path, base: Path | None, today: datetime.date, config: dict | None, update_day=None,
            back_days: int = BACK_DAYS) -> dict:
    """夜の 1 段: 直近 back_days 日の記録に印を探し、HOME/s61away/<日>.json に置く。{日: 数}（変わらない日は前の答え）"""
    if not on(config):
        return {"status": "off"}
    sync = sync_folder(config)
    if sync is None:
        return {"status": "no_sync"}
    kinds = device_kinds(sync, config)
    if "pad" not in kinds.values():
        return {"status": "no_pad"}
    pad, other, audio_stamps = audio_names(sync, kinds)
    stays_path = Path(base) / STAYS_FILE if base is not None else None
    stays_body = _read(stays_path, {}) if stays_path is not None else {}
    days_body = stays_body.get("days") if isinstance(stays_body, dict) else None
    if not isinstance(days_body, dict) or not days_body:
        return {"status": "no_stays"}
    wins = windows(away_spans(stays_list(days_body)))
    common = {"stays": _stamp(stays_path), "audio": audio_stamps, "kinds": sorted(kinds.items()),
              "rule": [LEAD_S, TAIL_S, MAX_HOLE_S]}
    done: dict = {}
    for k in range(back_days):
        day = (today - datetime.timedelta(days=k)).isoformat()
        record = Path(home) / "records" / f"{day}.json"
        if not record.is_file():
            continue
        sig = dict(common, record=_stamp(record))
        out_path = folder(home) / f"{day}.json"
        prev = _read(out_path, {}) or {}
        if isinstance(prev, dict) and prev.get("sig") == json.loads(json.dumps(sig)):
            done[day] = dict(prev.get("counts") or {}, same=True)
            continue
        got = marks_for_day(_read(record, {}) or {}, wins, pad, other)
        _write(out_path, {"day": day, "status": "ok", "marks": got["marks"], "counts": got["counts"], "sig": sig,
                          "at": datetime.datetime.now(JST).isoformat(timespec="seconds")})
        done[day] = got["counts"]
        if update_day is not None:
            try:
                update_day(home, day, {"s61_ipad_away": {k2: got["counts"][k2] for k2 in ("marked", "conversations")}})
            except OSError:
                pass
    _prune(home, today, back_days)
    return {"status": "ok", "days": done, "spans": len(wins)}


def _prune(home: Path, today: datetime.date, back_days: int) -> None:
    limit = (today - datetime.timedelta(days=back_days + 2)).isoformat()
    for p in folder(home).glob("????-??-??.json"):
        if p.stem < limit:
            try:
                p.unlink()
            except OSError:
                pass


def items(home: Path | None, today: datetime.date | None = None) -> list[dict]:
    """GET /media-marks に足す印 [{"id", "day", "line_time", "kind", "source"}]（id は s53 と同じ「日|行の時刻」）"""
    if home is None:
        return []
    today = today or datetime.datetime.now(JST).date()
    limit = (today - datetime.timedelta(days=BACK_DAYS)).isoformat()
    out = []
    for p in sorted(folder(home).glob("????-??-??.json")):
        if p.stem < limit:
            continue
        body = _read(p, {}) or {}
        if not isinstance(body, dict) or body.get("status") != "ok":
            continue
        for m in body.get("marks") or []:
            if isinstance(m, dict) and isinstance(m.get("time"), str):
                out.append({"id": f"{p.stem}|{m['time']}", "day": p.stem, "line_time": m["time"], "kind": KIND,
                            "source": SOURCE})
    return out


def summary(got: dict) -> str:
    if not got or got.get("status") != "ok":
        return f"s61 家の iPad の外出中の行: {(got or {}).get('status', '見る日なし')}"
    days = got.get("days") or {}
    marked = sum(int(v.get("marked") or 0) for v in days.values())
    convs = sum(int(v.get("conversations") or 0) for v in days.values())
    return f"s61 家の iPad の外出中の行: {len(days)} 日・印 {marked} 行（{convs} 会話）・外出 {got.get('spans', 0)} 回"


def measure(home: Path, base: Path, config: dict, today: datetime.date, back_days: int) -> dict:
    """数だけを出す（何も書かない）"""
    sync = sync_folder(config)
    if sync is None:
        return {"status": "no_sync"}
    kinds = device_kinds(sync, config)
    pad, other, _ = audio_names(sync, kinds)
    days_body = (_read(Path(base) / STAYS_FILE, {}) or {}).get("days") or {}
    wins = windows(away_spans(stays_list(days_body)))
    out = {"pads": sum(1 for v in kinds.values() if v == "pad"), "spans": len(wins), "days": {}}
    for k in range(back_days):
        day = (today - datetime.timedelta(days=k)).isoformat()
        record = Path(home) / "records" / f"{day}.json"
        if record.is_file():
            out["days"][day] = marks_for_day(_read(record, {}) or {}, wins, pad, other)["counts"]
    return out


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "measure":
        sys.stdout.reconfigure(encoding="utf-8")
        n = int(sys.argv[2]) if len(sys.argv) >= 3 else 7
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "LifeLogPC"
        cfg = _read(local / "config.json", {}) or {}
        mother = Path(str(cfg.get("lifelog_home") or "D:\\Lifelog"))
        day0 = datetime.datetime.now(JST).date() - datetime.timedelta(days=1)
        print(json.dumps(measure(local, mother, cfg, day0, n), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
