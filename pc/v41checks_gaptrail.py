"""2026-11-29（s41）: 時計の抜けの原因の記録（s41gaptrail.py）を確かめる。

    python pc/v41checks_gaptrail.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）

本物の HOME は使わない（一時フォルダ）。
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import diag  # noqa: E402
import s41gaptrail  # noqa: E402
from v6checks import say  # noqa: E402

DEVICE = "TEST-DEVICE-0001"


def _record(state: dict) -> dict:
    """iPhone と同じく 1 段目に平らにして（watchS41Stops・s41PhoneDelay…）、diag.clean を通す"""
    flat = {}
    for head, part in state.items():
        if isinstance(part, dict) and head in ("watchS41", "s41Phone"):
            for key, value in part.items():
                flat[head + key[0].upper() + key[1:]] = value
        else:
            flat[head] = part
    return diag.clean({"deviceID": DEVICE, "state": flat})


def check_merge() -> int:
    failed = 0
    home = Path(tempfile.mkdtemp(prefix="v41-"))
    now = time.mktime((2026, 11, 29, 15, 0, 0, 0, 0, -1))
    t = now - 3600
    first = _record({"watchS41": {"stops": [{"s": t, "c": "stall:mic"}], "drops": [[t, t + 45, "silent"]],
                                   "rests": [[t + 100, t + 400]], "unsent": [[t + 500, t + 800]], "unsentN": 5,
                                   "phases": [[t, "b", 1, 1, 0]]},
                     "s41Phone": {"delay": {"n": 10, "med": 30, "max": 900, "late": 1}, "empty": [[t + 50, t + 95]], "emptyN": 1}})
    path = s41gaptrail.note(home, first, now)
    failed += say(path is not None and path.name == "2026-11-29.json", "s41: その日のファイルに書く")
    data = json.loads(path.read_text(encoding="utf-8"))
    failed += say(data["stops"] == [{"s": round(t), "c": "stall:mic"}], "s41: 止まりを残す（まだ戻っていない）")
    # 2 回目: 止まりが閉じ、届いていない区間が減り、捨てた区間が増えた
    second = _record({"watchS41": {"stops": [{"s": t, "e": t + 600, "c": "stall:mic"}],
                                    "drops": [[t + 900, t + 945, "novoice"]], "unsent": [], "unsentN": 0,
                                    "phases": [[t, "b", 1, 1, 0], [t + 30, "a", 1, -1, 0]]},
                      "s41Phone": {"delay": {"n": 20, "med": 40, "max": 900, "late": 1}}})
    s41gaptrail.note(home, second, now + 60)
    data = json.loads(path.read_text(encoding="utf-8"))
    failed += say(data["stops"] == [{"s": round(t), "c": "stall:mic", "e": round(t + 600)}], "s41: 戻った時刻があるほうを残す")
    failed += say(len(data["drops"]) == 2 and data["rests"] == [[round(t + 100), round(t + 400)]],
                  "s41: 捨てた区間・休みは重ねる")
    failed += say(data["unsent"] == [] and data["unsentN"] == 0, "s41: 届いていない区間はいちばん新しいもの")
    failed += say(data["phases"] == [[round(t), "b", 1, 1, 0], [round(t + 30), "a", 1, -1, 0]],
                  "s41: 前面・裏の変化は重ねる（同じものは 1 つ）")
    failed += say(data["delay"]["n"] == 20 and data["empty"] == [[round(t + 50), round(t + 95)]], "s41: 遅れは新しいもの・文字 0 は重ねる")
    # 何も無い様子では書かない
    failed += say(s41gaptrail.note(home, _record({"queue": 1}), now) is None, "s41: 記録が無ければ書かない")
    # 古い日は消す
    old = home / "diag" / "gaptrail" / DEVICE / "2026-09-01.json"
    old.write_text("{}", encoding="utf-8")
    removed = s41gaptrail.prune(home, now)
    failed += say(removed == 1 and not old.exists() and path.exists(), "s41: 60 日より前の日のファイルを消す")
    return failed


def check_bad_input() -> int:
    home = Path(tempfile.mkdtemp(prefix="v41b-"))
    rec = _record({"watchS41": {"stops": [{"s": "x"}, 5, {"s": 1, "c": 2}], "drops": [[1], ["a", 2], [1, 2, 3]]}})
    path = s41gaptrail.note(home, rec, time.time())
    data = json.loads(path.read_text(encoding="utf-8"))
    return say(data["stops"] == [] and data["drops"] == [[1, 2]], "s41: 形の違うものは読み飛ばす")


CHECKS = [check_merge, check_bad_input]


def run_all() -> int:
    failed = 0
    for check in CHECKS:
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
    sys.exit(1 if main() else 0)
