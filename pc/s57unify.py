"""LifeLog PC: s57（2026-12-05）B7 PLAUD の聞き分けで、1 つの録音の中の人物N をそろえる（本番の夜の段）。

なぜ作ったか
------------
アプリは同じ 1 人を何人もの「人物N」に割る（12/2〜12/4 は 1 日 111〜115 種類。そのうち 4 割近くは 2 行以下）。
s52（s52speakers.py）で PLAUD の話し手の分け方と記録の行を時刻と文字で組にできることが分かったので、
「PLAUD が 1 人と言っている所の、名前の無い人物N」を 1 つにそろえる。数えるだけだった s52 の本番版。

決まり（どれも仮。行の組み方は s52speakers.pair と同じ）
- そろえるのは **1 つの PLAUD の録音の中だけ**。日をまたいでつながない。録音の時間の外の行は変えない。
- そろえるのは **名前の無い人物N どうしだけ**。自分（me）・名前のある人の行は変えない・そちらへも寄せない。
- PLAUD の話し手の組 g で:
  - 名前の付いた行のうち、自分と名前のある人の行が SELF_NAMED_MAX 未満（ほとんどが人物N の組）。
  - いちばん多い人物N（寄せ先 A）が g に MIN_LINES 行以上、その録音の A の組になった行の HOME_SHARE 以上が g。
  - ほかの人物N（B）は、その録音で組になった行が FROM_MIN 行以上、その LABEL_SHARE 以上が g のときだけ A に寄せる。
  - 寄せ先は寄せ元にならない（つなぎで遠くへ行かない）。1 つの人物N は 1 つの録音で 1 か所にだけ寄せる。
- 寄せる行は、その録音の時間の中の B の行のうち、組にならなかった行と g に組になった行（ほかの組になった行は変えない）。
- 名前の候補（speaker_guess）: g の中で名前のある人 X が NAME_MIN 行以上・NAME_SHARE 以上なら、g に寄っている人物N に
  「たぶん X」の候補を置く（via "app_name"）。PLAUD の話し手の名前が人物の対応表（家族・友人・仕事）の人と合うときも同じ
  （via "plaud_name"）。**候補を置くだけで名前は変えない**。表に出すのは s57partner が 2 つ以上の出どころの一致を見たときだけ。

どこに効くか（アプリの記録は書き換えない）
- 家の PC の HOME/speaker-unify/<日>.json に「行の鍵（time・audio・offset）→ 寄せ元・寄せ先」を置く。
  読む側は apply()（行の今の話し手が寄せ元のままのときだけ寄せる＝その後に本人が名前を付けた行は変えない）。
  使っているのは s52companion（Opus に見せる S の数が減る）と s57partner（相手の名前の候補）。
  母艦も同じファイルを読める（行には "speakerUnifiedFrom" を付けて、元の人物N が分かるようにする）。
- アプリの記録の行を GET /edits で書き換えることはしない（直しは 1 行ごとに声も覚えさせるので、外れたときに戻せない）。

戻し方
- config.json の "speaker_unify": false で夜の段も apply() も止まる（ファイルが残っていても読まない）。
- python pc/s57unify.py undo [--day YYYY-MM-DD] で HOME/speaker-unify/undone/<時刻>/ にファイルを移す（消さない）。
- 数は quality-daily.json の "speaker_unify"（数だけ）。log.txt にも数だけ。文・名前は出さない。
"""

from __future__ import annotations

import argparse
import copy
import datetime
import json
import os
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

import judgecheck
import s52speakers

