"""LINE を探すと、前後の行・2 行目からの文・呼び名の人の行が出るか（s26pmcp.search_line・askwide.names_for。2026-12-28）

    python pc/v93checks_linecontext.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の LINE には触れない（一時フォルダ・作り物の名前と文）。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import askwide  # noqa: E402
import lifelog_mcp  # noqa: E402
from v6checks import say  # noqa: E402

PEOPLE = """# 人物の対応表

## 本人

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| 見本 | 自分(me) | みほん | - | - | 本人確認 |

## 友人

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| 蒼 | - | あおい | 蒼 | - | 本人確認 |
| 見本花子 | - | はなこ | - | ハナ | 本人確認 |
| 見本ハナ | - | ハナミ | - | ハナ | 本人確認 |
"""
DAY1 = """# 2026-12-20 LINE

## あおい

- **19:00** みほん: 部屋の予約とった
- **19:01** あおい: 何時から
- **19:02** みほん: 夜の 2 時
  朝の 9 時まで
  駅の近く
- **19:03** あおい: 助かる
- **19:04** あおい: ありがとう
- **19:05** みほん: またね

## 旅の会

- **20:00** はなこ: 切符の予約した
- **20:01** あおい: 早い

## ないしょ

- **21:00** だれか: 予約のひみつ
"""
DAY2 = "# 2026-12-21 LINE\n\n## あおい\n\n- **08:00** みほん: おはよう\n"


def check() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        home, base = Path(folder) / "home", Path(folder) / "mother"
        (home / "records").mkdir(parents=True)
        for path, text in (("state/people-index.md", PEOPLE), ("archive/line/2026/12/20.md", DAY1), ("archive/line/2026/12/21.md", DAY2),
                           ("reports/line-rooms.md", "- [x] `ないしょ` — グループ\n")):
            (base / path).parent.mkdir(parents=True, exist_ok=True)
            (base / path).write_text(text, encoding="utf-8")
        real, lifelog_mcp.Tools._mother = lifelog_mcp.Tools._mother, lambda self: base
        try:
            tools = lifelog_mcp.Tools(home, None, {})
            ask = lambda q, **more: tools.call("search_line", {"query": q, **more})  # noqa: E731
            got = ask("蒼 予約")
            first = got["hits"][0] if got["hits"] else {}
            failed += say([(h["room"], h["time"]) for h in got["hits"]] == [("あおい", "19:00")], "呼び名と言葉: 本人が書いた行も、その人との部屋なら当たる")
            failed += say(first.get("after", [])[1:2] == ["19:02 みほん: 夜の 2 時\n朝の 9 時まで\n駅の近く"] and "before" not in first
                          and len(first["after"]) == 3, "前後の行: 答えの時刻（次の行の 2 行目）まで見える・部屋の始まりは越えない")
            failed += say([h["text"].count("\n") for h in ask("9 朝の")["hits"]] == [2], "2 行目からの文でも当たる")
            failed += say([len(h.get("before", [])) + len(h.get("after", [])) for h in ask("蒼 予約", around=0)["hits"]] == [0]
                          and len(ask("蒼 予約", around=20)["hits"][0]["after"]) == 5, "around で前後の行の数を変えられる（部屋の終わりは越えない）")
            whole = ask("蒼")
            failed += say([h["day"][-2:] for h in whole["hits"]] == ["21"] + ["20"] * 7 and all("before" not in h and "after" not in h for h in whole["hits"][:7]),
                          "名前だけ: その人との部屋の行と、ほかの部屋でその人が書いた行（同じ行は 2 度出さない）")
            failed += say([h["time"] for h in ask("予約")["hits"]] == ["19:00", "20:00"] and ask("予約")["excluded_rooms"] == 1
                          and "ひみつ" not in str(ask("予約", around=20)), "外すにした部屋は、前後の行にも出さない")
            failed += say(ask("ハナ")["candidates"] == ["見本花子", "見本ハナ"], "同じ呼び名の人が 2 人なら混ぜずに候補を返す")
            failed += say(len(ask("予約", limit=1)["hits"]) == 1 and ask("予約", limit=1).get("more") is True and "more" not in ask("予約"), "limit と more は今までどおり")
            failed += say(askwide.names_for(base, "蒼")[0] == {"あおい"} and askwide.names_for(base, "あ") == (set(), []),
                          "漢字 1 字の名前は引ける・かな 1 字は引かない")
            failed += say(ask("旅の会")["hits"] == [] and [h["time"] for h in ask("旅の会 切符")["hits"]] == ["20:00"], "部屋の名前は、言葉としぼるときだけ使う")
        finally:
            lifelog_mcp.Tools._mother = real
    return failed


def run_all() -> int:
    failed = check()
    print(f"v93checks_linecontext: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
