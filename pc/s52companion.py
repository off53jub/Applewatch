"""LifeLog PC: s52（2026-12-04）休みの日の「その日の同行者？」。名前の無い話し手（人物N）を、その日の同行者ごとに 1 つの問いへ。

なぜ作ったか
------------
休みの日は、同じ 1 人の相手がアプリでは 10 近くの「人物N」に割れていることがある（12/4 の測り・8 日分）。
1 人ずつ「だれ？」と聞くと問いが多すぎる。Opus（定額の枠・claude -p）にその日の会話（名前の無い話し手は S1… に隠す）・
カレンダー・LINE・人物の対応表を読ませると、「この日はずっとこの人と一緒」とまとめられた。名前を 1 人ずつ当てるのは弱い（仮説）。

やること（夜に 1 回・s29pc の night の 1 段）
- 昨日から BACK_DAYS 日の、まだ見ていない休みの日（職場の会話の行が WORK_SHARE 未満・仮）を 1 晩 PER_NIGHT 日まで。
- Opus に「その日の同行者と、その人の声らしい S」を答えさせる。確かさ「高」「中」・2 人以上・名前が人物の対応表にあるものだけ。
- できたまとまりは、声のかたまり（s29pgroups）と同じ形で GET /same-person の "s29_groups" の前に混ぜる。
  省ける欄 "guess"（アプリでの名前）・"source": "day_companion" を足す（古いアプリは読み飛ばす）。
  アプリはまとまりを 1 問にし、「たぶん ◯◯さん」を出す。**押すまで何も変えない**（まとめるのはアプリで本人が押したとき）。
- 問いは増やさない（今の名前付けの山の 1 日 3 件の中に入る）。知らせも出さない。
- 答えの見本は s29pgroups.remember で HOME/s29p/groups-seen.json に（声の組の学びに使える）。
- 数だけを quality-daily の "s52_companion" に。文・名前はログに出さない（HOME/s52c/companion.json にだけ）。
- 止めるのは config.json の "s52_companion": false。定額の枠が使えない晩は何もしない（API には回さない・次の晩にまた）。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from pathlib import Path

PURPOSE = "s52-companion"
TIER = "deep"
EFFORT = "medium"
TIMEOUT = 900.0
FOLDER = "s52c"
FILE = "companion.json"
BACK_DAYS = 3
PER_NIGHT = 2
KEEP_DAYS = 7            # まとまりを出す日数（アプリの名前付けの山の 7 日に合わせる）
WORK_SHARE = 0.10        # 仮: 職場の会話の行がこれ以上の日は休みの日と見ない
MIN_LINES = 3            # 仮: これ未満しか話していない人物N は当てさせない
MAX_TARGETS = 30
MIN_TARGETS = 2
MAX_MEMBERS = 12         # アプリの S29NGroups.decode の上限
BODY_CHARS = 70000
LINE_CHARS = 15000
CAL_CHARS = 4000
SCORE = 2.0              # 声のかたまり（近さ 0〜1）より先に並べる
CONFIDENT = ("高", "中")
JST = datetime.timezone(datetime.timedelta(hours=9))
UNNAMED = re.compile(r"人物(\d+)")
SELF = "me"

SYSTEM = """あなたは個人のライフログの手伝いです。持ち主（「自分」）の休みの日の録音の文字起こしで、名前の無い話し手が S1, S2… に隠されています。
文字起こしは聞き違いが多く、アプリは同じ 1 人を何人もの S に割っていることがよくあります。
その日のカレンダー・LINE・人物の対応表と会話の中身から、「その日いっしょにいた人（同行者）」と、その人の声らしい S をまとめてください。
- 名前は人物の対応表の「呼び名」の列からそのまま選ぶ。表に無い人は出さない。
- 1 つの S は 1 人にだけ入れる。迷う S は入れない。テレビ・動画・店員・通りすがりらしい S は入れない。
- 予定や LINE で会うと分かる人で、会話の中身（呼びかけ・話の流れ）とも合うときだけ確かさ「高」か「中」。推測だけなら「低」。
- 名前の付いている話し手（名前で書いてある）は、その名前の人として手がかりに使ってよい。答えの members には S だけを入れる。
答えは JSON だけ: {"companions": [{"name": "呼び名", "members": ["S1", "S4"], "confidence": "高|中|低", "why": "短く"}]}"""


def folder(home: Path) -> Path:
    return Path(home) / FOLDER


def _read(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, body) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# MARK: 人物の対応表（母艦の state/people-index.md。読むだけ）

def people_rows(base: Path | None, sections: tuple[str, ...] | None = None) -> list[dict]:
    """[{"call": 呼び名, "app": アプリでの名前か None, "names": {名前・別名…}, "line": 表の 1 行}]。
    sections を渡すと、その「## 見出し」の節の行だけ（s57。本人・混ぜてはいけない組などを外すため）"""
    if base is None:
        return []
    try:
        text = (Path(base) / "state" / "people-index.md").read_text(encoding="utf-8")
    except OSError:
        return []
    rows = []
    section = None
    for ln in text.splitlines():
        if ln.startswith("## "):
            section = ln[3:].strip()
            continue
        if sections is not None and section not in sections:
            continue
        if not ln.startswith("|") or ln.startswith("|---") or "呼び名" in ln:
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        names = set()
        for c in cells[:5]:
            for part in re.split(r"[・、,/／]| or ", c):
                part = re.sub(r"[（(].*?[)）]", "", part).strip(" `*")
                if part and part not in ("—", "-", "ー", "なし"):
                    names.add(part)
        if not cells or not cells[0]:
            continue
        app = re.sub(r"[（(].*?[)）]", "", cells[1]).strip(" `*") if len(cells) > 1 else ""
        rows.append({"call": cells[0].strip(" `*"), "app": app if app and app not in ("—", "-", "ー", "なし") else None,
                     "names": names, "line": ln})
    return rows