FOLDER = "speaker-unify"
VERSION = 1
BACK_DAYS = 3            # PLAUD は遅れて届くので、何日前まで作り直すか（s52 と同じ）
MIN_LINES = 3            # 仮: 寄せ先が g に組になった行の数の下限
HOME_SHARE = 0.6         # 仮: 寄せ先のその録音の組の行のうち g の割合の下限（PLAUD が 1 人を 2 つに割った所には寄せない）
FROM_MIN = 1             # 仮: 寄せ元の組になった行の数の下限（2 行以下の人物N が 4 割近いので 1 から）
LABEL_SHARE = 0.75       # 仮: 寄せ元の組の行のうち g の割合の下限
SELF_NAMED_MAX = 0.3     # 仮: g の名前の付いた行のうち、自分・名前のある人の割合の上限
NAME_MIN = 3             # 仮: 名前の候補の、名前のある人の行の下限
NAME_SHARE = 0.6         # 仮: 名前の候補の、名前のある人の割合の下限
NAME_FROM_MIN = 2        # 仮: 名前の候補を置く人物N の、g に組になった行の下限
SELF = s52speakers.SELF
UNNAMED = re.compile(r"人物(\d+)")
GENERIC = re.compile(r"(speaker|話者|スピーカー|発言者)\s*\d+", re.I)
CONFIG_KEY = "speaker_unify"
JST = datetime.timezone(datetime.timedelta(hours=9))


def enabled(config: dict | None) -> bool:
    return (config or {}).get(CONFIG_KEY) is not False


def unnamed(name) -> bool:
    return isinstance(name, str) and UNNAMED.fullmatch(name) is not None


# MARK: 材料

