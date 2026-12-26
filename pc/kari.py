"""LifeLog PC: 会話に出た「いつ」を日にする関数と、予定として置いてよいかの門（2026-12-26）。

**カレンダーには書かない・アプリの画面も通知も無い。** 過去の会話で数を測るための部品で、ふだんの処理からは呼ばれない。

- 日付の計算は言語モデルにさせない。モデルが返すのは、会話に出た言葉のまま（いつ・相手・根拠の行・引用・決まったか・職場か）だけで、
  何日のことかは when() が決める。1 つの日に決まらないものは、決めずに外す。
- 門 judge() は、外した理由を 1 つだけ返す（上から順に、最初に当たったもの）:
    work     職場の会話・職場か分からない会話
    speaker  根拠の行を言ったのが、本人でも相手でもない
    quote    引用が元の行に続けて 8 字以上ない
    vague    「行けたら」のようなあいまいな返事・まだ決まっていない
    partner  相手がいない・「たぶん」だけ
    no_day   日の言葉が無い、または広すぎる（「今度」「年末」など）
    weekday  日と曜日が合わない
    midnight 0〜4 時に言った「今日」「明日」（寝る前の明日か、日付の上の明日か分からない）
    days     日が 1 つに決まらない（「土日」「三が日」「30 日か 31 日」・日曜に言った「来週」など）
    past     もう過ぎた日
    busy     同じ日に、本物の個人の予定がある
- 週は月曜から数える。ただし日曜に言った「来週」は、人によって翌日からの週にも、その次の週にもなるので 2 つとも候補にする。
"""

from __future__ import annotations

import datetime
import re
import unicodedata

QUOTE_MIN = 8            # 引用が元の行に続けて一致する字の数
NIGHT_END = 5            # この時より前（0〜4 時台）の「今日」「明日」は決めない
YEAR_BACK = 60           # 月日だけの言葉が、これより前の日になるなら来年と見る（日）
WEEK = "月火水木金土日"

REASONS = ("work", "speaker", "quote", "vague", "partner", "no_day", "weekday", "midnight", "days", "past", "busy")

_MONTH_DAY = re.compile(r"(?<![\d/])(\d{1,2})(?:/|月の?)(\d{1,2})(?!\d)日?(?!間)")
_YEAR_DAY = re.compile(r"(?:(20\d\d)|(再来|来|今))年の?(\d{1,2})(?:/|月の?)(\d{1,2})(?!\d)日?(?!間)")
_MONTH_WORD = re.compile(r"(今月|来月|再来月|さ来月)の?(\d{1,2})日")
_DAY = re.compile(r"(?<![\d/月.])(\d{1,2})日(?!間|前|後|目|ぶり|ほど|くらい|ぐらい|以上|以内|分|連|坊)")
_AFTER = re.compile(r"(\d{1,2})(日|週間)後")
_WEEKDAY = re.compile(r"(再来週|さ来週|来週|今週|次|今度|この)?の?([月火水木金土日])曜")
_PAREN = re.compile(r"\(([月火水木金土日])\)")
_FIXED = (("大晦日", 12, 31), ("大みそか", 12, 31), ("元日", 1, 1), ("元旦", 1, 1),
          ("クリスマスイブ", 12, 24), ("クリスマス", 12, 25))
_VAGUE = re.compile(r"行けたら|いけたら|行ければ|いければ|来れたら|できたら|気が向|考えとく|考えておく|考えとき|検討|"
                    r"たぶん|多分|かもしれ|かもね|かもな|わかんない|分かんない|わからない|分からない|未定|微妙|"
                    r"どうしよ|どうかな|そのうち|いつか")