def _bare(name: str) -> str:
    return re.sub(r"[（(].*?[)）]|さん|くん|ちゃん|様", "", name or "").strip()


def find_row(name: str, rows: list[dict]) -> dict | None:
    if not name:
        return None
    for r in rows:
        if name == r["call"] or name in r["names"]:
            return r
    bare = _bare(name)
    for r in rows:
        if bare and (bare == _bare(r["call"]) or any(bare == _bare(x) for x in r["names"])):
            return r
    return None


# MARK: その日の材料

def load_day(home: Path, day: str) -> dict | None:
    data = _read(Path(home) / "records" / f"{day}.json", None)
    return data if isinstance(data, dict) else None


def is_private(data: dict) -> bool:
    """職場の会話の行が WORK_SHARE 未満なら休みの日（仮）"""
    work = total = 0
    for c in data.get("conversations") or []:
        if not isinstance(c, dict):
            continue
        n = sum(1 for ln in c.get("lines") or [] if isinstance(ln, dict) and not ln.get("media"))
        total += n
        if "職場" in str(c.get("place") or ""):
            work += n
    return total > 0 and work / total < WORK_SHARE


def material(data: dict) -> dict:
    """{"token": {人物N: "S1"}, "lines": {人物N: 行数}, "body": [会話の塊]}。名前のある人は名前のまま書く"""
    token: dict[str, str] = {}
    counts: dict[str, int] = {}
    convs = []
    for c in data.get("conversations") or []:
        if not isinstance(c, dict) or c.get("media"):
            continue
        out, hidden = [], 0
        for ln in c.get("lines") or []:
            if not isinstance(ln, dict) or ln.get("media"):
                continue
            sid, name = ln.get("speakerID"), str(ln.get("speaker") or "")
            m = UNNAMED.fullmatch(name)
            if sid == SELF:
                who = "自分"
            elif m:
                label = name
                if label not in token:
                    token[label] = f"S{len(token) + 1}"
                counts[label] = counts.get(label, 0) + 1
                who = token[label]
                hidden += 1
            elif sid and name:
                who = name
            else:
                who = "?"
            try:
                t = datetime.datetime.fromisoformat(str(ln["time"]).replace("Z", "+00:00")).astimezone(JST).strftime("%H:%M:%S")
            except (KeyError, ValueError, TypeError):
                t = "--:--:--"
            out.append(f"{t} {who}: {str(ln.get('text') or '')[:200]}")
        if hidden:
            convs.append((hidden, str(c.get("place") or "不明"), out))
    convs.sort(key=lambda x: -x[0])
    body, used = [], 0
    for _, place, out in convs:
        block = f"## 会話（場所: {place}）\n" + "\n".join(out)
        if used + len(block) > BODY_CHARS:
            continue
        body.append(block)
        used += len(block)
    shown = "\n".join(body)
    token = {k: v for k, v in token.items() if f" {v}: " in shown}
    return {"token": token, "lines": {k: counts[k] for k in token}, "body": body}


def context(base: Path | None, day: str) -> str:
    if base is None:
        return ""
    y, m, d = day.split("-")
    parts = []
    cal = Path(base) / "archive" / "calendar" / y / m / f"{d}.md"
    line = Path(base) / "archive" / "line" / y / m / f"{d}.md"
    try:
        if cal.exists():
            text = "\n".join(x[:200] for x in cal.read_text(encoding="utf-8").splitlines())
            parts.append("# その日のカレンダー\n" + text[:CAL_CHARS])
        if line.exists():
            parts.append("# その日の LINE（チャット名ごと）\n" + line.read_text(encoding="utf-8")[:LINE_CHARS])
    except OSError:
        pass
    return "\n\n".join(parts)


