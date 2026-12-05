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
- work_names（s59・2026-12-05）母艦の state/s58_work_names.json（s58b-Work-Names.py。職場の時間の窓＝会議・PLAUD の録音ごとの
            名前の候補と出どころ・重み）。下の「職場の名前」。
人の名前は母艦の state/people-index.md の「家族」「友人」「仕事」の節の人だけ（本人の節の名前は使わない）。
職場の名前（work_names）だけは、職場の人が people-index に無いことが多いので、窓の候補の名前をそのまま使う
（people-index にあればその名前に読み替える・本人の節の名前と英数字だけの名前は使わない）。

職場の名前（s59・どれも仮）
- 職場の会話（記録の "work" の並びに start がある会話。その日の並びが無ければ場所に「職場」）で、声の寄った人物N だけを見る。
- 窓の候補の点を、呼びかけ（address）を抜いて数え直す（呼びかけと同じ言葉かもしれない分の mention も引く）。
  WORK_STRONG 以上の候補がちょうど 1 人の窓だけ使う（2 人以上なら使わない＝1 つの窓で 1 つの人物N に出すのは 1 人まで）。
- その窓と時間が重なる職場の会話の、寄った人物N に "work_names" の票。これだけでは候補にしない。
  ほかに 1 つ以上、別の手がかりが同じ人を指したときだけ候補にする:
    address     窓の中で本人が「〇〇さん」と呼んだ直後に話したのがその人物N（s58b の person_n。s39c の呼びかけと同じ鍵）
    voice       s58voices の「たぶん」（HOME/s58v/guesses.json）がその人物N を同じ人に当てている
    work_again  別の日の職場の窓でも、同じ人物N に同じ人が出た（WORK_AGAIN_DAYS 日以上）
    earlier     前の晩に同じ人物N を同じ人に出していて、そのときの窓が今の窓と別（HOME/s57p/partner.json の windows）
- 同じ人物N に職場の窓が別の人を出していれば候補にしない。s37n の会議・仕事のまとめは同じ材料なので職場の名前の相手には数えない。
- 止めるのは config.json の "speaker_work_names": false（職場の名前だけ。"speaker_partner": false なら全部止まる）。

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
              "talk": "会話の中身", "companion": "その日の同行者", "plaud": "PLAUD の聞き分け",
              "work_names": "職場の窓", "work_again": "別の日の職場の窓", "voice": "声の見本", "earlier": "前の晩の候補"}
WORK_KEY = "speaker_work_names"   # s59: false で職場の名前だけ止める
WORK_FILE = "s58_work_names.json"
WORK_STRONG = 2.0        # 仮: 窓の候補の点（呼びかけを抜いた）の下限（s58b の windows_with_score2 と同じ 2）
WORK_AGAIN_DAYS = 2      # 仮: 同じ人物N に同じ人が出た職場の窓の日数がこれ以上なら、もう 1 つの手がかり
WORK_SIGNALS = frozenset({"address", "voice", "work_again", "earlier"})   # work_names の相手に数える手がかり
WORK_WEIGHTS = {"title": 2.0, "address": 2.0, "calendar": 2.0, "mention": 1.5, "teams_time": 1.0, "plaud_items": 1.0,
                "meeting_in": 1.0, "plaud_title": 0.5, "teams_day": 0.5}   # s58b の rule.weights が無いときの写し
WORK_CAP = 3             # s58b の address_cap と同じ
MAX_WINDOWS = 20
PRESENCE_KINDS = ("meeting", "source", "calendar", "line_call", "place", "talk", "address")   # 母艦 s37n の KINDS
JST = datetime.timezone(datetime.timedelta(hours=9))
UNNAMED = s57unify.UNNAMED
SELF = "me"
HONOR = ("さん", "くん", "ちゃん", "君", "様")
CAL_ROW = re.compile(r"^- (\d{1,2}):(\d{2}) - (\d{1,2}):(\d{2})\s+(.*)$")


def enabled(config: dict | None) -> bool:
    return (config or {}).get(CONFIG_KEY) is not False