def _clean(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def _date(year: int, month: int, day: int) -> datetime.date | None:
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def _add_month(base: datetime.date, months: int) -> tuple[int, int]:
    index = base.year * 12 + base.month - 1 + months
    return index // 12, index % 12 + 1


def _near(base: datetime.date, month: int, day: int) -> datetime.date | None:
    """月日だけの言葉。年をまたぐとき（12 月に言った 1/5）は来年、1 月に言った 12/31 は去年（過ぎた日）"""
    back = datetime.timedelta(days=YEAR_BACK)
    first = base - back                          # この日からの 1 年のうちの 1 日に当てる
    options = [_date(year, month, day) for year in (base.year - 1, base.year, base.year + 1)]
    return next((d for d in options if d is not None and d >= first), None)


def when(text: str, said: datetime.datetime) -> dict:
    """言葉 → {"days": [候補の日（早い順）], "why": ""|"no_day"|"weekday"|"midnight"|"days"|"past"}。why が空なら days は 1 つ。

    said は、その言葉を言った時刻（この PC の時刻）"""
    t, base = _clean(text), said.date()
    one = datetime.timedelta(days=1)
    fixed: set[datetime.date] = set()       # 月日で言った日
    loose: list[set[datetime.date]] = []    # ほかの言い方ごとの候補
    night = False

    def take(pattern, use):
        nonlocal t
        for m in pattern.finditer(t):
            got = use(m)
            if got is not None:
                fixed.add(got)
        t = pattern.sub("＿", t)

    def month_word(m):
        year, month = _add_month(base, {"今月": 0, "来月": 1}.get(m[1], 2))
        return _date(year, month, int(m[2]))

    def day_only(m):
        day = int(m[1])
        got = _date(base.year, base.month, day)
        if got is None or got < base:
            got = _date(*_add_month(base, 1), day)
        return got

    # 年まで言ったら、その年のまま（「2028 年の 2 月 15 日」を来年の 2 月にしない）
    take(_YEAR_DAY, lambda m: _date(int(m[1]) if m[1] else base.year + {"今": 0, "来": 1}.get(m[2], 2), int(m[3]), int(m[4])))
    take(_MONTH_WORD, month_word)
    take(_MONTH_DAY, lambda m: _near(base, int(m[1]), int(m[2])) if 1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31 else None)
    for word, month, day in _FIXED:
        if word in t:
            fixed.add(_near(base, month, day))
            t = t.replace(word, "＿")
    for m in _AFTER.finditer(t):
        fixed.add(base + one * int(m[1]) * (7 if m[2] == "週間" else 1))
    t = _AFTER.sub("＿", t)
    take(_DAY, day_only)

    for pattern, ahead in ((r"しあさって|明々後日", 3), (r"明後日|あさって", 2), (r"明日|あした", 1), (r"今日|きょう|今夜|今晩", 0)):
        if re.search(pattern, t):
            loose.append({base + one * ahead})
            night = night or said.hour < NIGHT_END
            t = re.sub(pattern, "＿", t)

    monday = base - one * base.weekday()
    weekdays: set[int] = {WEEK.index(m[1]) for m in _PAREN.finditer(t)}
    for m in _WEEKDAY.finditer(t):
        index = WEEK.index(m[2])
        weekdays.add(index)
        lead = m[1] or ""
        if lead in ("来週", "再来週", "さ来週"):
            weeks = 1 if lead == "来週" else 2
            days = {monday + one * (7 * weeks + index)}
            if base.weekday() == 6:
                days.add(monday + one * (7 * (weeks + 1) + index))
        elif lead == "今週":
            days = {monday + one * index}
        else:
            ahead = (index - base.weekday()) % 7
            days = {base + one * ahead}
            if lead or ahead == 0:              # 「次の土曜」「今度の土曜」・きょうと同じ曜日は、1 週ずれるかもしれない
                days.add(base + one * (ahead + 7))
        loose.append(days)
    t = _WEEKDAY.sub("＿", t)
    if re.search(r"三が日|三ケ日|3が日|三ヶ日", t):
        year = base.year + 1 if base.month > 1 else base.year
        loose.append({datetime.date(year, 1, d) for d in (1, 2, 3)})
    if re.search(r"土日|週末", t):
        saturday = monday + one * (12 if re.search(r"来週の?(?:土日|週末)", t) else 5)
        loose.append({saturday, saturday + one})

    fixed.discard(None)
    if fixed:
        days = set(fixed)
        if len(days) == 1 and weekdays and {next(iter(days)).weekday()} != weekdays:
            return {"days": sorted(days), "why": "weekday"}
        for more in loose:                      # 「明日の 12/27」のように 2 通りで言ったら、合っているか見る
            if not days & more and len(days) == 1:
                return {"days": sorted(days | more), "why": "days"}
        night = False
    elif loose:
        days = set.intersection(*loose)
        if not days:                            # 「明日の土曜」なのに明日が土曜でない、など
            return {"days": sorted(set().union(*loose)), "why": "weekday" if weekdays and len(loose) == 2 else "days"}
    else:
        return {"days": [], "why": "no_day"}
    if night:
        return {"days": sorted(days), "why": "midnight"}
    if len(days) > 1:
        return {"days": sorted(days), "why": "days"}
    return {"days": sorted(days), "why": "past" if next(iter(days)) < base else ""}


def vague(text: str) -> bool:
    return bool(_VAGUE.search(_clean(text)))


def quoted(quote: str, source: str) -> bool:
    """引用が、元の行に続けて QUOTE_MIN 字以上あるか（空白と記号は見ない）"""
    strip = lambda s: re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(s or "")))  # noqa: E731
    q, s = strip(quote), strip(source)
    return len(q) >= QUOTE_MIN and any(q[i:i + QUOTE_MIN] in s for i in range(len(q) - QUOTE_MIN + 1))


def judge(found: dict, line: dict, busy: set[datetime.date] | None = None) -> dict:
    """置いてよいか。{"ok": bool, "why": 理由, "day": 日 か None}

    found（モデルの答え）: when・partner・quote・decided（True だけを決まったと見る）・work（False だけを職場でないと見る）
    line（こちらで分かること）: text・said（datetime）・speaker（"me"・相手の名前・そのほか）・work（True/False/None）・
      partner_sure（相手の名前が「たぶん」でなく、本人が付けた名前や会話の言葉にあるか）・reply（根拠の前後の返事。無ければ空）"""
    def no(why: str, day=None) -> dict:
        return {"ok": False, "why": why, "day": day}

    if line.get("work") is not False or found.get("work") is not False:
        return no("work")
    partner = str(found.get("partner") or "").strip()
    if line.get("speaker") != "me" and (not partner or line.get("speaker") != partner):
        return no("speaker")
    if not quoted(found.get("quote"), line.get("text")):
        return no("quote")
    if found.get("decided") is not True or vague(found.get("quote")) or vague(line.get("reply")):
        return no("vague")
    if not partner or not line.get("partner_sure"):
        return no("partner")
    got = when(found.get("when"), line["said"])
    if got["why"]:
        return no(got["why"])
    day = got["days"][0]
    if day in (busy or set()):
        return no("busy", day)
    return {"ok": True, "why": "", "day": day}
