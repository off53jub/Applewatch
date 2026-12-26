"""会話の「いつ」を日にする関数と、予定として置いてよいかの門（kari.py。2026-12-26）

    python pc/v91checks_kari.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

名前と会話は全部作り物。本物の記録・言語モデルは使わない。
"""

from __future__ import annotations

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kari  # noqa: E402
from v6checks import say  # noqa: E402

# 言葉・言った時刻・決まる日（決まらないなら None）・理由。2026-12-26 は土曜
WORDS = [
    ("1月5日に集合", "2026-12-28T20:00", "2027-01-05", ""),            # 年をまたぐ
    ("1/5", "2026-12-28T20:00", "2027-01-05", ""),
    ("12/31", "2027-01-02T20:00", "2026-12-31", "past"),
    ("2028年の2月15日", "2026-12-21T21:00", "2028-02-15", ""),         # 年まで言ったら、来年にしない
    ("再来年の1月5日", "2026-12-21T21:00", "2028-01-05", ""),
    ("来年の1/5", "2026-12-21T21:00", "2027-01-05", ""),
    ("来月の10日", "2026-12-28T20:00", "2027-01-10", ""),              # 今月の 10 日にしない
    ("来月10日", "2026-11-28T20:00", "2026-12-10", ""),
    ("再来月の3日", "2026-11-28T20:00", "2027-01-03", ""),
    ("5日", "2026-12-26T21:00", "2027-01-05", ""),                     # 過ぎた日なら次の月
    ("31日の夜", "2026-12-26T21:00", "2026-12-31", ""),
    ("三が日", "2026-12-28T20:00", None, "days"),
    ("三が日のどこか", "2027-01-01T10:00", None, "days"),
    ("大晦日", "2026-12-24T12:00", "2026-12-31", ""),
    ("来週の火曜", "2026-12-25T20:00", "2026-12-29", ""),
    ("来週の火曜", "2026-12-27T20:00", None, "days"),                  # 日曜に言った「来週」
    ("来週の火曜、5日", "2026-12-27T20:00", "2027-01-05", ""),         # 日も言っていれば決まる
    ("再来週の土曜", "2026-12-24T12:00", "2027-01-09", ""),
    ("来週", "2026-12-24T12:00", None, "no_day"),
    ("今度", "2026-12-24T12:00", None, "no_day"),
    ("今度の土曜", "2026-12-24T12:00", None, "days"),
    ("土曜", "2026-12-24T12:00", "2026-12-26", ""),
    ("土曜", "2026-12-26T12:00", None, "days"),                        # きょうと同じ曜日
    ("土日", "2026-12-24T12:00", None, "days"),
    ("30日か31日", "2026-12-26T21:00", None, "days"),
    ("12/27(日)", "2026-12-26T21:00", "2026-12-27", ""),
    ("12/27(土)", "2026-12-26T21:00", None, "weekday"),
    ("28日の日曜", "2026-12-26T21:00", None, "weekday"),
    ("明日の土曜", "2026-12-26T21:00", None, "weekday"),
    ("明日", "2026-12-26T21:00", "2026-12-27", ""),
    ("明日", "2026-12-26T00:10", None, "midnight"),
    ("明日", "2026-12-26T04:50", None, "midnight"),
    ("明日", "2026-12-26T05:10", "2026-12-27", ""),
    ("明日の27日", "2026-12-26T02:00", "2026-12-27", ""),              # 日も言っていれば決まる
    ("明後日", "2026-12-24T12:00", "2026-12-26", ""),                  # 「明日」と読まない
    ("２週間後", "2026-12-24T12:00", "2027-01-07", ""),
    ("3日間", "2026-12-24T12:00", None, "no_day"),
    ("3日前", "2026-12-24T12:00", None, "no_day"),
    ("2/30", "2026-12-24T12:00", None, "no_day"),
    ("", "2026-12-24T12:00", None, "no_day"),
]


def check_when() -> int:
    failed = 0
    for text, said, day, why in WORDS:
        got = kari.when(text, datetime.datetime.fromisoformat(said))
        shown = [d.isoformat() for d in got["days"]]
        good = got["why"] == why and (day is None or shown == [day])
        failed += say(good, f"「{text}」（{said} に言った）→ {day or '決めない'} {why}" + ("" if good else f"  実際: {shown} {got['why']}"))
    return failed


def check_gate() -> int:
    failed = 0
    said = datetime.datetime(2026, 12, 24, 20, 0)
    found = {"when": "土曜", "partner": "見本花子", "quote": "じゃあ土曜の夜に駅前で会おう", "decided": True, "work": False}
    line = {"text": "うん、じゃあ土曜の夜に、駅前で会おうね", "said": said, "speaker": "me", "work": False, "partner_sure": True,
            "reply": "いいよ、楽しみ"}
    got = kari.judge(found, line)
    failed += say(got == {"ok": True, "why": "", "day": datetime.date(2026, 12, 26)}, "全部そろえば通す", )
    failed += say(kari.judge(found, {**line, "speaker": "見本花子"})["ok"], "相手が言った行でもよい")
    cases = [
        ("work", {}, {"work": True}, "職場の会話"),
        ("work", {}, {"work": None}, "職場か分からない会話"),
        ("work", {"work": True}, {}, "中身が仕事の話"),
        ("work", {"work": None}, {}, "モデルが職場か答えなかった"),
        ("speaker", {}, {"speaker": "人物100"}, "本人でも相手でもない人の言葉"),
        ("speaker", {}, {"speaker": None}, "だれが言ったか分からない"),
        ("quote", {"quote": "土曜に会おう"}, {}, "引用が短い"),
        ("quote", {"quote": "土曜の夜に映画を見に行こう"}, {}, "引用が元の行に無い"),
        ("vague", {"decided": False}, {}, "まだ決まっていない"),
        ("vague", {"decided": None}, {}, "決まったか答えなかった"),
        ("vague", {}, {"reply": "行けたら行くわ"}, "「行けたら」の返事"),
        ("partner", {"partner": ""}, {}, "相手がいない"),
        ("partner", {}, {"partner_sure": False}, "相手が「たぶん」だけ"),
        ("no_day", {"when": "今度"}, {}, "日が無い"),
        ("weekday", {"when": "27日の土曜"}, {}, "日と曜日が合わない"),
        ("midnight", {"when": "明日"}, {"said": datetime.datetime(2026, 12, 25, 1, 0)}, "夜中の「明日」"),
        ("days", {"when": "土日"}, {}, "日が 1 つに決まらない"),
        ("past", {"when": "12/20"}, {}, "過ぎた日"),
    ]
    for why, a, b, text in cases:
        got = kari.judge({**found, **a}, {**line, **b})
        failed += say(not got["ok"] and got["why"] == why, f"外す: {text}（{why}）" + ("" if got["why"] == why else f"  実際: {got}"))
    got = kari.judge(found, line, {datetime.date(2026, 12, 26)})
    failed += say(got["why"] == "busy" and got["day"] == datetime.date(2026, 12, 26), "外す: 同じ日に本物の個人の予定がある（busy）")
    failed += say({c[0] for c in cases} | {"busy"} == set(kari.REASONS), "理由は全部ためしている")
    source = Path(kari.__file__).read_text(encoding="utf-8")
    failed += say("import claude" not in source and "open(" not in source, "言語モデルもファイルも使わない（カレンダーに書けない）")
    return failed


def run_all() -> int:
    failed = check_when() + check_gate()
    print(f"v91checks_kari: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