def work_enabled(config: dict | None) -> bool:
    return enabled(config) and (config or {}).get(WORK_KEY) is not False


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

    def work(self, name: str) -> str | None:
        """職場の窓の候補の名前 → 出す名前。people-index にあればその名前・無ければそのまま（1〜20 字）。
        本人の節の名前・英数字だけの名前（id のまま）・「人物N」は None"""
        name = (name or "").strip()
        if not name or len(name) > 20 or UNNAMED.fullmatch(name) or re.fullmatch(r"[\x00-\x7f]+", name):
            return None
        if s52companion.find_row(name, self.mine) is not None or any(
                same_name(name, n) for r in self.mine for n in r["names"] | {r["call"]}):
            return None
        found = self.find(name)
        if found:
            return found
        rows = [r for r in self.rows if any(same_name(name, n) for n in r["names"] | {r["call"]})]
        return ((rows[0]["app"] or rows[0]["call"]) if len(rows) == 1 else None) or name


def same_name(a: str, b: str) -> bool:
    """同じ人の名前か（敬称を外して同じ・または 2 字以上の名字がフルネームの頭）"""
    x, y = s52companion._bare(a), s52companion._bare(b)
    if not x or not y:
        return False
    short, long_ = sorted((x, y), key=len)
    return x == y or (len(short) >= 2 and long_.startswith(short))


# MARK: 会話

def work_starts(data: dict) -> list[float] | None:
    """記録の "work"（職場の会話の start の並び）。無い日は None（分からない）"""
    raw = (data or {}).get("work")
    if not isinstance(raw, list):
        return None
    return [t for t in (_when(x) for x in raw) if t is not None]


def is_work(c: dict, starts: list[float] | None) -> bool:
    """職場の会話か: その日の並びがあれば start が並びにある（1 ミリ秒まで・records.mark_work と同じ）、
    並びの無い日だけ場所に「職場」"""
    if isinstance(c.get("work"), bool):
        return c["work"]
    if starts is None:
        return "職場" in str(c.get("place") or "")
    a = _when(c.get("start"))
    return a is not None and any(abs(a - t) <= 0.0015 for t in starts)


def conversations(data: dict) -> list[dict]:
    """[{"a", "b", "dominant": 人物N か None, "lines": {人物N: 数}, "work": 職場か}]（動画・テレビの会話は除く）"""
    out = []
    starts = work_starts(data)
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
        out.append({"a": a, "b": b if b is not None and b >= a else a, "dominant": dominant, "lines": dict(counts),
                    "work": is_work(c, starts)})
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


# MARK: 職場の名前（s59）

def window_pick(cands: list, weights: dict, cap: int) -> dict | None:
    """窓の候補から、呼びかけを抜いた点が WORK_STRONG 以上のただ 1 人（2 人以上・0 人なら None）。
    {"name", "base", "calls": {人物N の番号: 回数}}"""
    strong = []
    for c in cands or []:
        if not isinstance(c, dict) or not isinstance(c.get("sources"), dict) or not isinstance(c.get("name"), str):
            continue
        src = {str(k): int(v) for k, v in c["sources"].items() if isinstance(v, (int, float)) and v > 0}
        calls = src.get("address", 0)
        base = 0.0
        for kind, n in src.items():
            if kind == "address":
                continue
            if kind == "mention":
                n = min(max(n - calls, 0), cap)   # 呼びかけと同じ言葉かもしれない分は引く
                if n <= 0:
                    continue
                base += float(weights.get(kind, 0.0)) * n
            else:
                base += float(weights.get(kind, 0.0))
        if base >= WORK_STRONG:
            pn = c.get("person_n") if isinstance(c.get("person_n"), dict) else {}
            strong.append({"name": c["name"], "base": round(base, 2),
                           "calls": {str(k): int(v) for k, v in pn.items() if isinstance(v, (int, float))}})
    return strong[0] if len(strong) == 1 else None