def prompt_for(day: str, mat: dict, rows: list[dict], ctx: str) -> tuple[str, list[str]]:
    targets = [mat["token"][k] for k, n in sorted(mat["lines"].items(), key=lambda kv: (-kv[1], kv[0]))
               if n >= MIN_LINES][:MAX_TARGETS]
    table = "\n".join(r["line"] for r in rows)
    text = (f"# 日付 {day}\n\n# 人物の対応表（呼び名・アプリ・LINE・人物ノート・別名・確度）\n{table}\n\n{ctx}\n\n"
            f"# まとめてほしい話し手: {', '.join(targets)}\n\n# 文字起こし\n" + "\n\n".join(mat["body"]))
    return text, targets


# MARK: 答えを確かめる（言語モデルの答えをそのまま信じない）

def parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        got = json.loads(m.group(0))
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def groups_from(answer: dict, day: str, mat: dict, targets: list[str], rows: list[dict]) -> tuple[list[dict], dict]:
    """確かさ「高」「中」・対応表にある名前・当てさせた S・2 人以上だけ。同じ人は 1 つに。1 つの S は 1 人に"""
    back = {v: k for k, v in mat["token"].items()}
    allowed = set(targets)
    why = {"answered": 0, "low": 0, "unknown_name": 0, "few": 0}
    by_row: dict[str, dict] = {}
    claimed: dict[str, str] = {}
    for c in answer.get("companions") or []:
        if not isinstance(c, dict):
            continue
        why["answered"] += 1
        if str(c.get("confidence") or "") not in CONFIDENT:
            why["low"] += 1
            continue
        row = find_row(str(c.get("name") or ""), rows)
        if row is None:
            why["unknown_name"] += 1
            continue
        g = by_row.setdefault(row["call"], {"row": row, "labels": [], "confidence": str(c["confidence"])})
        for s in c.get("members") or []:
            s = str(s).strip()
            if s not in allowed or s not in back:
                continue
            label = back[s]
            if claimed.get(label, row["call"]) != row["call"]:
                claimed[label] = "?"          # 2 人に入れられた S は使わない
                continue
            claimed[label] = row["call"]
            if label not in g["labels"]:
                g["labels"].append(label)
    out = []
    for call, g in by_row.items():
        labels = [x for x in g["labels"] if claimed.get(x) == call]
        labels.sort(key=lambda x: (-mat["lines"].get(x, 0), x))
        labels = labels[:MAX_MEMBERS]
        if len(labels) < 2:
            why["few"] += 1
            continue
        out.append({"id": "s29g-c" + _hash(day + "|" + "|".join(sorted(labels))), "labels": labels, "score": SCORE,
                    "days": 1, "guess": g["row"]["app"] or g["row"]["call"], "source": "day_companion", "day": day,
                    "confidence": g["confidence"], "lines": sum(mat["lines"].get(x, 0) for x in labels)})
    out.sort(key=lambda g: (-g["lines"], g["id"]))
    return out, why


# MARK: 定額の枠

def subscription_ask(system: str, prompt: str) -> tuple[str, str, float]:
    import subscription

    route = subscription.config()
    if not os.path.exists(str(route.get("exe") or "")):
        raise subscription.CliFailed("Claude Code が見つかりません")
    rest = subscription.status().get("rest_until")
    if rest and rest > datetime.datetime.now(JST).isoformat(timespec="seconds"):
        raise subscription.CliFailed("定額の枠は休み中です")
    route["timeout"] = max(float(route.get("timeout") or 0), TIMEOUT)
    return subscription.ask(system, prompt, TIER, None, route, PURPOSE, effort=EFFORT)


# MARK: 夜

def run_day(home: Path, base: Path | None, day: str, ask=subscription_ask, config: dict | None = None) -> dict:
    """1 日ぶん。{"status", "groups": [...], 数…}。ask が例外なら status "sub_failed"（次の晩にまた）。
    config を渡すと、s57 の PLAUD でそろえた人物N を当ててから見せる（"speaker_unify": false なら当てない）"""
    data = load_day(home, day)
    if data is None:
        return {"status": "no_record"}
    if config is not None:
        try:
            import s57unify

            data = s57unify.apply(home, day, data, config)
        except Exception:  # noqa: BLE001 — そろえられなくても前のまま
            pass
    if not is_private(data):
        return {"status": "work_day"}
    mat = material(data)
    rows = people_rows(base)
    text, targets = prompt_for(day, mat, rows, context(base, day))
    if len(targets) < MIN_TARGETS or not rows:
        return {"status": "few_targets", "targets": len(targets)}
    try:
        answer, model, equiv = ask(SYSTEM, text)
    except Exception as error:  # noqa: BLE001
        return {"status": "sub_failed", "why": type(error).__name__}
    got = parse(answer)
    groups, why = groups_from(got, day, mat, targets, rows)
    return {"status": "ok", "groups": groups, "targets": len(targets), "model": model, "equiv": round(float(equiv or 0), 3),
            "prompt_chars": len(text), "raw": got, **why}