def load_lines(home: Path, day: str) -> list[dict]:
    """その日の行: s52speakers.pair に渡せる形＋{"time", "audio", "offset", "id", "name"}（文は比べるためだけ）"""
    try:
        data = json.loads((Path(home) / "records" / f"{day}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out, seen = [], set()
    for conv in (data.get("conversations") or []) if isinstance(data, dict) else []:
        if not isinstance(conv, dict):
            continue
        for line in conv.get("lines") or []:
            if not isinstance(line, dict):
                continue
            raw = line.get("time")
            try:
                t = datetime.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
            except (ValueError, TypeError):
                continue
            key = (str(raw), str(line.get("audio") or ""), line.get("offset"))
            if key in seen:
                continue
            seen.add(key)
            n = judgecheck.norm(str(line.get("text") or ""))
            sid = line.get("speakerID")
            out.append({"t": t, "n": n, "bg": judgecheck.bigrams(n), "media": bool(line.get("media") or conv.get("media")),
                        "time": key[0], "audio": key[1], "offset": key[2], "id": str(sid) if sid else None,
                        "name": line.get("speaker") if isinstance(line.get("speaker"), str) else None})
    return sorted(out, key=lambda x: x["t"])


def jst_hint(hint: float | None) -> float | None:
    """judgecheck の録音の頭の目安（startTime をこの PC の時刻として読んだ秒）を、日本時間の秒に読み直す。
    PLAUD の startTime は日本時間。家の PC（日本時間）では同じ値で、UTC の CI でも 9 時間ずれない"""
    if hint is None:
        return None
    wall = datetime.datetime.fromtimestamp(hint)          # この PC の時刻で読んだ壁時計に戻す
    return wall.replace(tzinfo=JST).timestamp()


def timed_recordings(home: Path, base: Path, day: str) -> list[dict]:
    """s52speakers.timed_recordings と同じ。ただし録音の頭の目安は日本時間で読む（機械の時刻の帯に頼らない）"""
    recs = judgecheck.load_officials(Path(base), day)
    if not recs:
        return []
    lines = judgecheck.record_lines(Path(home), day)
    for rec in recs:
        rec["hint"] = jst_hint(rec.get("hint"))
        rec["t0"] = judgecheck.estimate_t0(rec["blocks"], lines, rec["hint"])
    return [r for r in recs if r.get("t0") is not None]


def spans(recs: list[dict]) -> list[tuple[float, float]]:
    """録音ごとの (頭, 終わり)（時刻合わせ後の秒）"""
    out = []
    for rec in recs:
        blocks = rec.get("blocks") or []
        if not blocks:
            out.append((0.0, -1.0))
            continue
        out.append((rec["t0"] + blocks[0]["t"], rec["t0"] + max(b.get("end", b["t"]) for b in blocks)))
    return out


def label_of(line: dict) -> str | None:
    """人物N の行なら「人物N」（自分・名前のある人・話し手なしは None）"""
    if line.get("id") == SELF:
        return None
    return line["name"] if unnamed(line.get("name")) else None


# MARK: 決める

def decide(lines: list[dict], recs: list[dict], pairs: list[tuple[dict, tuple[int, str]]],
           people_names: dict[str, str] | None = None) -> dict:
    """{"maps": [...], "lines": [...], "guesses": [...]}。people_names は PLAUD の話し手の名前 → 対応表の名前（合うものだけ）"""
    people_names = people_names or {}
    # 録音 → 人物N → 組 → 行の数
    by_label: dict[int, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    by_group: dict[tuple[int, str], Counter] = defaultdict(Counter)   # 組 → 話し手の印（"me"・"n:<名前>"・"人物N"）
    paired_group: dict[tuple, tuple[int, str]] = {}
    for line, group in pairs:
        paired_group[(line["time"], line["audio"], line["offset"])] = group
        label = label_of(line)
        if label:
            by_label[group[0]][label][group] += 1
            by_group[group][label] += 1
        elif line.get("id") == SELF:
            by_group[group][SELF] += 1
        elif line.get("id") and line.get("name"):
            by_group[group]["n:" + line["name"]] += 1
    maps, guesses = [], []
    for rec_i in sorted({g[0] for g in by_group}):
        sources: dict[str, str] = {}
        targets: set[str] = set()
        groups = sorted((g for g in by_group if g[0] == rec_i), key=lambda g: (-sum(by_group[g].values()), g[1]))
        for g in groups:
            counts = by_group[g]
            labeled = sum(counts.values())
            if not labeled:
                continue
            others = sum(v for k, v in counts.items() if not unnamed(k))
            ranked = sorted(((v, k) for k, v in counts.items() if unnamed(k)), key=lambda x: (-x[0], x[1]))
            # 名前の候補（名前のある人が多い組・PLAUD の名前が対応表の人の組）
            named = sorted(((v, k[2:]) for k, v in counts.items() if k.startswith("n:")), key=lambda x: (-x[0], x[1]))
            name, via, support = None, None, 0
            if named and named[0][0] >= NAME_MIN and named[0][0] / labeled >= NAME_SHARE:
                name, via, support = named[0][1], "app_name", named[0][0]
            elif g[1] in people_names and counts[SELF] / labeled < 0.5:
                name, via, support = people_names[g[1]], "plaud_name", labeled
            if name:
                for v, label in ranked:
                    total = sum(by_label[rec_i][label].values())
                    if v >= NAME_FROM_MIN and v / total >= LABEL_SHARE:
                        guesses.append({"label": label, "name": name, "via": via, "support": support, "of": labeled,
                                        "lines": v, "recording": rec_i, "plaud": g[1]})
            # そろえる（ほとんどが人物N の組だけ）
            if not ranked or others / labeled >= SELF_NAMED_MAX:
                continue
            top_n, top = ranked[0]
            if top in sources:
                continue
            if top_n < MIN_LINES or top_n / sum(by_label[rec_i][top].values()) < HOME_SHARE:
                continue
            for v, label in ranked[1:]:
                if label in sources or label in targets:
                    continue
                total = sum(by_label[rec_i][label].values())
                if v >= FROM_MIN and v / total >= LABEL_SHARE:
                    sources[label] = top
                    targets.add(top)
                    maps.append({"recording": rec_i, "plaud": g[1], "from": label, "to": top, "paired": v})
    # 寄せる行（その録音の時間の中・組にならなかった行か、その組の行）
    span = spans(recs)
    group_of = {(m["recording"], m["from"]): (m["recording"], m["plaud"]) for m in maps}
    out_lines = []
    for m in maps:
        a, z = span[m["recording"]]
        a, z = a - s52speakers.WINDOW, z + s52speakers.WINDOW
        n = 0
        for line in lines:
            if line["t"] < a or line["t"] > z or line["media"] or label_of(line) != m["from"]:
                continue
            g = paired_group.get((line["time"], line["audio"], line["offset"]))
            if g is not None and g != group_of[(m["recording"], m["from"])]:
                continue
            out_lines.append({"time": line["time"], "audio": line["audio"], "offset": line["offset"],
                              "from": m["from"], "to": m["to"]})
            n += 1
        m["lines"] = n
    # 同じ行が 2 つの録音に入ったら（録音が重なる）、どちらも使わない
    keys = Counter((x["time"], x["audio"], x["offset"]) for x in out_lines)
    out_lines = [x for x in out_lines if keys[(x["time"], x["audio"], x["offset"])] == 1]
    return {"maps": maps, "lines": out_lines, "guesses": guesses}


def plaud_people(base: Path | None, recs: list[dict]) -> dict[str, str]:
    """PLAUD の話し手の名前のうち、人物の対応表（家族・友人・仕事）の 1 人に合うもの → 対応表の名前"""
    names = {b["spk"] for rec in recs for b in rec.get("blocks") or [] if not GENERIC.fullmatch(b["spk"].strip())}
    if not names or base is None:
        return {}
    import s52companion

    rows = s52companion.people_rows(base, sections=("家族", "友人", "仕事"))
    mine = s52companion.people_rows(base, sections=("本人",))
    out = {}
    for spk in names:
        if s52companion.find_row(spk, mine) is not None:
            continue
        row = s52companion.find_row(spk, rows)
        if row is not None:
            out[spk] = row["app"] or row["call"]
    return out


def day_unify(home: Path, base: Path, day: str) -> tuple[dict, dict]:
    """(数, 置く中身)"""
    recs = timed_recordings(Path(home), Path(base), day)
    lines = load_lines(Path(home), day) if recs else []
    pairs = s52speakers.pair(lines, recs) if recs else []
    got = decide(lines, recs, pairs, plaud_people(base, recs)) if pairs else {"maps": [], "lines": [], "guesses": []}
    before = {label_of(x) for x in lines if not x["media"]} - {None}
    moved = {(x["time"], x["audio"], x["offset"]): x["to"] for x in got["lines"]}
    after = {moved.get((x["time"], x["audio"], x["offset"]), label_of(x)) for x in lines if not x["media"]} - {None}
    stats = {"recordings": len(recs), "paired": len(pairs), "maps": len(got["maps"]), "lines_changed": len(got["lines"]),
             "unnamed_kinds": len(before), "unnamed_kinds_after": len(after),
             "guesses": len({(g["label"], g["name"]) for g in got["guesses"]}),
             "guesses_plaud_name": sum(1 for g in got["guesses"] if g["via"] == "plaud_name")}
    return stats, got


# MARK: 置く・読む・戻す

def folder(home: Path) -> Path:
    return Path(home) / FOLDER


def write_day(home: Path, day: str, stats: dict, got: dict) -> Path:
    path = folder(home) / f"{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"version": VERSION, "day": day, "made_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "rule": {"min_lines": MIN_LINES, "home_share": HOME_SHARE, "from_min": FROM_MIN, "label_share": LABEL_SHARE,
                     "self_named_max": SELF_NAMED_MAX, "name_min": NAME_MIN, "name_share": NAME_SHARE, "仮": True},
            "stats": stats, **got}
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    os.replace(part, path)
    return path


def read_day(home: Path, day: str) -> dict | None:
    try:
        body = json.loads((folder(home) / f"{day}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) and body.get("version") == VERSION else None


def guesses(home: Path, day: str, config: dict | None = None) -> list[dict]:
    """その日の名前の候補（[{"label", "name", "via", ...}]）。止めていれば空"""
    if not enabled(config):
        return []
    body = read_day(home, day) or {}
    return [g for g in body.get("guesses") or [] if isinstance(g, dict) and unnamed(g.get("label"))
            and isinstance(g.get("name"), str) and g["name"].strip()]


def label_map(home: Path, day: str, config: dict | None = None) -> dict[str, str]:
    """その日の寄せ元 → 寄せ先（1 つの寄せ元が 2 つの録音で別の先なら入れない。ほかの出どころの人物N を読み替えるため）"""
    if not enabled(config):
        return {}
    seen: dict[str, set] = defaultdict(set)
    for m in (read_day(home, day) or {}).get("maps") or []:
        if isinstance(m, dict) and unnamed(m.get("from")) and unnamed(m.get("to")):
            seen[m["from"]].add(m["to"])
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def apply(home: Path, day: str, data: dict, config: dict | None = None) -> dict:
    """記録の 1 日分に寄せを当てた写し（data は変えない）。行の今の話し手が寄せ元のままの行だけ。止めていればそのまま"""
    if not enabled(config) or not isinstance(data, dict):
        return data
    body = read_day(home, day)
    if not body or not body.get("lines"):
        return data
    moves = {}
    for x in body["lines"]:
        if isinstance(x, dict) and unnamed(x.get("from")) and unnamed(x.get("to")):
            moves[(str(x.get("time")), str(x.get("audio") or ""), x.get("offset"))] = (x["from"], x["to"])
    out = copy.deepcopy(data)
    for conv in out.get("conversations") or []:
        if not isinstance(conv, dict):
            continue
        for line in conv.get("lines") or []:
            if not isinstance(line, dict):
                continue
            move = moves.get((str(line.get("time")), str(line.get("audio") or ""), line.get("offset")))
            if not move or line.get("speaker") != move[0] or line.get("speakerID") == SELF:
                continue
            line["speakerUnifiedFrom"] = move[0]
            line["speaker"] = move[1]
            line["speakerID"] = UNNAMED.fullmatch(move[1]).group(1)
    return out


def undo(home: Path, day: str | None = None, now: datetime.datetime | None = None) -> int:
    """置いたファイルを HOME/speaker-unify/undone/<時刻>/ に移す（消さない）。移した数"""
    src = folder(home)
    if not src.is_dir():
        return 0
    files = [src / f"{day}.json"] if day else sorted(src.glob("????-??-??.json"))
    files = [f for f in files if f.is_file()]
    if not files:
        return 0
    dest = src / "undone" / (now or datetime.datetime.now()).strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.move(str(f), str(dest / f.name))
    return len(files)


# MARK: 夜

def nightly(home: Path, base: Path | None, today: datetime.date, update_day, config: dict | None = None) -> dict:
    """昨日〜BACK_DAYS 日前。書いた日 → 数（PLAUD の無い日は書かない）"""
    if not enabled(config) or base is None or not Path(base).is_dir():
        return {}
    out = {}
    for back in range(1, BACK_DAYS + 1):
        day = (today - datetime.timedelta(days=back)).isoformat()
        stats, got = day_unify(home, base, day)
        if not stats["recordings"]:
            continue
        write_day(home, day, stats, got)
        update_day(home, day, {"speaker_unify": stats})
        out[day] = stats
    return out


def summary(got: dict) -> str:
    """記録（log.txt）に書く 1 行（数だけ）"""
    if not got:
        return "s57 PLAUD で人物N をそろえる: PLAUD のある日なし"
    return "s57 PLAUD で人物N をそろえる: " + "・".join(
        f"{d[5:]} {s['unnamed_kinds']}→{s['unnamed_kinds_after']} 種類（{s['lines_changed']} 行・候補 {s['guesses']}）"
        for d, s in sorted(got.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="s57 PLAUD で人物N をそろえる（数を見る・戻す）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure", help="書かずに数だけ出す")
    m.add_argument("--home", default=os.path.join(os.environ.get("LOCALAPPDATA", ""), "LifeLogPC"))
    m.add_argument("--base", default=r"D:\Lifelog")
    m.add_argument("--days", type=int, default=7)
    m.add_argument("--today", default=None)
    u = sub.add_parser("undo", help="置いたファイルを undone/ に移す")
    u.add_argument("--home", default=os.path.join(os.environ.get("LOCALAPPDATA", ""), "LifeLogPC"))
    u.add_argument("--day", default=None)
    a = parser.parse_args(argv)
    if a.cmd == "undo":
        print(f"移した数: {undo(Path(a.home), a.day)}")
        return 0
    today = datetime.date.fromisoformat(a.today) if a.today else datetime.date.today()
    for back in range(1, a.days + 1):
        day = (today - datetime.timedelta(days=back)).isoformat()
        stats, _ = day_unify(Path(a.home), Path(a.base), day)
        print(day, json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