def work_windows(base: Path | None) -> dict[str, list[dict]]:
    """母艦の s58_work_names.json → {日: [{"id", "a", "b", "pick"}]}（止めてある・読めなければ {}）"""
    if base is None:
        return {}
    body = _read(Path(base) / "state" / WORK_FILE, {})
    if not isinstance(body, dict) or body.get("on") is False:
        return {}
    rule = body.get("rule") if isinstance(body.get("rule"), dict) else {}
    weights = rule.get("weights") if isinstance(rule.get("weights"), dict) else WORK_WEIGHTS
    cap = int(rule.get("address_cap") or WORK_CAP)
    out: dict[str, list[dict]] = defaultdict(list)
    for w in body.get("windows") or []:
        if not isinstance(w, dict):
            continue
        day, start, end = str(w.get("day") or ""), str(w.get("start") or ""), str(w.get("end") or "")
        try:
            datetime.date.fromisoformat(day)
        except ValueError:
            continue
        a, b = _clock(day, start), _clock(day, end)
        if a is None or b is None:
            continue
        if w.get("end_next_day") or b < a:
            b += 86400
        out[day].append({"id": f"{day}|{start}|{str(w.get('kind') or '')[:8]}", "a": a, "b": b,
                         "pick": window_pick(w.get("candidates") or [], weights, cap)})
    return dict(out)


def voice_names(home: Path) -> dict[str, dict[str, str]]:
    """s58voices の「たぶん」（HOME/s58v/guesses.json）→ {日: {人物N: 名前}}。無ければ {}"""
    body = _read(Path(home) / "s58v" / "guesses.json", {})
    out: dict[str, dict[str, str]] = defaultdict(dict)
    for g in (body.get("groups") if isinstance(body, dict) else None) or []:
        if not isinstance(g, dict) or not isinstance(g.get("labels"), list):
            continue
        labels = [x for x in g["labels"] if isinstance(x, str)]
        named = [x for x in labels if not UNNAMED.fullmatch(x)]
        if len(named) != 1:
            continue
        for x in labels:
            if UNNAMED.fullmatch(x):
                out[str(g.get("day") or "")][x] = named[0]
    return dict(out)


def work_votes(convs: list[dict], windows: list[dict], names: Names, remap: dict, voices: dict[str, str]
               ) -> list[tuple[str, str, str, dict]]:
    """職場の会話の寄った人物N に、時間の重なる窓のただ 1 人の候補（work_names）と、同じ人を指す呼びかけ・声の見本"""
    votes = []
    for c in convs:
        if not c["dominant"] or not c.get("work"):
            continue
        for w in windows:
            if w["pick"] is None or not _overlap(w["a"], w["b"], c["a"], c["b"]):
                continue
            who = names.work(w["pick"]["name"])
            if who is None:
                continue
            label = c["dominant"]
            votes.append((label, who, "work_names", {"window": w["id"]}))
            calls = {remap.get(x, x) for x in (_label(n) for n in w["pick"]["calls"]) if x}
            if label in calls:
                votes.append((label, who, "address", {"work": True}))
            heard = voices.get(label)
            if heard and same_name(heard, who):
                votes.append((label, who, "voice", {}))
    return votes


# MARK: 集める

def day_votes(home: Path, base: Path | None, day: str, names: Names, config: dict | None,
              ledger: dict, address: dict, avail: dict, companion: dict,
              work: dict | None = None, voices: dict | None = None) -> tuple[list[tuple[str, str, str, dict]], dict]:
    """その日の (人物N, 名前, 出どころ, 添え) の並びと、その日の数。work は work_windows・voices は voice_names（s59）"""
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
    for n, v in (avail.get("assign") or {}).items():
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
    if work and work_enabled(config):
        stats["work_conversations"] = sum(1 for c in convs if c.get("work"))
        stats["work_dominant"] = sum(1 for c in convs if c.get("work") and c["dominant"])
        stats["work_windows"] = len(work.get(day) or [])
        stats["work_windows_picked"] = sum(1 for w in work.get(day) or [] if w["pick"])
        heard = {remap.get(k, k): v for k, v in ((voices or {}).get(day) or {}).items()}
        votes += work_votes(convs, work.get(day) or [], names, remap, heard)
    for _, _, kind, _ in votes:
        stats[kind] += 1
    return votes, dict(stats)


def keys_of(kind: str, extra: dict) -> set[str]:
    """出どころ → 数える鍵。s37n（presence）は中で合った出どころをそのまま鍵にする（予定・呼びかけは同じ鍵＝2 つに数えない）"""
    if kind == "presence":
        return {str(k) for k in extra.get("keys") or [] if str(k) in PRESENCE_KINDS}
    return {kind}