def counts(result: dict) -> dict:
    """quality-daily に書く数だけ（名前・文は入れない）"""
    groups = result.get("groups") or []
    return {"status": result.get("status"), "targets": result.get("targets", 0), "groups": len(groups),
            "members": sum(len(g["labels"]) for g in groups), "lines": sum(g.get("lines", 0) for g in groups),
            "low": result.get("low", 0), "unknown_name": result.get("unknown_name", 0)}


def nightly(home: Path, base: Path | None, store, today: datetime.date, config: dict, update_day=None,
            ask=subscription_ask, remember=None) -> dict:
    """昨日から BACK_DAYS 日の、まだの日を 1 晩 PER_NIGHT 日まで。{日: 数}"""
    if (config or {}).get("s52_companion") is False:
        return {}
    path = folder(home) / FILE
    body = _read(path, {}) or {}
    days = body.get("days") if isinstance(body.get("days"), dict) else {}
    done: dict = {}
    for k in range(1, BACK_DAYS + 1):
        if len([v for v in done.values() if v.get("status") in ("ok", "sub_failed")]) >= PER_NIGHT:   # Opus に聞いた数
            break
        day = (today - datetime.timedelta(days=k)).isoformat()
        if (days.get(day) or {}).get("status") not in (None, "sub_failed", "no_record"):
            continue
        result = run_day(home, base, day, ask, config)
        result["at"] = datetime.datetime.now(JST).isoformat(timespec="seconds")
        days[day] = result
        done[day] = counts(result)
        if update_day is not None:
            try:
                update_day(home, day, {"s52_companion": done[day]})
            except OSError:
                pass
        if result.get("status") == "ok" and result.get("groups") and remember is not None:
            try:
                remember(home, store, day, result["groups"], today)
            except Exception:  # noqa: BLE001 — 見本が無くても問いは出せる
                pass
        if result.get("status") == "sub_failed":
            break
    limit = (today - datetime.timedelta(days=max(KEEP_DAYS, BACK_DAYS) + 1)).isoformat()
    days = {d: v for d, v in days.items() if d >= limit}
    if done:
        _write(path, {"version": 1, "days": days, "note": "s52 休みの日の同行者（仮）。押すまで何も変えない"})
    return done


def remember_samples(home: Path, store, day: str, groups: list[dict], today: datetime.date) -> None:
    """答えが来たときに声の組にできるよう、s29pgroups と同じ見本を残す"""
    import s29pgroups
    import voices

    got = voices.gather(home, store, [day])
    s29pgroups.remember(home, groups, got["labels"], today)


def read(home: Path, today: datetime.date | None = None) -> list[dict]:
    """GET /same-person の "s29_groups" の前に混ぜる分（KEEP_DAYS 日・新しい日から）"""
    today = today or datetime.date.today()
    body = _read(folder(home) / FILE, {}) or {}
    limit = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    out = []
    for day in sorted((body.get("days") or {}), reverse=True):
        if day < limit:
            continue
        for g in (body["days"][day] or {}).get("groups") or []:
            if not isinstance(g, dict) or not isinstance(g.get("id"), str):
                continue
            labels = [x for x in g.get("labels") or [] if isinstance(x, str) and UNNAMED.fullmatch(x)]
            if len(labels) < 2 or not isinstance(g.get("guess"), str):
                continue
            out.append({"id": g["id"], "labels": labels[:MAX_MEMBERS], "score": SCORE, "seconds": 0.0, "days": 1,
                        "guess": g["guess"][:20], "source": "day_companion"})
    return out


def mix(companion: list[dict], groups: list[dict], limit: int) -> list[dict]:
    """同行者のまとまりを先に。声のかたまりは、同行者に入った人と重ならないものだけ
    （かたまりの id の見本は全員ぶんなので、人を抜いて出し直すと答えの組がずれる）"""
    used = {x for g in companion for x in g["labels"]}
    out = list(companion)
    for g in groups:
        if not used.intersection(g.get("labels") or []):
            out.append(g)
    return out[:limit]


def summary(done: dict) -> str:
    if not done:
        return "s52 同行者: 見る日なし"
    return "s52 同行者: " + "・".join(f"{d[5:]} {v.get('status')} {v.get('groups', 0)} 組 {v.get('members', 0)} 人"
                                      for d, v in sorted(done.items()))
