"""2026-12-04（s52）: PLAUD の分け方で話し手を付け直す案を数える（s52speakers.py）を確かめる。本物の HOME・母艦は使わない。

    python pc/v52checks_speakers.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）

- 多数決: PLAUD の 1 人の組で、いちばん多い人に寄せる案（自分→他・無し→有り）
- 自分は録音ごとに 1 組: ほかの組の自分の行は、ほかの人か「新」へ。自分が 8 割以上の組は自分のまま
- 行が足りない組・割合の低い組は案を作らない
- 夜: 案のファイルと quality の "speaker_fix" に数だけ。文は書かない。"speaker_fix": false で止まる・PLAUD の無い日
"""

from __future__ import annotations

import datetime
import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import s52speakers  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    """だめなときだけ、数（文は入らない）を添える"""
    return _say(ok, text if ok or not detail else f"{text}（{detail[:300]}）")

DAY = "2026-12-01"
SECRET = "秘"   # 文の字が案のファイルに出ないことを見る（記録の行は全部この字で始める）
T0 = datetime.datetime(2026, 12, 1, 10, 0, 0)


def _texts(n: int) -> list[str]:
    rng = random.Random(52)
    return [SECRET + "".join(chr(0x4E10 + rng.randrange(6000)) for _ in range(18)) for _ in range(n)]


def _world(rows: list[tuple[str, str | None]]) -> tuple[Path, Path]:
    """rows: (PLAUD の話し手, 記録の speakerID) を 30 秒おきに。HOME と母艦を作る"""
    root = Path(tempfile.mkdtemp(prefix="v52-"))
    home, base = root / "home", root / "base"
    (home / "records").mkdir(parents=True)
    folder = base / "archive" / "plaud" / DAY[:4] / DAY[5:7]
    folder.mkdir(parents=True)
    texts = _texts(len(rows))
    md = [f"# {DAY} 10:00:00", "", "- source: plaud", f"- date: {DAY}", "- startTime: 10:00", ""]
    lines = []
    for i, ((spk, sid), text) in enumerate(zip(rows, texts)):
        sec = 5 + i * 30
        md += [f"{spk} {sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}", text]
        at = (T0 + datetime.timedelta(seconds=sec)).astimezone(datetime.timezone.utc)
        line = {"time": at.isoformat().replace("+00:00", "Z"), "text": text, "audio": f"a{i // 10}.m4a", "offset": i}
        if sid:
            line["speakerID"] = sid
        lines.append(line)
    (folder / f"{DAY[8:10]}_test.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (home / "records" / f"{DAY}.json").write_text(json.dumps({"conversations": [{"lines": lines}]}, ensure_ascii=False),
                                                  encoding="utf-8")
    return home, base


def check_majority() -> int:
    failed = 0
    rows = [("話者1", "me")] * 5 + [("話者2", "p1")] * 3 + [("話者2", "me"), ("話者2", None)] + [("話者3", "p2")] * 2
    home, base = _world(rows)
    stats, props = s52speakers.day_fix(home, base, DAY)
    failed += say(stats["recordings"] == 1 and stats["paired"] == len(rows), "PLAUD と記録の行が全部組になる",
                  f"{stats}")
    failed += say(stats["me_to_other"] == 1 and stats["none_to"] == 1, "PLAUD の 1 人の組で多数の人へ寄せる（自分→他・無し→有り）",
                  f"{stats}")
    failed += say(not any(p["plaud"] == "話者3" for p in props), "行が足りない組（2 行）は案を作らない", f"{props}")
    failed += say(not any(p["plaud"] == "話者1" for p in props), "自分の組は変えない", f"{props}")
    failed += say(all(set(p) == {"audio", "offset", "from", "to", "recording", "plaud"} for p in props),
                  "案は行の鍵と id だけ（文を持たない）", f"{props[:1]}")
    return failed


def check_self_unique() -> int:
    failed = 0
    rows = ([("話者1", "me")] * 6
            + [("話者2", "me")] * 3 + [("話者2", "p5")]                     # 自分 75%・ほかは 1 行 → 新
            + [("話者3", "me")] * 2 + [("話者3", "p7")] * 2 + [("話者3", "p8")]  # 自分を数えず p7 が 2/3 → p7
            + [("話者4", "me")] * 5)                                       # 自分 100% → PLAUD が本人を割った＝自分のまま
    home, base = _world(rows)
    stats, props = s52speakers.day_fix(home, base, DAY)
    to = {p["plaud"]: p["to"] for p in props}
    failed += say(to.get("話者2") == s52speakers.NEW and stats["me_to_new"] == 3 and stats["other_to_new"] == 1,
                  "自分の組以外で、ほかの人が足りなければ「新」にする", f"{stats} {to}")
    failed += say(to.get("話者3") == "p7" and stats["me_to_other"] == 2 and stats["other_to_other"] == 1,
                  "自分の組以外では自分の行を数えずに決める（多数決で自分を追認しない）", f"{stats} {to}")
    failed += say("話者4" not in to and stats["other_to_me"] == 0, "自分が 8 割以上の組は自分のまま", f"{stats} {to}")
    return failed


def check_nightly() -> int:
    failed = 0
    rows = [("話者1", "me")] * 4 + [("話者2", "p1")] * 3 + [("話者2", "me")]
    home, base = _world(rows)
    today = datetime.date(2026, 12, 2)
    written = {}

    def update_day(h, day, values):
        written.setdefault(day, {}).update(values)

    got = s52speakers.nightly(home, base, today, update_day, {})
    path = home / s52speakers.FOLDER / f"{DAY}.json"
    failed += say(DAY in got and path.exists() and written.get(DAY, {}).get("speaker_fix", {}).get("change") == 1,
                  "夜: 昨日の案をファイルと quality に置く", f"{got} {written}")
    body = path.read_text(encoding="utf-8") if path.exists() else ""
    failed += say(SECRET not in body and "me" in body, "案のファイルに文の字を書かない", body[:120])
    failed += say(set(got) == {DAY}, "PLAUD の無い 2〜3 日前は書かない", f"{sorted(got)}")
    failed += say(s52speakers.nightly(home, base, today, update_day, {"speaker_fix": False}) == {},
                  "\"speaker_fix\": false で止まる")
    failed += say("組" in s52speakers.summary(got) and SECRET not in s52speakers.summary(got), "記録の 1 行は数だけ",
                  s52speakers.summary(got))
    empty_home, empty_base = Path(tempfile.mkdtemp(prefix="v52e-")), Path(tempfile.mkdtemp(prefix="v52b-"))
    got = s52speakers.nightly(empty_home, empty_base, today, update_day, {})
    failed += say(set(got) == {"2026-12-01"} and got["2026-12-01"]["recordings"] == 0
                  and not (empty_home / s52speakers.FOLDER).exists(), "PLAUD が無い日は数 0 だけ（ファイルは作らない）", f"{got}")
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_majority, check_self_unique, check_nightly):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    print(f"v52checks_speakers: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