def decide(votes: list[tuple[str, str, str, dict, str]], prior: dict[str, dict] | None = None) -> list[dict]:
    """(人物N, 名前, 出どころ, 添え, 日) → 候補 [{"label", "guess", "kinds", "days"(, "windows")}]。
    prior は前の晩の候補 {人物N: {"guess", "windows"}}（s59 の earlier 用）"""
    by: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    days: dict[tuple[str, str], set] = defaultdict(set)
    met_days: dict[tuple[str, str], set] = defaultdict(set)
    cal_in_met: dict[tuple[str, str], bool] = defaultdict(bool)
    work_days: dict[tuple[str, str], set] = defaultdict(set)
    work_wins: dict[tuple[str, str], set] = defaultdict(set)
    for label, who, kind, extra, day in votes:
        by[label][who] |= keys_of(kind, extra)
        days[(label, who)].add(day)
        if kind == "met":
            met_days[(label, who)].add(day)
            if extra.get("calendar_in_met"):
                cal_in_met[(label, who)] = True
        if kind == "work_names":
            work_days[(label, who)].add(day)
            work_wins[(label, who)].add(str(extra.get("window") or day))
    out = []
    for label, whos in by.items():
        scored = []
        for who, kinds in whos.items():
            kinds = set(kinds)
            if {"met", "calendar"} <= kinds and cal_in_met[(label, who)]:
                kinds.discard("calendar")      # 会った記録が予定を根拠にしていれば同じ出どころ
            if len(met_days[(label, who)]) >= MET_AGAIN_DAYS:
                kinds.add("met_again")         # 別の日に会ったときも同じ声が寄っていた（別の出来事＝別の手がかり。仮）
            if "work_names" in kinds:
                if len(work_days[(label, who)]) >= WORK_AGAIN_DAYS:
                    kinds.add("work_again")    # 別の日の職場の窓でも同じ人物N に同じ人（仮）
                before = (prior or {}).get(label) or {}
                was = {str(x) for x in before.get("windows") or []}
                if before.get("guess") == who and (not was or not was <= work_wins[(label, who)]):
                    kinds.add("earlier")       # 前の晩に、別の窓か職場の窓でない手がかりで同じ人物N を同じ人に出していた
            scored.append((len(kinds), who, kinds))
        scored.sort(key=lambda x: (-x[0], x[1]))
        n, who, kinds = scored[0]
        rest = scored[1:]
        if n < MIN_KINDS or any(m >= n or m > 1 for m, _, _ in rest):
            continue
        if "work_names" in kinds:
            # s59: 職場の窓の名前は、呼びかけ・声の見本・別の日の窓・前の晩の候補のどれかと合ったときだけ
            if not kinds & WORK_SIGNALS:
                continue
        if any("work_names" in k for _, _, k in rest):
            continue                           # s59: 同じ人物N に職場の窓が別の人を出していれば、どの候補も出さない
        g = {"label": label, "guess": who, "kinds": sorted(kinds), "days": sorted(days[(label, who)])}
        if work_wins[(label, who)]:
            wins = set(work_wins[(label, who)])
            before = (prior or {}).get(label) or {}
            if "earlier" in kinds:
                wins |= {str(x) for x in before.get("windows") or []}
            g["windows"] = sorted(wins)[-MAX_WINDOWS:]
        out.append(g)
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

def prior_guesses(home: Path) -> dict[str, dict]:
    """前の晩の候補 {人物N: {"guess", "windows"}}（s59 の earlier 用。読めなければ {}）"""
    body = _read(Path(home) / FOLDER / FILE, {})
    out = {}
    for g in (body.get("guesses") if isinstance(body, dict) else None) or []:
        if isinstance(g, dict) and isinstance(g.get("label"), str) and isinstance(g.get("guess"), str):
            out[g["label"]] = {"guess": g["guess"], "windows": [str(x) for x in g.get("windows") or []]}
    return out


