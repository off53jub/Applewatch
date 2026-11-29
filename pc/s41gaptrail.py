"""2026-11-29（s41）: 時計の抜けの原因の記録を、日ごとのファイルに残す（docs/s41-watch-gap-trail.md）。

iPhone の実機の様子（POST /diag）の state の 1 段目に、時計の分（watchS41Stops・watchS41Drops・watchS41Rests・
watchS41Unsent・watchS41UnsentN）と iPhone の分（s41PhoneDelay・s41PhoneEmpty・s41PhoneEmptyN）が載る
（diag.clean は入れ子を 3 段までしか残さないので平らにしてある）。受け取るたびに、その日のファイルへ重ねて残す。

    HOME/diag/gaptrail/<端末>/<日>.json
    {"day", "stops": [{"s","e"?,"c","u"?}], "drops": [[s,e,kind]], "rests": [[s,e]],
     "empty": [[s,e]], "phases": [[t,段階,録音中,暗いまま,守り中]], "unsent": [[s,e]]（最後に受け取った分）, "unsentN", "delay"（最後に受け取った分）, "updatedAt"}

- 止まり・捨てた区間・休み・文字 0 は、その日のあいだに届いたものを全部合わせる（同じものは 1 つに）。
- 届いていない区間と遅れは、いちばん新しい様子のもの（時計の中で減っていくので重ねない）。
- 時刻と数だけ（会話の中身は無い）。母艦の分析が「抜けた分」に時刻で結ぶ。
- 60 日より前のファイルは消す（diag と同じ）。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

KEEP_DAYS = 60
SPAN_MAX = 500
STOP_MAX = 200


def _num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _spans(value) -> list[list]:
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, list) or len(item) < 2:
            continue
        s, e = _num(item[0]), _num(item[1])
        if s is None or e is None:
            continue
        row = [round(s), round(max(s, e))]
        if len(item) >= 3 and isinstance(item[2], str):
            row.append(item[2][:20])
        out.append(row)
    return out


def _stops(value) -> list[dict]:
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        s = _num(item.get("s"))
        cause = item.get("c")
        if s is None or not isinstance(cause, str):
            continue
        row = {"s": round(s), "c": cause[:40]}
        e = _num(item.get("e"))
        if e is not None:
            row["e"] = round(max(s, e))
        if item.get("u") is True:
            row["u"] = True
        out.append(row)
    return out


def _phases(value) -> list[list]:
    """[時刻, 段階, 録音中, 暗いまま, 守り中]（s41 の 4。アプリが前面に出た・裏に回った）"""
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, list) or len(item) < 5:
            continue
        t = _num(item[0])
        if t is None or not isinstance(item[1], str):
            continue
        flags = [int(_num(v)) if _num(v) is not None else -1 for v in item[2:5]]
        out.append([round(t), item[1][:8]] + flags)
    return out


def _union_phases(old: list, new: list, limit: int = 300) -> list:
    seen = {(row[0], row[1]): row for row in old + new}
    return sorted(seen.values(), key=lambda r: r[0])[-limit:]


def _union_spans(old: list, new: list, limit: int = SPAN_MAX) -> list:
    seen = {}
    for row in old + new:
        key = (row[0], row[2] if len(row) >= 3 else None)
        # 同じ始まりなら、長いほう（あとで伸びた）を残す
        if key not in seen or row[1] > seen[key][1]:
            seen[key] = row
    rows = sorted(seen.values(), key=lambda r: (r[0], r[1]))
    return rows[-limit:]


def _union_stops(old: list, new: list, limit: int = STOP_MAX) -> list:
    seen = {}
    for row in old + new:
        key = (row["s"], row["c"])
        # 戻った時刻があるほう（あとで閉じた）を残す
        if key not in seen or ("e" in row and "e" not in seen[key]):
            seen[key] = row
    rows = sorted(seen.values(), key=lambda r: r["s"])
    return rows[-limit:]


def extract(state: dict) -> tuple[dict, dict]:
    """diag の state から、時計の分と iPhone の分を取り出す（無ければ空）"""
    if not isinstance(state, dict):
        return {}, {}
    # iPhone は入れ子を浅くするため 1 段目に平らに置く（watchS41Stops・s41PhoneDelay…）。頭を外して小文字に戻す
    def pick(prefix: str) -> dict:
        out = {}
        for key, value in state.items():
            if isinstance(key, str) and key.startswith(prefix) and len(key) > len(prefix):
                rest = key[len(prefix):]
                out[rest[0].lower() + rest[1:]] = value
        return out

    return pick("watchS41"), pick("s41Phone")


def note(home: Path, record: dict, now: float | None = None) -> Path | None:
    """受け取った様子（diag.clean のあと）を、その日のファイルに重ねる。何も無ければ書かずに None"""
    watch, phone = extract(record.get("state") if isinstance(record, dict) else None)
    if not watch and not phone:
        return None
    device = record.get("deviceID")
    if not isinstance(device, str) or not device:
        return None
    now = time.time() if now is None else now
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    folder = Path(home) / "diag" / "gaptrail" / device
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if not isinstance(old, dict):
        old = {}
    out = {"day": day}
    out["stops"] = _union_stops(_stops(old.get("stops")), _stops(watch.get("stops")))
    out["drops"] = _union_spans(_spans(old.get("drops")), _spans(watch.get("drops")))
    out["rests"] = _union_spans(_spans(old.get("rests")), _spans(watch.get("rests")))
    out["empty"] = _union_spans(_spans(old.get("empty")), _spans(phone.get("empty")))
    out["phases"] = _union_phases(_phases(old.get("phases")), _phases(watch.get("phases")))
    if "unsent" in watch or "unsentN" in watch:
        out["unsent"] = _spans(watch.get("unsent"))
        n = _num(watch.get("unsentN"))
        out["unsentN"] = int(n) if n is not None else len(out["unsent"])
    else:
        out["unsent"] = _spans(old.get("unsent"))
        out["unsentN"] = old.get("unsentN") if isinstance(old.get("unsentN"), int) else 0
    delay = phone.get("delay") if isinstance(phone.get("delay"), dict) else old.get("delay")
    if isinstance(delay, dict):
        out["delay"] = {k: delay[k] for k in ("n", "med", "max", "late") if _num(delay.get(k)) is not None}
    out["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


def prune(home: Path, now: float | None = None) -> int:
    """60 日より前の日のファイルを消す（消した数）"""
    now = time.time() if now is None else now
    limit = time.strftime("%Y-%m-%d", time.localtime(now - KEEP_DAYS * 86400))
    root = Path(home) / "diag" / "gaptrail"
    removed = 0
    if not root.is_dir():
        return 0
    for path in root.glob("*/*.json"):
        if path.stem < limit:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    return removed
