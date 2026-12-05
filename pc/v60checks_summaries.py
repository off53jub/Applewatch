"""2026-12-05（s60 項目 9）: 月・年のまとめと会った記録を GET /summaries で渡す分を確かめる（pages.py）。
本物の HOME・母艦は使わない（一時フォルダ）。時刻・時差には頼らない。

    python pc/v60checks_summaries.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

- 写しが無い・読めない・形が違う → {"available": false}（アプリは「まとめ」を出さない）
- 月・年: 節の題と行を通し、題の無い節・行の無い節・おかしな月を落とし、新しい順に並べる。行の長さ・数を切る
- 会った記録: 種類・日・人の無い行を落とし、sure は true のときだけ true。月ごとの数を確かめる
- features に "summaries"、GETS に "/summaries"
名前・文はすべて作り物（見本A・見本の店）。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if not any(mark in os.environ.get("LOCALAPPDATA", "")
           for mark in ("v25s", "v26s", "v27s", "v30s", "v31s", "v32s", "v33s", "v34s", "v35s", "v55s", "v57s", "v60s")):
    os.environ["LOCALAPPDATA"] = str(Path(tempfile.mkdtemp(prefix="v60s-local-")))

import pages  # noqa: E402
from v6checks import say  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="v60s-"))


def mother(name: str, data=None, raw: str | None = None) -> Path:
    base = TMP / name
    (base / "state").mkdir(parents=True, exist_ok=True)
    if raw is not None:
        (base / pages.SUMMARIES).write_text(raw, encoding="utf-8")
    elif data is not None:
        (base / pages.SUMMARIES).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return base


def sample() -> dict:
    return {
        "version": 1, "generated_at": "2026-12-05T15:00:00+09:00",
        "months": [
            {"month": "2026-10", "title": "月のまとめ 2026 年 10 月",
             "sections": [{"title": "この月の流れ", "lines": ["- 見本の流れ", "- たぶん: 見本の遊び"]},
                          {"title": "会った人", "lines": ["| 人 | 会った日 |", "| 見本A | 1 |"]},
                          {"title": "", "lines": ["題の無い節は落とす"]},
                          {"title": "空の節", "lines": []},
                          {"title": "長い行", "lines": ["あ" * 500, 7, "  - 字下げ\tの行"]}]},
            {"month": "2026-11", "title": "月のまとめ 2026 年 11 月", "sections": [{"title": "この月の流れ", "lines": ["- 見本"]}]},
            {"month": "2026-13", "title": "おかしな月", "sections": [{"title": "x", "lines": ["- y"]}]},
            {"month": "2026-11", "title": "同じ月の 2 つ目", "sections": [{"title": "x", "lines": ["- y"]}]},
            {"month": "2026-09", "title": "節の無い月", "sections": "節ではない"},
        ],
        "years": [{"year": "2026", "title": "年のまとめ 2026 年",
                   "sections": [{"title": "月ごとの流れ", "lines": ["### 5 月のまとめ", "- 見本の月"]}]},
                  {"year": "26", "title": "おかしな年", "sections": [{"title": "x", "lines": ["- y"]}]}],
        "met": {
            "recent": [
                {"day": "2026-10-28", "person": "見本B", "kind": "通話・オンライン", "where": "", "what": "通話", "talk": "", "sure": False},
                {"day": "2026-11-02", "person": "見本B", "kind": "会った", "where": "見本の店", "what": "昼", "talk": "見本の話",
                 "sure": "確か"},
                {"day": "2026-10-30", "person": "見本A", "kind": "会った", "where": "見本の店", "what": "食事", "talk": "見本の話",
                 "sure": True},
                {"day": "2026-10-31", "person": "見本C", "kind": "会っていない", "what": "x", "sure": True},
                {"day": "2026-02-30", "person": "見本D", "kind": "会った", "what": "x", "sure": True},
                {"day": "2026-10-29", "person": "", "kind": "会った", "what": "x", "sure": True},
            ],
            "by_month": [{"month": "2026-10", "met_days": 1, "online_days": 1, "people": ["見本A", "見本B", 3]},
                         {"month": "2026-11", "met_days": 1, "people": ["見本B"]},
                         {"month": "2026-12", "met_days": 99, "online_days": 0, "people": []}],
        },
    }


def check_absent() -> int:
    failed = 0
    failed += say(pages.read_summaries(mother("none")).get("available") is False, "まとめ: 写しが無ければ available false")
    failed += say(pages.read_summaries(mother("broken", raw="{こわれた")).get("available") is False, "まとめ: 読めなければ available false")
    failed += say(pages.read_summaries(mother("list", data=[1, 2])).get("available") is False, "まとめ: 形が違えば available false")
    failed += say(pages.read_summaries(mother("other", data={"items": []})).get("available") is False,
                  "まとめ: months・years・met のどれも無ければ available false")
    return failed


def check_months_years() -> int:
    failed = 0
    got = pages.read_summaries(mother("full", data=sample()))
    failed += say(got.get("available") is True and got.get("version") == 1 and got.get("generated_at") == "2026-12-05T15:00:00+09:00",
                  "まとめ: 読めたら available true・版・作った時刻")
    months = got.get("months") or []
    failed += say([m["month"] for m in months] == ["2026-11", "2026-10"],
                  f"まとめ: おかしな月・同じ月の 2 つ目・節の無い月を落とし、新しい順 {[m['month'] for m in months]}")
    oct_ = months[1] if len(months) > 1 else {}
    titles = [s["title"] for s in oct_.get("sections") or []]
    failed += say(titles == ["この月の流れ", "会った人", "長い行"], f"まとめ: 題の無い節・行の無い節は落とす {titles}")
    long_ = (oct_.get("sections") or [{}, {}, {}])[-1].get("lines") or []
    failed += say(len(long_) == 2 and len(long_[0]) == pages.NOTE_LINE and long_[1] == "  - 字下げ の行",
                  "まとめ: 長い行は切り・文でない行は落とし・頭の空白（字下げ）は残す")
    failed += say((oct_.get("sections") or [{}, {}])[1].get("lines") == ["| 人 | 会った日 |", "| 見本A | 1 |"],
                  "まとめ: 表の行はそのまま")
    years = got.get("years") or []
    failed += say(len(years) == 1 and years[0]["year"] == "2026" and years[0]["sections"][0]["lines"][0] == "### 5 月のまとめ",
                  "まとめ: 年はおかしな年を落とし、小見出しの行もそのまま")
    many = {"months": [{"month": f"20{20 + i // 12:02d}-{i % 12 + 1:02d}", "title": "t",
                        "sections": [{"title": f"節{j}", "lines": [f"- {k}" for k in range(100)]} for j in range(30)]}
                       for i in range(40)]}
    got = pages.read_summaries(mother("many", data=many))
    ms = got.get("months") or []
    failed += say(len(ms) == pages.SUM_MONTHS and len(ms[0]["sections"]) == pages.SUM_SECTIONS
                  and len(ms[0]["sections"][0]["lines"]) == pages.SUM_LINES and got.get("years") == []
                  and got.get("met") == {"recent": [], "by_month": []},
                  "まとめ: 月・節・行の数を切る。無い部分は空で返す")
    return failed


def check_met() -> int:
    failed = 0
    met = pages.read_summaries(mother("met", data=sample())).get("met") or {}
    recent = met.get("recent") or []
    failed += say([(r["day"], r["person"]) for r in recent] == [("2026-11-02", "見本B"), ("2026-10-30", "見本A"), ("2026-10-28", "見本B")],
                  f"会った記録: 種類・日・人のおかしな行を落とし、新しい順 {[(r['day'], r['person']) for r in recent]}")
    failed += say([r["sure"] for r in recent] == [False, True, False],
                  "会った記録: sure は true のときだけ true（文の「確か」は通さない）")
    failed += say(all(set(r) == {"day", "person", "kind", "where", "what", "talk", "sure"} for r in recent),
                  "会った記録: 行のキー")
    bm = met.get("by_month") or []
    failed += say(bm == [{"month": "2026-11", "met_days": 1, "online_days": 0, "people": ["見本B"]},
                         {"month": "2026-10", "met_days": 1, "online_days": 1, "people": ["見本A", "見本B"]}],
                  f"会った記録: 月ごとの数（おかしな日数の月は落とす・online_days は無ければ 0） {bm}")
    return failed


def check_wiring() -> int:
    failed = 0
    failed += say("summaries" in pages.FEATURES and pages.READERS.get("/summaries") is pages.read_summaries,
                  "まとめ: features に summaries・GET /summaries の読み手")
    try:
        import mothership

        failed += say("/summaries" in mothership.GETS, "まとめ: 家の PC の GETS に /summaries")
    except ImportError as error:  # mothership が読めない環境でも、ほかは確かめる
        failed += say(False, f"mothership を読めませんでした: {error!r}")
    return failed


CHECKS = [check_absent, check_months_years, check_met, check_wiring]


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
    sys.exit(main())
