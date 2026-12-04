"""LifeLog PC: s57（2026-12-05）B8 会話の相手の名前を、いくつかの出どころの一致で決める（候補を出すだけ）。

なぜ作ったか
------------
名前の無い人物N に名前が付く出どころは、母艦と家の PC にばらばらにある（会った記録・呼びかけ・その時間にいた人・予定・
休みの日の同行者・PLAUD の聞き分け）。どれも 1 つだけでは外れることがある。本人は問いに答えない前提なので、
**機械どうしで 2 つ以上の出どころが同じ人を指したときだけ**、アプリの名前付けの山に「たぶん ◯◯さん」を出す。

出どころ（どれも読むだけ。母艦は config.json の "lifelog_home"）
- met       母艦の state/met_ledger.json（その日だれと会ったか・Build-MetLog.py）の sure「確か」・kind「会った」の人で、
            会話の時間と重なり（end が空なら start から MET_HOURS 時間・仮）、その時間に重なる人が 1 人だけ、
            会話の名前の無い声が 1 つに寄っている（DOM_LINES 行以上・自分以外の行の DOM_SHARE 以上・仮）とき、その人物N。
- address   母艦の state/s39c_address_names.json（本人が「◯◯さん」と呼んだ直後に返事をした人物N。ok のものだけ）。
- presence  母艦の state/s37n_presence_names.json（その時間にいられた人のうち 2 つの出どころが合った人物N。その日に話した人物N だけ）。
            s37n の中で合った出どころ（会議・仕事のまとめ・予定・LINE の通話・いつもの場所・会話の中身・呼びかけ）を
            そのまま 1 つずつの鍵に数える（予定・呼びかけはここの calendar・address と同じ鍵＝2 つに数えない）。
- calendar  母艦の archive/calendar の予定で、会話と時間が重なり、題か「相手:」に対応表の人が 1 人だけ出るもの（声の寄りは met と同じ）。
            会った記録の根拠に「予定」があれば met と同じ出どころなので、2 つに数えない。
- companion 家の PC の HOME/s52c/companion.json（休みの日の同行者・Opus）。
- plaud     家の PC の HOME/speaker-unify/<日>.json の名前の候補（s57unify。PLAUD の組の中の名前のある人・PLAUD の名前）。
人の名前は母艦の state/people-index.md の「家族」「友人」「仕事」の節の人だけ（本人の節の名前は使わない）。

決め方（どれも仮）
- 人物N ごとに、昨日から BACK_DAYS 日の出どころを集め、同じ人を指した出どころの種類が MIN_KINDS 以上で、
  ほかの人を指した出どころが 1 種類以下・かつ少ないときだけ候補にする。人物N は s57unify でそろえた後の名前で数える。
- 会った記録で同じ声が寄っていた日が MET_AGAIN_DAYS 日以上あれば、別の出来事として 1 種類を足す（met_again）。
- 自分（me）・名前のある人の行は見ない。名前は変えない・人どうしをまとめない（押すのはアプリで本人だけ）。

出し方（問い・知らせは増やさない）
- GET /same-person の "s29_groups" に、s52 の同行者と同じ形で "guess"（名前）・"why"（合った出どころ・固定の言葉だけ）・
  "source": "met_partner" を足す。同じ人の人物N が 2 つ以上なら 1 つのまとまり、1 つだけなら [人物N, 名前] の 2 つ
  （古いアプリは名前のある人の手がかりとして読み、新しいアプリは「たぶん ◯◯さん」の 1 問にする）。
- HOME/s57p/partner.json に候補と数。quality-daily.json の昨日に "speaker_partner"（数だけ）。log.txt にも数だけ。
- 止めるのは config.json の "speaker_partner": false（夜の段も GET の混ぜも止まる）。
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import s52companion
import s57unify

FOLDER = "s57p"
FILE = "partner.json"
VERSION = 1
BACK_DAYS = 7            # アプリの名前付けの山の 7 日に合わせる
MIN_KINDS = 2            # 仮: 同じ人を指した出どころの種類の下限
DOM_LINES = 6            # 仮: 会話の声の寄り（その人物N の行の数の下限）
DOM_SHARE = 0.6          # 仮: 会話の声の寄り（自分以外の話し手の付いた行のうちの割合の下限）
MET_HOURS = 3            # 仮: 会った記録の end が空のときの長さ
SERVE_STALE_DAYS = 3
MAX_GROUPS = 20
MAX_MEMBERS = 12
SCORE = 2.0
CONFIG_KEY = "speaker_partner"
SECTIONS = ("家族", "友人", "仕事")
MET_AGAIN_DAYS = 2       # 仮: 会った記録で同じ声が寄っていた日がこれ以上なら、もう 1 つの手がかりに数える
KIND_WORDS = {"met": "会った記録", "met_again": "別の日の会った記録", "address": "呼びかけ", "calendar": "予定",
              "meeting": "会議の出席者", "source": "仕事のまとめ", "line_call": "LINE の通話", "place": "いつもの場所",
              "talk": "会話の中身", "companion": "その日の同行者", "plaud": "PLAUD の聞き分け"}
PRESENCE_KINDS = ("meeting", "source", "calendar", "line_call", "place", "talk", "address")   # 母艦 s37n の KINDS
JST = datetime.timezone(datetime.timedelta(hours=9))
UNNAMED = s57unify.UNNAMED
SELF = "me"
HONOR = ("さん", "くん", "ちゃん", "君", "様")
CAL_ROW = re.compile(r"^- (\d{1,2}):(\d{2}) - (\d{1,2}):(\d{2})\s+(.*)$")


def enabled(config: dict | None) -> bool:
    return (config or {}).get(CONFIG_KEY) is not False


def _read(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _when(value) -> float | None:
    try:
        moment = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=JST)
    return moment.timestamp()


def _clock(day: str, hm: str) -> float | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", (hm or "").strip())
    if not m:
        return None
    base = datetime.datetime.fromisoformat(day).replace(tzinfo=JST)
    return (base + datetime.timedelta(hours=int(m[1]), minutes=int(m[2]))).timestamp()


def _label(value) -> str | None:
    """「人物12」か「12」→「人物12」"""
    s = str(value or "").strip()
    if UNNAMED.fullmatch(s):
        return s
    return f"人物{s}" if s.isdigit() else None


# MARK: 名前

class Names:
    """対応表の人（家族・友人・仕事）。本人の名前に当たるものは使わない"""

    def __init__(self, base: Path | None):
        self.rows = s52companion.people_rows(base, sections=SECTIONS)
        self.mine = s52companion.people_rows(base, sections=("本人",))

    def find(self, name: str) -> str | None:
        """名前 → 出す名前（アプリでの名前か呼び名）。本人・表に無い人は None"""
        name = (name or "").strip()
        if not name or s52companion.find_row(name, self.mine) is not None:
            return None
        row = s52companion.find_row(name, self.rows)
        return (row["app"] or row["call"]) if row else None

    def mentioned(self, text: str) -> set[str]:
        """文の中に出る人（3 字以上の名前か、2 字の名前＋敬称）"""
        out = set()
        for row in self.rows:
            for n in row["names"] | {row["call"]}:
                n = s52companion._bare(n)
                if len(n) < 2:
                    continue
                i = text.find(n)
                while i >= 0:
                    if len(n) >= 3 or text[i + len(n):].startswith(HONOR):
                        out.add(row["app"] or row["call"])
                        break
                    i = text.find(n, i + 1)
        return {x for x in out if self.find(x) is not None}


# MARK: 会話

def conversations(data: dict) -> list[dict]:
    """[{"a", "b", "dominant": 人物N か None, "lines": {人物N: 数}}]（動画・テレビの会話は除く）"""
    out = []
    for c in (data or {}).get("conversations") or []:
        if not isinstance(c, dict) or c.get("media"):
            continue
        a, b = _when(c.get("start")), _when(c.get("end"))
        if a is None:
            continue
        counts: Counter = Counter()
        others = 0
        for ln in c.get("lines") or []:
            if not isinstance(ln, dict) or ln.get("media") or not ln.get("speakerID") or ln.get("speakerID") == SELF:
                continue
            others += 1
            if s57unify.unnamed(ln.get("speaker")):
                counts[ln["speaker"]] += 1
        dominant = None
        if counts:
            label, n = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
            if n >= DOM_LINES and n / others >= DOM_SHARE:
                dominant = label
        out.append({"a": a, "b": b if b is not None and b >= a else a, "dominant": dominant, "lines": dict(counts)})
    return out


def met_items(ledger: dict, day: str, names: Names) -> list[tuple[float, float, str, set[str]]]:
    """(頭, 終わり, 名前, 根拠の種類)。確か・会った・対応表の人だけ"""
    out = []
    for it in ((ledger.get("days") or {}).get(day) or {}).get("items") or []:
        if not isinstance(it, dict) or it.get("sure") != "確か" or it.get("kind") != "会った":
            continue
        who = names.find(str(it.get("person") or ""))
        a = _clock(day, str(it.get("start") or ""))
        if who is None or a is None:
            continue
        b = _clock(day, str(it.get("end") or ""))
        if b is None:
            b = a + MET_HOURS * 3600
        elif b < a:
            b += 86400
        texts = [str(e.get("kind") if isinstance(e, dict) else e) for e in it.get("evidence") or []]
        kinds = {k for k in ("予定", "LINE", "まとめ", "会話", "本人の答え") if any(t.startswith(k) for t in texts)}
        out.append((a, b, who, kinds))
    return out


def calendar_events(base: Path | None, day: str, names: Names) -> list[tuple[float, float, set[str]]]:
    if base is None:
        return []
    path = Path(base) / "archive" / "calendar" / day[:4] / day[5:7] / f"{day[8:10]}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    out, cur = [], None
    for ln in text.splitlines():
        m = CAL_ROW.match(ln)
        if m:
            a = _clock(day, f"{m[1]}:{m[2]}")
            b = _clock(day, f"{m[3]}:{m[4]}")
            if a is None or b is None:
                cur = None
                continue
            cur = [a, b if b >= a else b + 86400, set(names.mentioned(m[5]))]
            out.append(cur)
            continue
        if cur is not None and ln.strip().startswith("- 相手:"):
            for x in re.split(r"[、,・/]", ln.split(":", 1)[1]):
                who = names.find(x.strip())
                if who:
                    cur[2].add(who)
    return [(a, b, set(k)) for a, b, k in out if k]


def _overlap(a1: float, b1: float, a2: float, b2: float) -> bool:
    return a1 <= b2 and a2 <= b1


# MARK: 集める

def day_votes(home: Path, base: Path | None, day: str, names: Names, config: dict | None,
              ledger: dict, address: dict, presence: dict, companion: dict) -> tuple[list[tuple[str, str, str, dict]], dict]:
    """その日の (人物N, 名前, 出どころ, 添え) の並びと、その日の数"""
    data = s52companion.load_day(home, day)
    votes: list[tuple[str, str, str, dict]] = []
    stats = Counter()
    if data is None:
        return votes, dict(stats)
    data = s57unify.apply(home, day, data, config)
    remap = s57unify.label_map(home, day, config)
    convs = conversations(data)
    present = set().union(*[set(c["lines"]) for c in convs]) if convs else set()
    stats["conversations"] = len(convs)
    stats["dominant"] = sum(1 for c in convs if c["dominant"])
    mets = met_items(ledger, day, names)
    events = calendar_events(base, day, names)
    for c in convs:
        if not c["dominant"]:
            continue
        hit = [(who, kinds) for a, b, who, kinds in mets if _overlap(a, b, c["a"], c["b"])]
        whos = {w for w, _ in hit}
        if len(whos) == 1:
            who = next(iter(whos))
            kinds = set().union(*[k for _, k in hit])
            votes.append((c["dominant"], who, "met", {"calendar_in_met": "予定" in kinds}))
        cal = set().union(*[k for a, b, k in events if _overlap(a, b, c["a"], c["b"])]) if events else set()
        if len(cal) == 1:
            votes.append((c["dominant"], next(iter(cal)), "calendar", {}))
    for p in address.get("picks") or []:
        if not isinstance(p, dict) or p.get("day") != day or p.get("ok") is False:
            continue
        label, who = _label(p.get("n")), names.find(str(p.get("name") or ""))
        if label and who:
            label = remap.get(label, label)
            if label in present:
                votes.append((label, who, "address", {}))
    for n, v in (presence.get("assign") or {}).items():
        if not isinstance(v, dict) or day not in (v.get("days") or []):
            continue
        label, who = _label(n), names.find(str(v.get("name") or ""))
        keys = {str(k) for k in v.get("kinds") or [] if str(k) in PRESENCE_KINDS}
        if label and who and keys:
            label = remap.get(label, label)
            if label in present:
                votes.append((label, who, "presence", {"keys": sorted(keys)}))
    for g in ((companion.get("days") or {}).get(day) or {}).get("groups") or []:
        if not isinstance(g, dict):
            continue
        who = names.find(str(g.get("guess") or ""))
        for label in g.get("labels") or []:
            label = remap.get(label, label) if isinstance(label, str) else None
            if who and label and s57unify.unnamed(label):
                votes.append((label, who, "companion", {}))
    for g in s57unify.guesses(home, day, config):
        who = names.find(g["name"])
        if who:
            votes.append((g["label"], who, "plaud", {}))
    for _, _, kind, _ in votes:
        stats[kind] += 1
    return votes, dict(stats)


def keys_of(kind: str, extra: dict) -> set[str]:
    """出どころ → 数える鍵。s37n（presence）は中で合った出どころをそのまま鍵にする（予定・呼びかけは同じ鍵＝2 つに数えない）"""
    if kind == "presence":
        return {str(k) for k in extra.get("keys") or [] if str(k) in PRESENCE_KINDS}
    return {kind}


def decide(votes: list[tuple[str, str, str, dict, str]]) -> list[dict]:
    """(人物N, 名前, 出どころ, 添え, 日) → 候補 [{"label", "guess", "kinds", "days"}]"""
    by: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    days: dict[tuple[str, str], set] = defaultdict(set)
    met_days: dict[tuple[str, str], set] = defaultdict(set)
    cal_in_met: dict[tuple[str, str], bool] = defaultdict(bool)
    for label, who, kind, extra, day in votes:
        by[label][who] |= keys_of(kind, extra)
        days[(label, who)].add(day)
        if kind == "met":
            met_days[(label, who)].add(day)
            if extra.get("calendar_in_met"):
                cal_in_met[(label, who)] = True
    out = []
    for label, whos in by.items():
        scored = []
        for who, kinds in whos.items():
            kinds = set(kinds)
            if {"met", "calendar"} <= kinds and cal_in_met[(label, who)]:
                kinds.discard("calendar")      # 会った記録が予定を根拠にしていれば同じ出どころ
            if len(met_days[(label, who)]) >= MET_AGAIN_DAYS:
                kinds.add("met_again")         # 別の日に会ったときも同じ声が寄っていた（別の出来事＝別の手がかり。仮）
            scored.append((len(kinds), who, kinds))
        scored.sort(key=lambda x: (-x[0], x[1]))
        n, who, kinds = scored[0]
        rest = scored[1:]
        if n < MIN_KINDS or any(m >= n or m > 1 for m, _, _ in rest):
            continue
        out.append({"label": label, "guess": who, "kinds": sorted(kinds), "days": sorted(days[(label, who)])})
    return sorted(out, key=lambda g: (g["guess"], g["label"]))


def why(kinds) -> str:
    return "・".join(KIND_WORDS[k] for k in sorted(kinds, key=list(KIND_WORDS).index) if k in KIND_WORDS) + "が合った"


def groups_of(guesses: list[dict], lines: dict[str, int]) -> list[dict]:
    """s29_groups の形（同じ人の人物N は 1 つのまとまり。1 つだけなら [人物N, 名前]）"""
    by: dict[str, list[dict]] = defaultdict(list)
    for g in guesses:
        by[g["guess"]].append(g)
    out = []
    for who, items in by.items():
        labels = sorted({g["label"] for g in items}, key=lambda x: (-lines.get(x, 0), x))[:MAX_MEMBERS]
        kinds = set().union(*[set(g["kinds"]) for g in items])
        days = set().union(*[set(g["days"]) for g in items])
        shown = labels if len(labels) >= 2 else labels + [who]
        out.append({"id": "s29g-p" + _hash(who + "|" + "|".join(sorted(labels))), "labels": shown, "score": SCORE,
                    "days": len(days), "guess": who, "why": why(kinds), "source": "met_partner",
                    "lines": sum(lines.get(x, 0) for x in labels)})
    out.sort(key=lambda g: (-g["lines"], g["id"]))
    return out[:MAX_GROUPS]


# MARK: 夜

def build(home: Path, base: Path | None, today: datetime.date, config: dict | None = None) -> dict:
    names = Names(base)
    ledger = _read(Path(base) / "state" / "met_ledger.json", {}) if base else {}
    address = _read(Path(base) / "state" / "s39c_address_names.json", {}) if base else {}
    presence = _read(Path(base) / "state" / "s37n_presence_names.json", {}) if base else {}
    companion = _read(Path(home) / s52companion.FOLDER / s52companion.FILE, {})
    ledger, address, presence, companion = (x if isinstance(x, dict) else {} for x in (ledger, address, presence, companion))
    if (address.get("on") is False):
        address = {}
    if (presence.get("on") is False):
        presence = {}
    votes, per_day, lines = [], {}, Counter()
    for back in range(1, BACK_DAYS + 1):
        day = (today - datetime.timedelta(days=back)).isoformat()
        got, stats = day_votes(home, base, day, names, config, ledger, address, presence, companion)
        votes += [(*v, day) for v in got]
        per_day[day] = stats
        data = s52companion.load_day(home, day)
        if data is not None:
            for c in conversations(s57unify.apply(home, day, data, config)):
                lines.update(c["lines"])
    guesses = decide(votes)
    groups = groups_of(guesses, lines)
    counts = {"votes": len(votes), "labels_voted": len({v[0] for v in votes}), "guesses": len(guesses),
              "groups": len(groups), "by_kind": dict(Counter(v[2] for v in votes)),
              "people_rows": len(names.rows)}
    return {"version": VERSION, "made_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "rule": {"min_kinds": MIN_KINDS, "dom_lines": DOM_LINES, "dom_share": DOM_SHARE, "met_hours": MET_HOURS,
                     "back_days": BACK_DAYS, "仮": True},
            "counts": counts, "per_day": per_day, "guesses": guesses, "groups": groups,
            "note": "s57 B8 会話の相手の候補（仮）。押すまで何も変えない"}


def nightly(home: Path, base: Path | None, today: datetime.date, config: dict | None, update_day=None) -> dict:
    """数（名前は入れない）。止めていれば {}"""
    if not enabled(config) or base is None or not Path(base).is_dir():
        return {}
    body = build(home, base, today, config)
    path = Path(home) / FOLDER / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)
    if update_day is not None:
        try:
            update_day(home, (today - datetime.timedelta(days=1)).isoformat(), {"speaker_partner": body["counts"]})
        except OSError:
            pass
    return body["counts"]


def read(home: Path, config: dict | None = None, now: float | None = None) -> list[dict]:
    """GET /same-person の "s29_groups" に混ぜる分（古い・止めた・形の違うものは出さない）"""
    if not enabled(config):
        return []
    path = Path(home) / FOLDER / FILE
    try:
        import time

        if (now or time.time()) - path.stat().st_mtime > SERVE_STALE_DAYS * 86400:
            return []
    except OSError:
        return []
    body = _read(path, {})
    out = []
    for g in (body.get("groups") if isinstance(body, dict) else None) or []:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or not isinstance(g.get("guess"), str):
            continue
        labels = [x for x in g.get("labels") or [] if isinstance(x, str) and x.strip()][:MAX_MEMBERS]
        if len(labels) < 2 or not any(s57unify.unnamed(x) for x in labels) or not g["guess"].strip():
            continue
        out.append({"id": g["id"], "labels": labels, "score": SCORE, "seconds": 0.0, "days": int(g.get("days") or 1),
                    "guess": g["guess"][:20], "why": str(g.get("why") or "")[:40], "source": "met_partner"})
    return out[:MAX_GROUPS]


def mix(first: list[dict], partner: list[dict]) -> list[dict]:
    """先のまとまり（s52 の同行者）と人物N の重なる候補は出さない"""
    used = {x for g in first for x in g.get("labels") or [] if s57unify.unnamed(x)}
    return list(first) + [g for g in partner if not used.intersection(x for x in g["labels"] if s57unify.unnamed(x))]


def summary(counts: dict) -> str:
    if not counts:
        return "s57 相手の候補: 止めている・母艦なし"
    kinds = "・".join(f"{KIND_WORDS.get(k, k)} {v}" for k, v in sorted(counts.get("by_kind", {}).items()))
    return f"s57 相手の候補: 票 {counts['votes']}（{kinds or 'なし'}）→ 候補 {counts['guesses']} 人物N・{counts['groups']} まとまり"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="s57 相手の候補を書かずに数える（名前は出さない）")
    parser.add_argument("--home", default=os.path.join(os.environ.get("LOCALAPPDATA", ""), "LifeLogPC"))
    parser.add_argument("--base", default=r"D:\Lifelog")
    parser.add_argument("--today", default=None)
    a = parser.parse_args(argv)
    today = datetime.date.fromisoformat(a.today) if a.today else datetime.date.today()
    body = build(Path(a.home), Path(a.base), today, {})
    print(json.dumps({"counts": body["counts"], "per_day": body["per_day"],
                      "guess_kinds": Counter("+".join(g["kinds"]) for g in body["guesses"]),
                      "group_sizes": [sum(1 for x in g["labels"] if s57unify.unnamed(x)) for g in body["groups"]]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