def build(home: Path, base: Path | None, today: datetime.date, config: dict | None = None,
          back_days: int = BACK_DAYS) -> dict:
    names = Names(base)
    ledger = _read(Path(base) / "state" / "met_ledger.json", {}) if base else {}
    address = _read(Path(base) / "state" / "s39c_address_names.json", {}) if base else {}
    avail = _read(Path(base) / "state" / "s37n_presence_names.json", {}) if base else {}
    companion = _read(Path(home) / s52companion.FOLDER / s52companion.FILE, {})
    ledger, address, avail, companion = (x if isinstance(x, dict) else {} for x in (ledger, address, avail, companion))
    if (address.get("on") is False):
        address = {}
    if (avail.get("on") is False):
        avail = {}
    work = work_windows(base) if work_enabled(config) else {}
    voices = voice_names(home) if work else {}
    prior = prior_guesses(home) if work else {}
    votes, per_day, lines = [], {}, Counter()
    for back in range(1, back_days + 1):
        day = (today - datetime.timedelta(days=back)).isoformat()
        got, stats = day_votes(home, base, day, names, config, ledger, address, avail, companion, work, voices)
        votes += [(*v, day) for v in got]
        per_day[day] = stats
        data = s52companion.load_day(home, day)
        if data is not None:
            for c in conversations(s57unify.apply(home, day, data, config)):
                lines.update(c["lines"])
    guesses = decide(votes, prior)
    groups = groups_of(guesses, lines)
    counts = {"votes": len(votes), "labels_voted": len({v[0] for v in votes}), "guesses": len(guesses),
              "groups": len(groups), "by_kind": dict(Counter(v[2] for v in votes)),
              "people_rows": len(names.rows)}
    if work:
        work_g = [g for g in guesses if "work_names" in g["kinds"]]
        counts["work"] = {"labels_voted": len({v[0] for v in votes if v[2] == "work_names"}),
                          "guesses": len(work_g),
                          "windows_used": len({w for g in work_g for w in g.get("windows") or []
                                               if w[:10] >= (today - datetime.timedelta(days=back_days)).isoformat()}),
                          "windows": sum(len(work.get((today - datetime.timedelta(days=k)).isoformat()) or [])
                                         for k in range(1, back_days + 1)),
                          "windows_picked": sum(1 for k in range(1, back_days + 1)
                                                for w in work.get((today - datetime.timedelta(days=k)).isoformat()) or []
                                                if w["pick"]),
                          "signals": dict(Counter(k for g in work_g for k in g["kinds"] if k in WORK_SIGNALS))}
    return {"version": VERSION, "made_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "rule": {"min_kinds": MIN_KINDS, "dom_lines": DOM_LINES, "dom_share": DOM_SHARE, "met_hours": MET_HOURS,
                     "back_days": back_days, "work_strong": WORK_STRONG, "work_again_days": WORK_AGAIN_DAYS, "仮": True},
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
    work = counts.get("work")
    tail = (f"（うち職場の窓 {work['guesses']} 人物N・窓 {work['windows_used']}/{work['windows']}）" if work else "")
    return (f"s57 相手の候補: 票 {counts['votes']}（{kinds or 'なし'}）→ 候補 {counts['guesses']} 人物N・"
            f"{counts['groups']} まとまり{tail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="s57 相手の候補を書かずに数える（名前は出さない）")
    parser.add_argument("--home", default=os.path.join(os.environ.get("LOCALAPPDATA", ""), "LifeLogPC"))
    parser.add_argument("--base", default=r"D:\Lifelog")
    parser.add_argument("--today", default=None)
    parser.add_argument("--days", type=int, default=BACK_DAYS, help="昨日から何日ぶん見るか（夜の段は 7）")
    a = parser.parse_args(argv)
    today = datetime.date.fromisoformat(a.today) if a.today else datetime.date.today()
    body = build(Path(a.home), Path(a.base), today, {}, back_days=a.days)
    print(json.dumps({"counts": body["counts"], "per_day": body["per_day"],
                      "guess_kinds": Counter("+".join(g["kinds"]) for g in body["guesses"]),
                      "group_sizes": [sum(1 for x in g["labels"] if s57unify.unnamed(x)) for g in body["groups"]]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
