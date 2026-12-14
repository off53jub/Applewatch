"""LifeLog PC: 「記録に質問する」を母艦まで（施策 15。2026-11-13）。

POST /ask-mothership {"question": "…"（500 文字まで）} → 母艦（D:\\Lifelog）の全文検索で探して、Claude が答える。
1. Claude（軽いモデル）が、質問から探し方を 1〜4 個作る（言葉・系統・期間。お金の質問なら money）。
2. 母艦の scripts/Search-Lifelog.py を、この PC の Python 3.11 で動かす（言葉は正規表現の文字として扱う）。
   系統は Search-Lifelog.py の決まりのまま: 話した言葉（limitless・plaud・app・line・claude・digest）と記録
   （calendar・health・photos・location・work-digest）。明示したときだけの系統（state・browser など）は使わない。
   お金は Search-Lifelog.py に系統が無いので、母艦の reports/spending/（カードの利用速報と月の支出のまとめ）の行を、
   ここで言葉で探す（系統の名前は money）。
3. Claude（標準のモデル）が、見つかった抜き出しだけをもとに日本語で答え、使った抜き出しの番号を返す。
   何も見つからなければ Claude には頼まず「見つかりませんでした」と返す。
決まり: 全部で DEADLINE（約 60 秒）まで。抜き出しは 1 件 SNIPPET_MAX 文字・全部で TOTAL_MAX 文字・SNIPPETS 件まで。
答え: {"available": true, "found": bool, "answer": str,
       "sources": [{"n", "day"（YYYY-MM-DD。月のまとめは YYYY-MM）, "time", "source", "label", "text"}],
       "related": [sources と同じ形]（2026-12-14。関連候補。下の追記）,
       "searched": {"queries": int, "snippets": int, "by_source": {系統: 件数}}, "seconds": float}
Claude に頼めなければ、claude.py と同じ番号（402・403・429・502・503）と {"error"}。
記録（log.txt）には数だけを書く（質問・答え・抜き出しの中身は書かない）。母艦の中身は職場のものも含むので work=True で頼む
（家の PC の claude-config.json の "work": false なら 403）。

2026-11-15（強化案 42・48）:
- 言葉で探す（Search-Lifelog.py）のと同時に、母艦の文の意味の索引（mothersearch.py。LINE・PLAUD・家の PC の会話のまとめ・
  1日と週のまとめ）も、質問の文そのもので探す。言葉で探した行が、意味で見つけたまとまりの中に入っていれば、行のほうは落とす
  （同じものを 2 回渡さない）。抜き出しの長さの上限はそのまま（意味のまとまりは 1 件 SEMANTIC_SNIPPET_MAX 文字まで）。
- 探し方の Claude が、質問が人・欲しい物・決めごと・本人のことについてかを topics で返す。そのときは、
  state/WISHLIST.md・state/DECISIONS.md・state/profile.md・people/*.md のうち**質問に意味の近い節だけ**を足す
  （意味の索引が使えないときは、探し方の言葉を含む節だけ）。ファイルを丸ごと渡すことはしない。
- 答えの sources の 1 件に、省略できる "path"（母艦の中の場所）が付くことがある。searched に "semantic"（意味で見つけて
  渡した数）と "topics" が付く。

2026-11-28（s36。担当 p。取り決め K36-4。名前と形を変えない）:
- 体に省ける "scope": "all"|"work"（省けば all＝今のまま。ほかの値は 400）。features に "askwork"（"askmother" と同じ決まり）。
- work のときは、母艦の仕事の材料を先に引いて、言葉で探した行より前に Claude へ渡す: 仕事の台帳（state/s25l_work_ledger.json）・
  K2（state/work_for_app.json の 案件の項目・今日の一覧・決まったこと）・項目の時刻と人（state/s32_work_items.json）・
  テストケースと不具合（state/s36_for_app.json の cases・bugs）。質問の言葉・探し方の言葉・「待ち」「決まった」などの
  言い方で選ぶ（規則・0 円。WORK_K 件まで）。
- 答えの sources の形は今のまま。仕事の材料から来た 1 件には、省ける "who"（だれ。分かるときだけ）・"via"
  （"summary"＝仕事のまとめ・"voice"＝声の記録から・"table"＝表の写真から・"other"）・"ref"（W-<数>）が付く。
  searched に省ける "scope" と "work"（渡した仕事の材料の数）が付く。
- Claude の purpose は "askmother.s36-work.plan"・"askmother.s36-work.answer"（"askmother" の前方一致の上限の中）。
  そのうえで、この中でも 1 日 WORK_DAILY_MAX 回（仮）まで。超えたら 409 {"error", "purpose_off": "daily_cap"}。
- 職場の中身はこの PC と端末の中だけ（と、もとからの Claude）。記録（log.txt）には数だけ。

2026-12-14（外部レビューの「先に直す 2」と「合わせて直す点」）:
- "found" はいつも bool（答えあり＝true）。前は、出どころの音声を探した最後の結果（null か音声の場所）で上書きされていた。
  音声の場所は今までどおり、出どころの 1 件ごとの省ける "audio"（audioclip.locate の答え）にだけ入る。
- "sources"（もとにした記録）は、Claude が返した番号（used）を確かめられたものだけ。番号が無い・どれも範囲の外のときは空。
- 新しいキー "related"（関連候補）: 答えがあるのに確かめられる番号が 1 つも無いとき、渡した抜き出しの先頭 RELATED_MAX 件
  （前はこれが "sources" に入っていた）。形は "sources" の 1 件と同じ（省ける "audio" も付く）。ほかのときは空の配列。
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Callable, Iterable

import audioclip  # 2026-11-16（強化案 130）: 答えの出どころから元の音声へ
import claude
import mothersearch
import motherquery  # 2026-11-16（強化案 129）: 場所・年表・約束・ページを絞って引く
import mothership
import s27pwork  # s36 K36-4: 母艦の state を読む決まり（大きさの上限・壊れたら読まない・同じ更新時刻なら読み直さない）

POSTS = ("/ask-mothership",)
FEATURE = "askmother"
BODY_LIMIT = 8192
QUESTION_MAX = 500
DEADLINE = 60.0
PLAN_TIMEOUT = 15.0
SEARCH_TIMEOUT = 25.0
ANSWER_MIN = 10.0               # 答えを作るのに残しておく秒
QUERIES = 4
WORDS = 3
SEARCH_LIMIT = 30               # 1 つの探し方で受け取る数（Search-Lifelog.py の --limit）
SNIPPET_MAX = 240
CONTEXT_MAX = 120
SNIPPETS = 60
TOTAL_MAX = 14_000
MONEY_LIMIT = 30
DEFAULT_DAYS = 90
SOURCES = ("limitless", "plaud", "app", "line", "claude", "digest",
           "calendar", "health", "photos", "location", "work-digest")
LABELS = {"limitless": "録音（Limitless）", "plaud": "PLAUD", "plaud-whisper": "PLAUD", "app": "アプリの記録",
          "line": "LINE", "claude": "Claude との会話", "digest": "1日のまとめ", "calendar": "予定", "health": "体調",
          "photos": "写真", "location": "場所", "work-digest": "仕事のまとめ", "money": "お金",
          "lookup": "母艦の一覧（場所・年表・約束・ページ）",
          "work-ledger": "仕事の台帳", "work-k2": "仕事の画面", "work-items": "仕事のまとめの項目",
          "work-cases": "テストケースの表", "work-bugs": "不具合の一覧",
          **{k: v for k, v in mothersearch.LABELS.items() if k not in ("line", "plaud", "digest")}}
# 2026-11-15（強化案 42・48）: 意味で探す
SEMANTIC_K = 12                 # 会話・まとめから意味で取る数
SEMANTIC_SOURCES = ("line", "plaud", "lifelog-pc", "digest", "weekly", "timeline", "calendar", "photo-notes")
TOPIC_K = 6                     # 人・欲しい物・決めごと・本人のことから取る数
SEMANTIC_SNIPPET_MAX = 400
TOPICS = ("person", "wish", "decision", "self", "place")
TOPIC_SOURCES = {"person": ("people", "profile"), "wish": ("wishlist",), "decision": ("decisions",), "self": ("profile",),
                 "place": ("places", "places-index")}
# 2026-11-16（強化案 129）: 探し方の Claude が頼める「絞って引く」道具（母艦のファイルを読むだけ。motherquery.py）
LOOKUPS = ("where_at", "day_timeline", "by_place", "promises", "person_page", "place_page")
LOOKUP_MAX = 3
LOOKUP_ROWS = 24
TOPIC_FILES = {"wishlist": "state/WISHLIST.md", "decisions": "state/DECISIONS.md", "profile": "state/profile.md"}
# 試すとき（v14checks_search）は、ここを作り物に替える。None なら mothersearch.INDEX（lifelog_pc.py が始めたもの）
SEMANTIC: Callable | None = None
PLAN_PURPOSE = "askmother.plan"
ANSWER_PURPOSE = "askmother.answer"
NOT_FOUND = "母艦の記録（LINE・写真・予定・お金など）には、合うものが見つかりませんでした。"
RELATED_MAX = 8                 # 2026-12-14: 番号を確かめられなかったときの「関連候補」の数（前は sources に入れていた数）

# 2026-11-28（s36 K36-4）: 仕事の質問
SCOPES = ("all", "work")
WORK_FEATURE = "askwork"
WORK_PLAN_PURPOSE = "askmother.s36-work.plan"
WORK_ANSWER_PURPOSE = "askmother.s36-work.answer"
WORK_DAILY_MAX = 20             # 仮: 仕事の質問は 1 日 20 回まで（"askmother" の上限の中で、さらに）
WORK_K = 30                     # 渡す仕事の材料の数
WORK_LEDGER = Path("state") / "s25l_work_ledger.json"
WORK_K2 = Path("state") / "work_for_app.json"
WORK_ITEMS = Path("state") / "s32_work_items.json"
WORK_S36 = Path("state") / "s36_for_app.json"
WORK_READ_MAX = 8 * 1024 * 1024
WORK_SOURCES = {"work-ledger": "仕事の台帳", "work-k2": "仕事の画面", "work-items": "仕事のまとめの項目",
                "work-cases": "テストケースの表", "work-bugs": "不具合の一覧"}
VIA = {"summary": "まとめ", "voice": "声", "table": "表の写真", "other": "ほか"}
WORK_KIND_LABEL = {"homework": "宿題", "decided": "決まったこと", "open": "開いている話", "issue": "課題"}
WORK_EXTRA_KEYS = ("who", "who_guess", "via", "ref")
WORK_INTENTS = (
    (("待ち", "待って", "ボール", "誰が", "だれが"), "waiting"),
    (("決ま", "決定", "決め", "合意"), "decided"),
    (("宿題", "やること", "頼まれ", "タスク", "対応"), "homework"),
    (("不具合", "バグ", "障害", "起票", "チケット"), "bugs"),
    (("テスト", "ケース", "残り", "見込み", "進み", "進捗", "エビデンス", "終わる"), "cases"),
)
HIRAGANA = re.compile(r"[\u3041-\u309f]+")
WORK_ANSWER_RULES = (
    "- source が work- で始まるものは、仕事の材料です（work-ledger＝仕事の台帳・work-k2＝仕事の画面・work-items＝仕事のまとめの項目・"
    "work-cases＝テストケースの表・work-bugs＝不具合の一覧）。who はだれ（分かるときだけ。who_guess は推定）、"
    "via は出どころ（summary＝仕事のまとめ・voice＝声の記録から・table＝表の写真から）、ref は台帳の番号です。\n"
    "- 仕事の材料を使ったときは、答えの文に、いつ（日）・だれ・まとめか声か を添えます。who が無ければ、だれかは書きません。\n"
)

DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
HEADER = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\S+)\s+\(([A-Za-z0-9_-]+)\)$")
CARD_ROW = re.compile(r"^\|\s*(\d{2})-(\d{2})\s+(\d{2}:\d{2})\s*\|(.*)\|\s*$")

# 試すとき（v12checks_promises）は、ここを作り物に替える（本物の母艦・Python を動かさない）
RUN: Callable | None = None

PLAN_SYSTEM = (
    "あなたは、本人の記録（会話・LINE・予定・写真・体調・場所・お金）を探す係です。質問から、全文検索の探し方を作ります。\n"
    "入力は JSON で、question（質問）と today（今日の日付）があります。\n"
    "決まり:\n"
    "- queries は 1〜4 個。words は、その行に全部が含まれているはずの短い言葉（1〜3 個。名前・物・場所・できごとの言葉）。"
    "同じ意味の別の言い方は、別の query にします。\n"
    "- sources は探す系統で、次の中から選びます（空なら全部）: limitless・plaud・app（アプリの会話の記録）・line・"
    "claude（Claude との会話）・digest（1日のまとめ）・calendar（予定）・health（体調）・photos（写真）・"
    "location（場所）・work-digest（仕事のまとめ）。\n"
    "- from・to は探す期間（YYYY-MM-DD）。質問に期間が無ければ空にします。\n"
    "- お金（買い物・支払い・使った額）の質問なら money を true にし、money_words にお店や品物の言葉を入れます"
    "（言葉が無ければ空）。\n"
    "- topics は、質問が次のどれについてか（当てはまるものだけ。無ければ空）: person（特定の人のこと・人との関係）・"
    "wish（欲しい物・買いたい物）・decision（決めたこと・方針）・self（本人の好み・暮らし・体のこと）・place（場所・行った所）。\n"
    "- lookups は、言葉では探しにくい質問に使う絞り込みの道具（0〜3 個。要らなければ空）。tool は where_at（day と time で、その時どこにいたか）・"
    "day_timeline（day の 1 日の年表）・by_place（name の場所にいた日。from・to で期間）・promises（name を含む約束・宿題。name が空なら全部）・"
    "person_page（name の人のページ）・place_page（name の場所のページ）。使わない項目は空文字にします。\n"
    "- 答えは JSON だけです。"
)
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "queries": {"type": "array", "items": {
            "type": "object",
            "properties": {"words": {"type": "array", "items": {"type": "string"}},
                           "sources": {"type": "array", "items": {"type": "string", "enum": list(SOURCES)}},
                           "from": {"type": "string"}, "to": {"type": "string"}},
            "required": ["words", "sources", "from", "to"], "additionalProperties": False}},
        "money": {"type": "boolean"},
        "money_words": {"type": "array", "items": {"type": "string"}},
        "topics": {"type": "array", "items": {"type": "string", "enum": list(TOPICS)}},
        "lookups": {"type": "array", "items": {
            "type": "object",
            "properties": {"tool": {"type": "string", "enum": list(LOOKUPS)}, "name": {"type": "string"},
                           "day": {"type": "string"}, "time": {"type": "string"},
                           "from": {"type": "string"}, "to": {"type": "string"}},
            "required": ["tool", "name", "day", "time", "from", "to"], "additionalProperties": False}},
    },
    "required": ["queries", "money", "money_words", "topics", "lookups"], "additionalProperties": False,
}
ANSWER_SYSTEM = (
    "あなたは、本人の記録から見つかった抜き出しだけをもとに、質問に日本語で答える係です。\n"
    "入力は JSON で、question（質問）・today（今日）・snippets（抜き出し。番号 n・日 day・時刻 time・系統 source・"
    "文 text・前後の文 context）があります。\n"
    "決まり:\n"
    "- 抜き出しに書いてあることだけで答えます。書いていないことは推測で足しません。分からなければ、分からないと書きます。\n"
    "- 答えの文の中で、もとにした抜き出しを [番号] で示します。日付と、どこの記録か（LINE・予定・写真・お金 など）も添えます。\n"
    "- 時刻の前に + が付いたものは、録音を始めてからの時間で、時刻ではありません。\n"
    "- source が wishlist（欲しい物リスト）・decisions（決めごと）・profile（本人のこと）・people（人のノート）のものは、"
    "今の状態をまとめた覚え書きで、day はファイルを直した日です（その日に起きたことではありません）。\n"
    "- 話し手の名前は推定で、間違っていることがあります。\n"
    "- source が lookup のものは、母艦の一覧（滞在・年表・約束・人や場所のページ）から読み出した行です。\n"
    "- 答えは 600 文字まで。used は答えに使った抜き出しの番号、found は質問に答えられる抜き出しがあったか。\n"
    "- 答えは JSON だけです。"
)
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "used": {"type": "array", "items": {"type": "integer"}},
                   "found": {"type": "boolean"}},
    "required": ["answer", "used", "found"], "additionalProperties": False,
}


# MARK: - 場所


def script_path(config: dict) -> Path:
    return mothership.home(config) / "scripts" / "Search-Lifelog.py"


def python_path(config: dict) -> Path:
    """母艦のスクリプトを動かす Python（config.json の "mothership_python"。無ければこの利用者の Python 3.11）。
    LifeLogPC.exe 自身（sys.executable）は Python ではないので使わない"""
    value = str(config.get("mothership_python") or os.environ.get("LIFELOG_MOTHERSHIP_PYTHON") or "").strip()
    if value:
        return Path(value)
    return Path.home() / "AppData" / "Local" / "Programs" / "Python" / "Python311" / "python.exe"


def available(config: dict) -> bool:
    try:
        return claude.available() and script_path(config).is_file() and (RUN is not None or python_path(config).is_file())
    except OSError:
        return False


def features(config: dict) -> list[str]:
    return [FEATURE, WORK_FEATURE] if available(config) else []


# MARK: - 探し方


def valid_day(text) -> str | None:
    if not isinstance(text, str) or not DAY.fullmatch(text.strip()):
        return None
    try:
        datetime.date.fromisoformat(text.strip())
    except ValueError:
        return None
    return text.strip()


def clean_words(words) -> list[str]:
    out: list[str] = []
    for word in words if isinstance(words, list) else []:
        word = re.sub(r"\s+", "", str(word or ""))[:30]
        if word and word not in out:
            out.append(word)
    return out[:WORDS]


def parse_plan(data, today: datetime.date) -> dict:
    """Claude の探し方を確かめる。{"queries": [{"pattern", "words", "sources", "from", "to"}], "money", "money_words"}"""
    plan = {"queries": [], "money": False, "money_words": []}
    if not isinstance(data, dict):
        return plan
    default_from = (today - datetime.timedelta(days=DEFAULT_DAYS)).isoformat()
    seen = set()
    for query in data.get("queries") or []:
        if not isinstance(query, dict):
            continue
        words = clean_words(query.get("words"))
        if not words:
            continue
        sources = [s for s in query.get("sources") or [] if s in SOURCES]
        frm = valid_day(query.get("from")) or default_from
        to = valid_day(query.get("to")) or today.isoformat()
        if frm > to:
            frm, to = to, frm
        pattern = " ".join(re.escape(w) for w in words)
        key = (pattern, tuple(sources), frm, to)
        if key in seen:
            continue
        seen.add(key)
        plan["queries"].append({"pattern": pattern, "words": words, "sources": list(dict.fromkeys(sources)),
                                "from": frm, "to": to})
        if len(plan["queries"]) >= QUERIES:
            break
    plan["money"] = data.get("money") is True
    plan["money_words"] = clean_words(data.get("money_words"))
    return plan


def parse_topics(data) -> list[str]:
    """探し方の答えの topics（知らないものは落とす）"""
    if not isinstance(data, dict) or not isinstance(data.get("topics"), list):
        return []
    return [t for t in dict.fromkeys(data["topics"]) if t in TOPICS]


def parse_lookups(data, today: datetime.date) -> list[dict]:
    """探し方の答えの lookups を確かめる（知らない道具・おかしな日付は捨てる。LOOKUP_MAX 個まで）"""
    out: list[dict] = []
    for item in (data.get("lookups") if isinstance(data, dict) else None) or []:
        if not isinstance(item, dict) or item.get("tool") not in LOOKUPS:
            continue
        entry = {"tool": item["tool"], "name": re.sub(r"\s+", " ", str(item.get("name") or "")).strip()[:40],
                 "day": valid_day(item.get("day")) or "", "time": str(item.get("time") or "").strip()[:5],
                 "from": valid_day(item.get("from")) or "", "to": valid_day(item.get("to")) or ""}
        tool = entry["tool"]
        if tool in ("where_at", "day_timeline") and not entry["day"]:
            continue
        if tool == "where_at" and not re.fullmatch(r"\d{1,2}:\d{2}", entry["time"]):
            continue
        if tool in ("by_place", "person_page", "place_page") and not entry["name"]:
            continue
        if entry not in out:
            out.append(entry)
        if len(out) >= LOOKUP_MAX:
            break
    return out


def run_lookups(base: Path, lookups: list[dict], include_conversations: bool = False) -> list[dict]:
    """lookups を母艦のファイルから読み、抜き出しの形（source は lookup）にする。読めなければ空"""
    out: list[dict] = []

    def add(day: str, moment: str, text: str, path: str = "") -> None:
        text = str(text or "").strip()
        if text:
            out.append({"day": day or "", "time": moment or "", "source": "lookup", "text": text, "context": [],
                        "path": path, "limit": SEMANTIC_SNIPPET_MAX})

    for q in lookups:
        try:
            tool = q["tool"]
            if tool == "where_at":
                got = motherquery.where_at(base, q["day"], q["time"])
                for s in got["here"] or [x for x in (got.get("before"), got.get("after")) if x]:
                    add(q["day"], s["time"], f"{q['time']} ごろの滞在の記録: {s.get('place') or s['text']}"
                        f"（{s['time']}〜{s.get('end', '')}）")
            elif tool == "day_timeline":
                got = motherquery.day_timeline(base, q["day"], include_conversations=include_conversations, limit=LOOKUP_ROWS)
                for r in got["rows"]:
                    add(q["day"], r["time"], f"[{r['lane']}] {r.get('place', '')} {r['text']}".replace("  ", " "))
            elif tool == "by_place":
                got = motherquery.by_place(base, q["name"], q["from"] or None, q["to"] or None, limit=LOOKUP_ROWS)
                for r in got["hits"]:
                    add(r["day"], r["time"], f"{r.get('place') or r['text']}（{r['time']}〜{r.get('end', '')}）")
            elif tool == "promises":
                got = motherquery.promises(base, q["name"] or None, limit=LOOKUP_ROWS)
                for item in got["items"]:
                    add("", "", f"約束・宿題: {item}", "state/TODO.md")
            elif tool in ("person_page", "place_page"):
                got = (motherquery.person_page if tool == "person_page" else motherquery.place_page)(base, q["name"])
                if got.get("found"):
                    add("", "", got["text"][:SEMANTIC_SNIPPET_MAX], ("people/" if tool == "person_page" else "places/") + got["name"] + ".md")
        except (ValueError, OSError, KeyError):
            continue
    return out[:SNIPPETS]


def explicit_range(data) -> tuple[str | None, str | None]:
    """Claude が期間を書いたときだけ、その期間（意味で探すのは、期間が無ければ全部の日から）"""
    days_from, days_to = [], []
    for query in (data.get("queries") or []) if isinstance(data, dict) else []:
        if isinstance(query, dict):
            if valid_day(query.get("from")):
                days_from.append(valid_day(query.get("from")))
            if valid_day(query.get("to")):
                days_to.append(valid_day(query.get("to")))
    frm = min(days_from) if days_from else None
    to = max(days_to) if days_to else None
    if frm and to and frm > to:
        frm, to = to, frm
    return frm, to


# MARK: - 母艦の全文検索


def parse_output(text: str) -> list[dict]:
    """Search-Lifelog.py の出力を {"day", "time", "source", "text", "context"} にする"""
    hits: list[dict] = []
    current: dict | None = None
    for raw in ANSI.sub("", text or "").splitlines():
        line = raw.rstrip()
        header = HEADER.match(line.strip())
        if header:
            current = {"day": header.group(1), "time": "" if header.group(2) == "--:--" else header.group(2),
                       "source": header.group(3), "text": "", "context": []}
            hits.append(current)
            continue
        if current is None:
            continue
        if line.startswith("  ★ "):
            current["text"] = line[4:].strip()
        elif line.startswith("    ") and line.strip():
            current["context"].append(line.strip())
        elif line.startswith("---"):
            current = None
    return [h for h in hits if h["text"]]


def run_search(config: dict, query: dict, timeout: float) -> list[dict]:
    """1 つの探し方で Search-Lifelog.py を動かす。動かせなければ空"""
    args = [str(python_path(config)), "-X", "utf8", str(script_path(config)), query["pattern"],
            "--from", query["from"], "--to", query["to"], "--source", ",".join(query["sources"]) or "all",
            "--limit", str(SEARCH_LIMIT), "--context", "1"]
    runner = RUN or subprocess.run
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        done = runner(args, capture_output=True, timeout=max(1.0, timeout), env=env, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    out = done.stdout
    if isinstance(out, bytes):
        out = out.decode("utf-8", errors="replace")
    return parse_output(out or "")


def _months(frm: str, to: str) -> list[str]:
    a, b = datetime.date.fromisoformat(frm), datetime.date.fromisoformat(to)
    months, y, m = [], a.year, a.month
    while (y, m) <= (b.year, b.month) and len(months) < 24:
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def money_lines(base: Path, frm: str, to: str, words: list[str]) -> list[dict]:
    """母艦の reports/spending/ の行（カードの利用速報の明細と、月の支出のまとめ）。words があれば、どれかを含む行だけ"""
    found: list[dict] = []
    for month in _months(frm, to):
        card = base / "reports" / "spending" / "card" / f"{month}.md"
        try:
            text = card.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            text = ""
        for line in text.splitlines():
            row = CARD_ROW.match(line.strip())
            if not row:
                continue
            day = f"{month[:4]}-{row.group(1)}-{row.group(2)}"
            if not (frm <= day <= to):
                continue
            cells = [c.strip() for c in row.group(4).split("|")]
            body = " / ".join(c for c in cells if c and c not in ("—", "-"))
            if words and not any(w in body for w in words):
                continue
            found.append({"day": day, "time": row.group(3), "source": "money", "text": "カード: " + body, "context": []})
        report = base / "reports" / "spending" / f"{month}.md"
        try:
            text = report.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            text = ""
        section = ""
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("#"):
                section = s.lstrip("# ").strip()
                continue
            if not s or set(s) <= set("|-: ") or s.startswith(">"):
                continue
            if words and not any(w in s for w in words):
                continue
            if not words and section not in ("サマリ", "カテゴリ別"):
                continue
            body = " / ".join(c.strip() for c in s.strip("|").split("|") if c.strip()) if s.startswith("|") else s.lstrip("- ")
            found.append({"day": month, "time": "", "source": "money", "text": f"支出のまとめ（{section}）: {body}",
                          "context": []})
        if len(found) >= MONEY_LIMIT:
            break
    return found[:MONEY_LIMIT]


def gather(groups: list[list[dict]], ranked: Iterable[int] = ()) -> list[dict]:
    """探し方ごとの結果を、新しい日から代わる代わる取り、同じものは1つにして、長さの上限まで。
    ranked の番号の組は、並べ替えない（意味で探した結果は近い順のまま）。1 件の長さは hit の "limit"（無ければ SNIPPET_MAX）"""
    keep_order = set(ranked)
    ordered = [list(g) if i in keep_order else sorted(g, key=lambda h: (h["day"], h["time"]), reverse=True)
               for i, g in enumerate(groups)]
    picked: list[dict] = []
    seen: set[tuple] = set()
    total = 0
    index = 0
    while len(picked) < SNIPPETS and any(index < len(g) for g in ordered):
        for group in ordered:
            if index >= len(group):
                continue
            hit = group[index]
            key = (hit["day"], hit["time"], hit["text"][:80])
            if key in seen:
                continue
            seen.add(key)
            text = hit["text"][:min(int(hit.get("limit") or SNIPPET_MAX), SEMANTIC_SNIPPET_MAX)]
            context = [c[:CONTEXT_MAX] for c in hit.get("context") or []][:2]
            size = len(text) + sum(len(c) for c in context) + 40
            if total + size > TOTAL_MAX:
                return picked
            total += size
            snippet = {"n": len(picked) + 1, "day": hit["day"], "time": hit["time"], "source": hit["source"],
                       "text": text, "context": context}
            if hit.get("path"):
                snippet["path"] = str(hit["path"])[:200]
            for extra in WORK_EXTRA_KEYS:  # s36 K36-4: 仕事の材料の だれ・出どころ・番号（ほかの系統には無い）
                if hit.get(extra):
                    snippet[extra] = str(hit[extra])[:80]
            picked.append(snippet)
            if len(picked) >= SNIPPETS:
                break
        index += 1
    return picked


# MARK: - 意味で探す（2026-11-15。強化案 42・48）


def semantic_search() -> Callable | None:
    """意味で探す口（search(問い, k, sources, frm, to)）。使えなければ None"""
    if SEMANTIC is not None:
        return SEMANTIC
    index = mothersearch.INDEX
    try:
        if index is not None and index.ready():
            return index.search
    except Exception:  # noqa: BLE001 — 使えなければ、言葉だけで探す
        return None
    return None


def semantic_hits(search: Callable, question: str, sources: Iterable[str], k: int,
                  frm: str | None = None, to: str | None = None) -> list[dict]:
    """意味で探した結果を、抜き出しの形（day・time・source・text・path・limit）にする。動かなければ空"""
    try:
        found = search(question, k=k, sources=list(sources), frm=frm, to=to) or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for hit in found:
        if not isinstance(hit, dict) or not str(hit.get("text") or "").strip():
            continue
        label = str(hit.get("label") or "").strip()
        text = str(hit["text"]).strip()
        out.append({"day": str(hit.get("day") or ""), "time": str(hit.get("time") or ""),
                    "source": str(hit.get("source") or "semantic"),
                    "text": (f"[{label}] " if label else "") + text, "context": [],
                    "path": str(hit.get("path") or ""), "limit": SEMANTIC_SNIPPET_MAX, "semantic": True})
    return out


def topic_sections(base: Path, topics: list[str], words: list[str]) -> list[dict]:
    """意味の索引が使えないときの代わり: 欲しい物リスト・決めごと・本人のこと・人のノートのうち、
    探し方の言葉を含む節だけ（ファイルの丸ごとは渡さない）"""
    if not topics or not words:
        return []
    sources = {s for t in topics for s in TOPIC_SOURCES.get(t, ())}
    files: list[tuple[str, Path]] = [(s, base / TOPIC_FILES[s]) for s in sorted(sources) if s in TOPIC_FILES]
    if "people" in sources and (base / "people").is_dir():
        files += [("people", p) for p in sorted((base / "people").glob("*.md"))]
    if "places" in sources and (base / "places").is_dir():
        files += [("places", p) for p in sorted((base / "places").glob("*.md"))]
    out: list[dict] = []
    for source, path in files:
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            day = datetime.date.fromtimestamp(path.stat().st_mtime).isoformat()
        except OSError:
            continue
        for chunk in mothersearch.chunks_for(source, path, text):
            if any(w in chunk["text"] or w in chunk["label"] for w in words):
                out.append({"day": day, "time": "", "source": source,
                            "text": (f"[{chunk['label']}] " if chunk["label"] else "") + chunk["text"], "context": [],
                            "path": path.relative_to(base).as_posix(), "limit": SEMANTIC_SNIPPET_MAX})
                if len(out) >= TOPIC_K:
                    return out
    return out


def _core(text: str) -> str:
    """比べるための文（頭の [見出し] と箇条書きの印と空白を落とす）"""
    text = re.sub(r"^(\[[^\]]*\]\s*)+", "", text.strip())
    text = re.sub(r"^[-*]\s+", "", text)
    text = mothersearch.WIKI.sub(lambda m: m.group(2) or m.group(1), text).replace("**", "")
    return re.sub(r"\s+", "", text)


def dedupe(groups: list[list[dict]], semantic_groups: list[list[dict]]) -> list[list[dict]]:
    """言葉で探した行のうち、同じ日の意味のまとまり（渡す長さに切ったもの）の中に入っているものは落とす"""
    covered: dict[str, list[str]] = {}
    for group in semantic_groups:
        for hit in group:
            covered.setdefault(hit["day"], []).append(_core(hit["text"][:SEMANTIC_SNIPPET_MAX]))
    out = []
    for group in groups:
        kept = []
        for hit in group:
            core = _core(hit["text"])[:60]
            if core and len(core) >= 6 and any(core in c for c in covered.get(hit["day"], [])):
                continue
            kept.append(hit)
        out.append(kept)
    return out


# MARK: - 仕事の材料（2026-11-28。s36 K36-4）


def _wnorm(text) -> str:
    """比べるための形（全角半角・大文字小文字をそろえ、空白と区切りの記号を落とす。カタカナはそのまま）"""
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\s・･/\\\-‐‑–—_()\[\]{}「」『』【】〔〕、。,.:;!?#'\"＃？！]+", "", text)


def _grams(text: str) -> set[str]:
    """2 字の組（ひらがなだけの組は落とす。「した」「こと」で当たらないように）"""
    return {text[i:i + 2] for i in range(len(text) - 1) if not HIRAGANA.fullmatch(text[i:i + 2])}


def via_of(source) -> str:
    """仕事の台帳・K2 の出どころの文 → summary（仕事のまとめ）・voice（声）・other"""
    text = str(source or "")
    if text.startswith("仕事のまとめ") or text.startswith("work-digest"):
        return "summary"
    if text.startswith("lifelog-pc") or text.startswith("PLAUD") or "議事録" in text or text.startswith("声"):
        return "voice"   # 頼まれごと帳（議事録から）は PLAUD の議事録から＝声とみなす（仮）
    return "other"


def _time_of(source) -> str:
    found = re.search(r"\d{4}-\d{2}-\d{2} (\d{2}:\d{2})", str(source or ""))
    return found.group(1) if found else ""


def _wtext(value, n: int = SNIPPET_MAX) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:n]


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _work_rows(base: Path) -> list[dict]:
    """母艦の仕事の材料を、抜き出しの形の候補にする（読めないファイルは飛ばす）。tags は選ぶための印"""
    rows: list[dict] = []
    s32, _ = s27pwork._load(base, WORK_ITEMS, WORK_READ_MAX)
    s32_days = (s32 or {}).get("days") if isinstance((s32 or {}).get("days"), dict) else {}
    at_who: dict[tuple[str, str], tuple[str, str]] = {}
    for day, items in s32_days.items():
        for item in _list(items):
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                at_who[(str(day), _wnorm(item["text"]))] = (str(item.get("at") or ""), str(item.get("who") or ""))

    def add(source: str, day, moment, text, who=None, via="other", ref=None, kind=None, tags=(), who_guess=None,
            case=None) -> None:
        body = _wtext(text)
        if not body:
            return
        day = str(day or "")
        extra = at_who.get((day, _wnorm(text if isinstance(text, str) else "")))
        if extra:
            moment = moment or extra[0]
            who = who or extra[1] or None
        label = WORK_KIND_LABEL.get(str(kind or ""), "")
        head = "".join(f"[{x}] " for x in (label, _wtext(case, 40)) if x)
        rows.append({"day": day if valid_day(day) else "", "time": str(moment or "")[:5], "source": source,
                     "text": head + body, "context": [], "who": _wtext(who, 40) or None,
                     "who_guess": _wtext(who_guess, 40) or None, "via": via, "ref": _wtext(ref, 20) or None,
                     "kind": str(kind or ""), "tags": {t for t in tags if t}, "key": _wnorm(body)[:60]})

    ledger, _ = s27pwork._load(base, WORK_LEDGER, WORK_READ_MAX)
    for item in _list((ledger or {}).get("items")):
        if not isinstance(item, dict) or item.get("merged_into"):
            continue
        text = item.get("text")
        if item.get("closed") and isinstance(text, str):
            text = f"{text}（閉じた）"
        add("work-ledger", item.get("day"), _time_of(item.get("source")), text, item.get("who"), via_of(item.get("source")),
            item.get("ref"), item.get("kind"), (item.get("kind"),), case=item.get("case"))
    k2, _ = s27pwork._load(base, WORK_K2, WORK_READ_MAX)
    k2 = k2 or {}
    names = {p.get("id"): p.get("name") for p in _list(k2.get("projects")) if isinstance(p, dict)}

    def add_item(item, tags=()) -> None:
        if isinstance(item, dict):
            add("work-k2", item.get("day"), item.get("time"), item.get("text"), item.get("who"), via_of(item.get("src")),
                item.get("ref"), item.get("kind"), (item.get("kind"),) + tuple(tags), item.get("who_guess"),
                names.get(item.get("project_id")))

    today = k2.get("today") if isinstance(k2.get("today"), dict) else {}
    for part in ("waiting_on_me", "waiting_on_others", "stuck_by_me", "homework"):
        for item in _list(today.get(part)):
            add_item(item, ("waiting",) if part.startswith("waiting") or part == "stuck_by_me" else ())
    for p in _list(k2.get("projects")):
        if isinstance(p, dict):
            for part in ("items", "timeline"):
                for item in _list(p.get(part)):
                    add_item(item)
    for item in _list(k2.get("decisions")):
        if isinstance(item, dict):
            add("work-k2", item.get("day"), "", item.get("text"), item.get("who"), "other", None, "decided", ("decided",))
    for day, items in s32_days.items():
        for item in _list(items):
            if isinstance(item, dict):
                add("work-items", day, item.get("at"), item.get("text"), item.get("who"), "summary")
    s36, _ = s27pwork._load(base, WORK_S36, WORK_READ_MAX)

    def number(value) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    cases = (s36 or {}).get("cases")
    if isinstance(cases, dict):
        as_of = cases.get("as_of")
        parts = [f"{label} {cases.get(key)}" for key, label in (("total", "全"), ("done", "済"), ("ng", "不可"),
                                                               ("waiting", "待ち"), ("left", "残り"))
                 if number(cases.get(key))]
        if number(cases.get("per_day")):
            parts.append(f"1 日 {cases['per_day']}")
        if isinstance(cases.get("eta"), str):
            parts.append(f"終わる見込み {cases['eta']}（仮）")
        if parts:
            note = _wtext(cases.get("eta_note"), 120)
            add("work-cases", as_of, "", "テストケースの進み: " + "・".join(parts) + (f"。{note}" if note else ""),
                via="table", tags=("cases",))
        for area in _list(cases.get("by_area")):
            if isinstance(area, dict) and area.get("area"):
                add("work-cases", as_of, "", f"テストケースの範囲 {_wtext(area['area'], 60)}: 済 {area.get('done')} / 全 {area.get('total')}",
                    via="table", tags=("cases",))
        for miss in _list(cases.get("evidence_missing")):
            if isinstance(miss, dict) and _wtext(miss.get("text")):
                add("work-cases", as_of, "", f"エビデンスの抜け: {_wtext(miss.get('text'))}", via="table",
                    ref=miss.get("ref"), tags=("cases",))
    bugs = (s36 or {}).get("bugs")
    if isinstance(bugs, dict):
        if number(bugs.get("open")) or number(bugs.get("closed")):
            add("work-bugs", bugs.get("as_of"), "", f"不具合の数: 開いている {bugs.get('open')}・閉じた {bugs.get('closed')}",
                via="table", tags=("bugs",))
        for item in _list(bugs.get("items")):
            if isinstance(item, dict) and _wtext(item.get("text")):
                state = _wtext(item.get("state"), 20)
                add("work-bugs", item.get("day") or bugs.get("as_of"), "",
                    f"不具合 {_wtext(item.get('text'))}" + (f"（{state}）" if state else ""), item.get("who"), "table",
                    item.get("ref"), tags=("bugs",))
    return rows


def work_hits(base: Path, question: str, words: Iterable[str] = (), frm: str | None = None, to: str | None = None,
              k: int = WORK_K) -> list[dict]:
    """質問に合う仕事の材料（点の高い順・同じ点は新しい日から。同じ文は 1 つ）。規則だけ・0 円"""
    rows = _work_rows(base)
    q = _wnorm(question)
    grams = _grams(q)
    terms = [w for w in dict.fromkeys(_wnorm(w) for w in words) if len(w) >= 2]
    intents = {name for marks, name in WORK_INTENTS if any(m in question for m in marks)}
    scored: list[tuple[int, str, str, dict]] = []
    for row in rows:
        if (frm or to) and row["day"] and not ((frm or "") <= row["day"] <= (to or "9999")):
            continue
        body = _wnorm(row["text"] + " " + (row["who"] or "") + " " + (row["who_guess"] or ""))
        score = 3 * sum(1 for w in terms if w in body) + len(grams & _grams(body))
        if row["ref"] and _wnorm(row["ref"]) in q:
            score += 6
        for name, bonus in (("waiting", 3), ("decided", 3), ("homework", 3), ("bugs", 4), ("cases", 4)):
            if name in intents and name in row["tags"]:
                score += bonus
        if score <= 0:
            continue
        scored.append((score, row["day"], row["time"], row))
    scored.sort(key=lambda r: (r[0], r[1], r[2]), reverse=True)
    out: list[dict] = []
    seen: set[str] = set()
    for _, _, _, row in scored:
        key = row["key"] or row["text"]
        if key in seen:
            continue
        seen.add(key)
        out.append({x: row[x] for x in ("day", "time", "source", "text", "context", "who", "who_guess", "via", "ref")})
        if len(out) >= k:
            break
    return out


def work_cap_reached(day: str | None = None) -> bool:
    """仕事の質問の 1 日の上限（仮）に届いたか（答えの頼みの数で数える）"""
    try:
        return claude.LEDGER.day_calls(day or claude.today(), WORK_ANSWER_PURPOSE) >= WORK_DAILY_MAX
    except Exception:  # noqa: BLE001 — 数えられなければ止めない（月の上限・"askmother" の上限は claude.py が見る）
        return False


# MARK: - 質問に答える


class AskError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def ask(question: str, config: dict, log: Callable[[str], None] | None = None,
        today: datetime.date | None = None, clock: Callable[[], float] = time.monotonic,
        store=None, scope: str = "all") -> dict:
    started = clock()
    work = scope == "work"  # s36 K36-4

    def left() -> float:
        return DEADLINE - (clock() - started)

    if not script_path(config).is_file():
        raise AskError(503, "母艦の検索の道具（Search-Lifelog.py）が見つかりません")
    if work and work_cap_reached():
        raise claude.ClaudeError(claude.PURPOSE_OFF, f"仕事の質問は 1 日 {WORK_DAILY_MAX} 回までです（仮）",
                                 purpose_off="daily_cap")
    day = today or datetime.date.today()
    got = claude.call(PLAN_SYSTEM, json.dumps({"question": question, "today": day.isoformat()}, ensure_ascii=False),
                      json=True, max_tokens=800, tier="light", purpose=WORK_PLAN_PURPOSE if work else PLAN_PURPOSE,
                      work=True, schema=PLAN_SCHEMA,
                      timeout=min(PLAN_TIMEOUT, max(1.0, left())), log=log)
    plan = parse_plan(got.get("data"), day)
    topics = parse_topics(got.get("data"))
    lookups = parse_lookups(got.get("data"), day)
    sem_from, sem_to = explicit_range(got.get("data"))
    search = semantic_search()
    groups: list[list[dict]] = []
    meaning: list[dict] = []
    topical: list[dict] = []
    budget = min(SEARCH_TIMEOUT, left() - ANSWER_MIN)
    if (plan["queries"] or search is not None) and budget > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=QUERIES + 2) as pool:
            futures = [pool.submit(run_search, config, q, budget) for q in plan["queries"]]
            sem_future = pool.submit(semantic_hits, search, question, SEMANTIC_SOURCES, SEMANTIC_K, sem_from, sem_to) \
                if search is not None else None
            topic_sources = [s for t in topics for s in TOPIC_SOURCES.get(t, ())]
            topic_future = pool.submit(semantic_hits, search, question, dict.fromkeys(topic_sources), TOPIC_K) \
                if search is not None and topic_sources else None
            for future in futures:
                try:
                    groups.append(future.result(timeout=budget + 5))
                except Exception:  # noqa: BLE001 — 1 つが動かなくても、ほかで答える
                    groups.append([])
            for future, box in ((sem_future, meaning), (topic_future, topical)):
                if future is None:
                    continue
                try:
                    box.extend(future.result(timeout=budget + 5))
                except Exception:  # noqa: BLE001
                    pass
    if topics and search is None:
        # 意味の索引が使えないときは、探し方の言葉を含む節だけ
        words = list(dict.fromkeys(w for q in plan["queries"] for w in q["words"]))
        topical = topic_sections(mothership.home(config), topics, words)
    if lookups:
        # 絞って引いた行（場所・年表・約束・ページ）は、人・欲しい物・決めごとと同じ先頭の組に入れる
        topical = list(topical) + run_lookups(mothership.home(config), lookups, include_conversations=False)
    groups = dedupe(groups, [meaning, topical])
    if plan["money"]:
        frm = min([q["from"] for q in plan["queries"]] or [(day - datetime.timedelta(days=DEFAULT_DAYS)).isoformat()])
        to = max([q["to"] for q in plan["queries"]] or [day.isoformat()])
        groups.append(money_lines(mothership.home(config), frm, to, plan["money_words"]))
    # 並べ方: 人・欲しい物・決めごと（あれば）→ 言葉で探した行 → 意味で探したまとまり → お金（代わる代わる取る）
    ordered = [topical] + groups[:len(plan["queries"])] + [meaning] + groups[len(plan["queries"]):]
    ranked = {0, len(plan["queries"]) + 1}
    if work:
        # s36 K36-4: 仕事の材料を先に引いて、いちばん前の組に（点の高い順のまま）
        words = [w for q in plan["queries"] for w in q["words"]]
        try:
            worked = work_hits(mothership.home(config), question, words, sem_from, sem_to)
        except Exception:  # noqa: BLE001 — 仕事の材料が読めなくても、今の探し方で答える
            worked = []
        ordered = [worked] + ordered
        ranked = {0} | {r + 1 for r in ranked}
    snippets = gather(ordered, ranked=ranked)
    by_source: dict[str, int] = {}
    for s in snippets:
        by_source[s["source"]] = by_source.get(s["source"], 0) + 1
    semantic_keys = {(h["day"], h["text"][:80]) for h in meaning + topical if h.get("semantic")}
    semantic_used = sum(1 for s in snippets if (s["day"], s["text"][:80]) in semantic_keys)
    searched = {"queries": len(plan["queries"]) + (1 if plan["money"] else 0), "snippets": len(snippets),
                "by_source": by_source, "semantic": semantic_used, "topics": topics, "lookups": len(lookups)}
    if work:
        searched["scope"] = "work"
        searched["work"] = sum(1 for s in snippets if s["source"] in WORK_SOURCES)
    if not snippets:
        return {"available": True, "found": False, "answer": NOT_FOUND, "sources": [], "related": [], "searched": searched,
                "seconds": round(clock() - started, 1)}
    if left() < 3:
        raise AskError(504, "時間がかかりすぎました。言葉や期間をしぼって、もう一度聞いてください")
    prompt = json.dumps({"question": question, "today": day.isoformat(), "snippets": snippets}, ensure_ascii=False)
    system = ANSWER_SYSTEM.replace("- 答えは 600 文字まで。", WORK_ANSWER_RULES + "- 答えは 600 文字まで。") if work else ANSWER_SYSTEM
    got = claude.call(system, prompt, json=True, max_tokens=1500, tier="standard",
                      purpose=WORK_ANSWER_PURPOSE if work else ANSWER_PURPOSE,
                      work=True, schema=ANSWER_SCHEMA, timeout=max(3.0, left()), log=log)
    data = got.get("data") if isinstance(got.get("data"), dict) else {}
    answer = str(data.get("answer") or "").strip()[:1200]
    used = [n for n in data.get("used") or [] if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(snippets)]
    found = data.get("found") is True and bool(answer)
    sources, related = pick_sources(snippets, used, found, store)
    return {"available": True, "found": found, "answer": answer or NOT_FOUND, "sources": sources,
            "related": related, "searched": searched, "seconds": round(clock() - started, 1)}


def source_row(s: dict) -> dict:
    return {"n": s["n"], "day": s["day"], "time": s["time"], "source": s["source"],
            "label": LABELS.get(s["source"], s["source"]), "text": s["text"][:160],
            **({"path": s["path"]} if s.get("path") else {}),
            **{k: s[k] for k in ("who", "via", "ref") if s.get(k)}}  # s36 K36-4: 足すだけ


def pick_sources(snippets: list[dict], used: list[int], found: bool, store=None) -> tuple[list[dict], list[dict]]:
    """(sources, related)。sources は確かめられた番号（1〜len(snippets)）の抜き出しだけ。
    答えがあるのに確かめられる番号が無いときだけ、先頭 RELATED_MAX 件を related（関連候補。根拠ではない）に。
    2026-11-16（強化案 130）: 会話の出どころには、元の音声の所（PC に残っていれば）を "audio" に付ける。
    2026-12-14: 音声を探した結果は clip に入れる（前は found を上書きしていた）"""
    valid = [n for n in dict.fromkeys(used) if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(snippets)]
    sources = [source_row(snippets[n - 1]) for n in valid]
    related = [source_row(s) for s in snippets[:RELATED_MAX]] if found and not valid else []
    if store is not None:
        for entry in sources + related:
            try:
                clip = audioclip.locate(store, entry["day"], entry["time"], entry["text"], entry["source"])
            except Exception:  # noqa: BLE001 — 音声を探せなくても、答えは返す
                clip = None
            if clip:
                entry["audio"] = clip
    return sources, related


# MARK: - 受け口


def parse_request(data: bytes) -> str:
    try:
        body = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("中身が JSON ではありません") from None
    if not isinstance(body, dict):
        raise ValueError("中身が JSON ではありません")
    question = body.get("question")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question がありません")
    if len(question) > QUESTION_MAX:
        raise ValueError(f"question が長すぎます（{QUESTION_MAX} 文字まで）")
    return question.strip()


def parse_scope(data: bytes) -> str:
    """s36 K36-4: 体の "scope"（省けば all）。ほかの値は ValueError"""
    try:
        body = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("中身が JSON ではありません") from None
    scope = body.get("scope") if isinstance(body, dict) else None
    if scope is None:
        return "all"
    if scope not in SCOPES:
        raise ValueError("scope は all か work です")
    return scope


def http_post(handler, config: dict, log: Callable[[str], None], store=None) -> None:
    """POST /ask-mothership（合言葉は lifelog_pc.py が確かめてから呼ぶ）"""
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length <= 0 or length > BODY_LIMIT:
        handler.discard_body()
        handler.send_json(400 if length <= 0 else 413, {"error": "中身がありません" if length <= 0 else "長すぎます"})
        return
    data = handler.rfile.read(length)
    try:
        question = parse_request(data)
        scope = parse_scope(data)
    except ValueError as error:
        handler.send_json(400, {"error": str(error)})
        return
    try:
        reply = ask(question, config, log, store=store, scope=scope)
    except claude.ClaudeError as error:
        log(f"{handler.client_address[0]} から /ask-mothership: Claude に頼めませんでした（{error.status}）")
        handler.send_json(error.status, {k: (claude.scrub(v) if isinstance(v, str) else v) for k, v in error.body.items()})
        return
    except AskError as error:
        log(f"{handler.client_address[0]} から /ask-mothership: {error.status}")
        handler.send_json(error.status, {"error": error.message})
        return
    except Exception as error:  # noqa: BLE001 — 何があっても受け付けは続ける
        log(f"/ask-mothership で答えを作れませんでした: {type(error).__name__}")
        handler.send_json(500, {"error": "母艦から答えを作れませんでした"})
        return
    log(f"{handler.client_address[0]} から /ask-mothership{'（仕事）' if scope == 'work' else ''}: "
        f"探し方 {reply['searched']['queries']}・"
        f"{'仕事の材料 ' + str(reply['searched'].get('work', 0)) + ' 件・' if scope == 'work' else ''}"
        f"抜き出し {reply['searched']['snippets']} 件（意味で {reply['searched'].get('semantic', 0)}）・{'答えた' if reply['found'] else '見つからない'}・{reply['seconds']} 秒")
    handler.send_json(200, reply)
