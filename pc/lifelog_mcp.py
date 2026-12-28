"""LifeLog PC 版 9: この PC の Claude Code から、家の PC の記録を読む MCP サーバー（stdio・読むだけ）。

動かし方（登録のしかたは README.txt）:
    LifeLogPC.exe --mcp                      exe のとき
    python pc/lifelog_mcp.py                 Python のとき
    （どちらも --home <フォルダ>・--ollama-url <この PC の中の Ollama> を付けられる）

出す道具（どれも読むだけ。音声は返さない。記録を書き換える道具は無い）:
- list_conversations  日付（1日か、from〜to）で会話の一覧
- search_text         言葉で探す（空白で区切った言葉が全部ある行）
- search_meaning      意味で探す（この PC の Ollama の bge-m3。今の semantic.db を読むだけ）
- conversations_with  人の名前で、その人と話した会話を探す
- get_conversation    1つの会話の中身（行ごとの時刻・話し手・文）。職場ではない会話には、母艦が結んだ相手を "linked" で添える（s63）
- search_digest       仕事のまとめ（iPhone がドライブの「仕事のまとめ.json」に書くもの）の行を、言葉で探す
- get_digest          1日の仕事のまとめを、見出しごとに読む
- search_place        場所の名前（一部でよい）で、その場所にいた日・時間（母艦の1日の年表の位置の行）      2026-11-16
- where_at            その日のその時刻（HH:MM）にいた所                                                    2026-11-16
- day_timeline        1日の年表（位置・予定・支払い・写真・LINE の件数・PC など）。会話の行は含めない        2026-11-16
- list_promises       約束・宿題（母艦の state/TODO.md の open の行。言葉でしぼれる）                      2026-11-16
- get_person_page     人のページ（母艦の people/<名前>.md。まとめのノート）                                2026-11-16
- get_place_page      場所のページ（母艦の places/<名前>.md）                                              2026-11-16
  （この 6 つは母艦（config.json の lifelog_home。ふだん D:\\Lifelog）を読むだけ。--exclude-work のときは、年表の会話の行・
   人と場所のページ・約束は出さない）
  2026-11-25（s26 結7。中身は s26pmcp.py。母艦を読むだけ）:
- get_body・search_line・list_photos・day_actuals・events_since  体・LINE・写真・予定の実績・出来事の流れ（K8）
- add_note・add_person_fact  書く道具は**候補を置くだけ**（母艦 inbox/mcp_candidates.jsonl に 1 行。台帳・人物ノートは直さない）
- get_conversation に、場面の見込みを声で確かめた「たぶん」の名前（"maybe_person"。s26 結1。確定ではない）
  （search_text・search_meaning も、include_digest（既定 true）なら digest_hits に仕事のまとめの行を別に付ける。
   hits の形は変えない。仕事のまとめは職場の話なので、--exclude-work のときは出さない。ファイルは読むだけ）

  2026-12-25（中身は askwide.py。母艦を読むだけ）:
- search_text に PLAUD の行（plaud_hits）・0 件のときだけ、かなをそろえた探し直し
- conversations_with は、母艦の人の対応表で同じ人の別の名前へ広げる・母艦の会った記録を met_days に添える（2026-12-26）
- 名前の無い声（人物N）に、声の近さで「たぶん〇〇」（speaker_maybe・maybe_people・maybe_lines。2026-12-26・中身は voicename.py）
- get_conversation は PLAUD の録音（id が "日|plaud|番号"）も読める

**職場の会話は、既定では返す**（2026-11-07 本人の決定）。--exclude-work で起動したときだけ、どの道具からも返さない:
職場の印（iPhone が POST /records/<日> の "work" で送る）が付いた会話と、
印が分からない会話（古い iPhone から来た日・PC に記録が無い日の、意味で探すの行）は、返す前に必ず外す。外した数だけ返す。
1日のまとめ（1日の流れ・決まったことなど）は、職場の会話も混ぜて作られているので、その日に職場の会話も
分からない会話も無いときだけ返す。
HOME（%LOCALAPPDATA%\\LifeLogPC）には何も書かない（記録のファイルは読むだけ。semantic.db は読むだけで開く）。
答えの通り道（標準出力）には MCP の答えしか書かない。知らせは標準エラーに、数だけ書く（会話の文や人の名前は書かない）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

import askwide  # 2026-12-25: PLAUD の行・呼び名から話し手の名前・かなの違い（母艦を読むだけ）
import gpu
import mothership
import plaudmeaning  # 2026-12-26: PLAUD の録音も意味で探す・録れていない時間の一言（読むだけ）
import motherquery  # 2026-11-16（強化案 129）: 場所・年表・約束・人と場所のページ（母艦を読むだけ）
import notme  # 2026-12-25: 声が本人と違う行の「自分」を外して読む
import voicename  # 2026-12-26: 名前の無い声に、声の近さで「たぶん〇〇」を添えて読む
import records
import s63pmcp_links  # 2026-12-06（s63・案 32-19）: 会話に、母艦が結んだ相手（支払い・写真・LINE・予定・場所）を添える
import s26pmcp  # 2026-11-25（s26 結7）: 体・LINE・写真・予定の実績・出来事の流れと、候補を置く道具
import convindex  # 2026-12-25: 会話ごとの見出しと要点の索引（読むだけ）
import semantic

NAME = "lifelog"
SERVER_VERSION = "9"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
OLLAMA_URL = "http://127.0.0.1:11434"
LIMIT_DEFAULT = 50
LIMIT_MAX = 300
K_DEFAULT = 10
CONV_K = 5           # search_meaning に付ける、見出しと要点の近い会話の数
K_MAX = 50
TEXT_LIMIT = 200          # 探す言葉の長さの上限
CONTEXT = 2               # 意味で探すときに前後に付ける行の数
CACHE_DAYS = 64           # 読んだ記録を控えておく日の数
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
INSTRUCTIONS = ("家の PC（LifeLog PC）にある会話の記録を読むための道具です。読むだけで、記録は変えられません。"
                "{WORK}"
                "時刻の local はこの PC の時刻です。会話の id は get_conversation に渡します。"
                "行の speaker_was は、声が本人と違うので外した前の札です（機械の見立て。その行は本人の発言として扱わない）。"
                "行の speaker_maybe は、名前の無い声が、声の近さでたぶんその人という印です（確定ではない。答えるときは「たぶん」を付ける）。"
                "add_note・add_person_fact は候補を置くだけで、台帳や人物ノートは変えません（決めるのは本人）。")

# 道具の説明の {WORK} に入る文。前は、職場の会話も返しているのに「返しません」と書いてあった（2026-12-25 に直した）
WORK_WORDS = {True: "職場の会話も返します（中身を、ほかの人に見せる物や公開の場所へ写さないこと）。",
              False: "職場の会話と、職場かどうか分からない会話は返しません（外した数を excluded_work に返します）。"}


def told(text: str) -> str:
    """{WORK} を、今の起動のしかたの文にする"""
    return text.replace("{WORK}", WORK_WORDS[INCLUDE_WORK])


def tool_list() -> list[dict]:
    """tools/list の答え（説明だけ、今の起動のしかたに合わせる）"""
    return [dict(tool, description=told(tool["description"])) for tool in TOOLS]


def default_home() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "LifeLogPC"


def note(message: str) -> None:
    """知らせ（標準エラー。数だけ。会話の文や人の名前は書かない）"""
    try:
        sys.stderr.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "LifeLog MCP: " + message + "\n")
        sys.stderr.flush()
    except (OSError, ValueError):
        pass


def local_time(ms: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ms / 1000))


# MARK: - 記録を読む（読むだけ）


class Reader:
    """HOME/records/<日>.json を読むだけ（置き換え・一覧の書き直し・片付けをしない。records.RecordStore は使わない）"""

    def __init__(self, home: Path, config: dict | None = None) -> None:
        self.home = Path(home)
        self.config = config or {}
        self.folder = self.home / "records"
        self.lock = threading.Lock()
        self.cache: dict[str, tuple[tuple, dict | None]] = {}

    def days(self, start: str | None = None, end: str | None = None) -> list[str]:
        """記録のある日（新しい順）"""
        try:
            names = [p.name[:-len(".json")] for p in self.folder.glob("????-??-??.json")]
        except OSError:
            return []
        out = [d for d in names if records.valid_day(d) and (start is None or d >= start) and (end is None or d <= end)]
        return sorted(out, reverse=True)

    def day(self, day: str) -> dict | None:
        if not records.valid_day(day):
            return None
        path = self.folder / f"{day}.json"
        try:
            stat = path.stat()
        except OSError:
            return None
        stamp = (stat.st_mtime_ns, stat.st_size, notme.stamp(self.home, day), voicename.stamp(self.home, day))
        with self.lock:
            hit = self.cache.get(day)
            if hit is not None and hit[0] == stamp:
                return hit[1]
        try:
            parsed = records.parse_record(json.loads(path.read_bytes().decode("utf-8")))
            notme.apply(parsed, notme.off_times(self.home, day, self.config))   # 記録のファイルは変えない
            voicename.apply(parsed, voicename.names(self.home, day, self.config))
        except (OSError, UnicodeDecodeError, ValueError) as error:
            note(f"記録 {day} を読めませんでした: {type(error).__name__}")
            parsed = None
        with self.lock:
            # 2026-12-25: 前は、いっぱいになると全部捨てていた。記録が 65 日を超えると、探すたびに全部の日を読み直していた
            # （約 4 秒）。いまは新しい日を優先して残し、古い日は控えない（控える数は同じなので、メモリは増えない）
            if day not in self.cache and len(self.cache) >= CACHE_DAYS:
                oldest = min(self.cache)
                if day < oldest:
                    return parsed
                del self.cache[oldest]
            self.cache[day] = (stamp, parsed)
        return parsed


# 2026-11-07 本人の決定「情報は全部わたしてよい・どこにも全部よい」: 職場の会話も返す（既定）。
# --exclude-work で起動したときだけ、前と同じく職場の会話と分からない会話を外す
INCLUDE_WORK = True


def is_open(conversation: dict) -> bool:
    """返してよい会話か。既定は全部。--exclude-work のときは「職場ではない」とはっきりしている会話だけ"""
    return INCLUDE_WORK or conversation.get("work") is False


def conversation_id(day: str, conversation: dict) -> str:
    return f"{day}|{conversation['start']}"


def brief(day: str, c: dict) -> dict:
    """会話の一覧の1つ分（音声の名前・位置は入れない）"""
    out = {"id": conversation_id(day, c), "day": day, "start": records.iso_ms(c["start"]), "end": records.iso_ms(c["end"]),
           "local": f"{local_time(c['start'])}〜{local_time(c['end'])[11:]}", "title": c.get("title"),
           "points": list(c.get("points") or []), "people": records.people(c), "lines": len(c["lines"])}
    maybe = [name for name in voicename.maybe_people(c) if name not in out["people"]]
    if maybe:
        out["maybe_people"] = maybe
    for key in ("place", "scene", "event", "movement", "media", "program"):
        if c.get(key):
            out[key] = c[key]
    return out


def line_out(line: dict) -> dict:
    """行の1つ分（音声の名前・位置は入れない）"""
    out = {"time": records.iso_ms(line["time"]), "local": local_time(line["time"])[11:], "speaker": line.get("speaker"),
           "text": line["text"]}
    if line.get("speaker_was"):
        out["speaker_was"] = line["speaker_was"]
    if line.get("speaker_maybe"):
        out["speaker_maybe"] = line["speaker_maybe"]
    if line.get("media"):
        out["media"] = line["media"]
    if line.get("marked"):
        out["marked"] = True
    if line.get("confidence") is not None and not line.get("checked") and line["confidence"] < records.REVIEW_UNSURE:
        out["unsure"] = True
    return out


def day_summary(parsed: dict) -> dict | None:
    """1日のまとめ。職場の会話も分からない会話も無い日だけ（まとめには職場の話も混ざるので）"""
    summary = parsed.get("summary")
    if not summary:
        return None
    if not INCLUDE_WORK and (parsed.get("work") is None or not all(is_open(c) for c in parsed["conversations"])):
        return None
    return summary


# MARK: - 意味で探す（semantic.db を読むだけ）


class ReadOnlyIndex(semantic.SemanticIndex):
    """semantic.SemanticIndex の探し方を、読むだけで使う（表を作らない・書き方を変えない・モデルを取ってこさせない）"""

    def __init__(self, path: Path, embedder) -> None:  # noqa: D107 — 親の __init__ は表を作るので呼ばない
        self.path = Path(path)
        self.embedder = embedder
        self.model = getattr(embedder, "model", semantic.EMBED_MODEL)
        self.log = note
        self.enabled = self.path.exists()
        self.lock = threading.Lock()
        self.check_lock = threading.Lock()
        self.ok = False
        self.checked = 0.0
        self.pulling = False
        self.pull_failed = 0.0
        self.error = None
        self._cache = None
        self._stamp = None

    def connect(self):  # type: ignore[override]
        import contextlib

        @contextlib.contextmanager
        def opened():
            # PC が動いているあいだは -wal があるので、読むだけで開く。無ければ、変わらないものとして開く
            # （どちらも、ファイルを作ったり書いたりしない）
            wal = Path(str(self.path) + "-wal")
            uri = self.path.resolve().as_uri() + ("?mode=ro" if wal.exists() else "?immutable=1")
            db = sqlite3.connect(uri, uri=True, timeout=30)
            try:
                yield db
            finally:
                db.close()

        return opened()

    def available(self, force: bool = False) -> bool:  # type: ignore[override]
        """Ollama が答え、埋め込みのモデルが入っているか（取ってこさせない）"""
        if not self.enabled:
            return False
        if force or time.time() - self.checked >= semantic.CHECK_EVERY:
            try:
                self.ok = semantic.model_listed(self.embedder.models(), self.model)
            except Exception:  # noqa: BLE001 — Ollama が無ければ使わないだけ
                self.ok = False
            self.checked = time.time()
        return self.ok

    def search(self, request: dict) -> list[dict]:  # type: ignore[override]
        # PC が索引を書き足したら、写しを作り直す
        try:
            stat = self.path.stat()
            wal = Path(str(self.path) + "-wal")
            stamp = (stat.st_mtime_ns, stat.st_size, wal.stat().st_mtime_ns if wal.exists() else 0)
        except OSError:
            stamp = None
        if stamp != self._stamp:
            self._cache = None
            self._stamp = stamp
        return super().search(request)


# MARK: - 道具


def _text(args: dict, key: str, required: bool = False, limit: int = TEXT_LIMIT) -> str | None:
    value = args.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValueError(f"{key} がありません")
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} は文字です")
    return value.strip()[:limit]


def _day(args: dict, key: str) -> str | None:
    value = _text(args, key)
    if value is not None and not records.valid_day(value):
        raise ValueError(f"{key} は YYYY-MM-DD（例 2026-11-07）です")
    return value


def _count(args: dict, key: str, default: int, top: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} は数です")
    return int(min(top, max(1, value)))


def _range(args: dict) -> tuple[str | None, str | None]:
    start, end = _day(args, "from"), _day(args, "to")
    if start and end and start > end:
        start, end = end, start
    return start, end


DIGEST_PROP = {"type": "boolean", "description": "仕事のまとめの行も digest_hits に付ける（既定 true。職場の話なので --exclude-work では出さない）"}

TOOLS = [
    {"name": "list_conversations",
     "description": "日付で会話の一覧を出す（1日なら day、何日かなら from と to。新しい日から）。"
                    "{WORK}",
     "inputSchema": {"type": "object", "properties": {
         "day": {"type": "string", "description": "日（YYYY-MM-DD）"},
         "from": {"type": "string", "description": "始めの日（YYYY-MM-DD）"},
         "to": {"type": "string", "description": "終わりの日（YYYY-MM-DD）"},
         "limit": {"type": "integer", "description": f"出す会話の数（{LIMIT_MAX} まで。既定 {LIMIT_DEFAULT}）"}}}},
    {"name": "search_text",
     "description": "言葉で探す（空白で区切った言葉が全部ある行。話し手の名前でも当たる。全角・半角と大文字・小文字は同じとみなす）。"
                    "新しい日から。{WORK}"
                    "plaud_hits には、PLAUD の録音の行を付ける（文字は PLAUD のほうが正確なことが多い。speaker が null の行は、だれか分からない）。"
                    "続きは、行の conversation を get_conversation に渡して読む。"
                    "1 件も無いときは、ひらがな・カタカナの違いをそろえて探し直し、当たれば widened を付ける。",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string", "description": "探す言葉"},
         "from": {"type": "string"}, "to": {"type": "string"},
         "include_digest": DIGEST_PROP,
         "limit": {"type": "integer", "description": f"出す行の数（{LIMIT_MAX} まで。既定 {LIMIT_DEFAULT}）"}}}},
    {"name": "search_meaning",
     "description": "意味で探す（言葉が同じでなくても意味の近い行。この PC の Ollama の bge-m3 を使う）。前後の行も付ける。"
                    "conversations には、見出しと要点が近い会話を 5 つまで付ける（どの話だったかを探すときは、こちらを先に見る）。"
                    "日が分かるときは from と to でしぼると、よく当たる。"
                    "plaud_recordings には、PLAUD の録音で近いものを 5 つまで付ける（title は PLAUD が自動で付けた題で、事実とは限らない。"
                    "中身は conversation の id と local の時刻を around にして、get_conversation で確かめる）。"
                    "{WORK}",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string", "description": "探したいこと"},
         "from": {"type": "string"}, "to": {"type": "string"},
         "include_digest": DIGEST_PROP,
         "k": {"type": "integer", "description": f"出す数（{K_MAX} まで。既定 {K_DEFAULT}）"}}}},
    {"name": "conversations_with",
     "description": "人の名前で、その人と話した会話を探す（名前の一部でもよい。「自分」は探せない）。新しい日から。"
                    "呼び名が人の対応表で 1 人に決まれば、同じ人の別の名前でも探す（matched に、当たった話し手の名前）。"
                    "maybe_lines は、名前の無い声のうち、声の近さでたぶんその人の行の数（確定ではない）。"
                    "決まらなければ candidates に候補を返す。"
                    "声に名前が付かない会話が多いので、met_days に母艦の会った記録（会った・通話した日）を新しい日から付ける。"
                    "最後に会った日・会った回数は、conversations ではなく met_days と met_count で答える（met_until の日まで見終わっている）。"
                    "talks は、その時間の会話（相手の声に名前が付いていないことがある。中身は get_conversation で確かめる）。{WORK}",
     "inputSchema": {"type": "object", "required": ["name"], "properties": {
         "name": {"type": "string", "description": "人の名前"},
         "from": {"type": "string"}, "to": {"type": "string"},
         "limit": {"type": "integer", "description": f"出す会話の数（{LIMIT_MAX} まで。既定 {LIMIT_DEFAULT}）"}}}},
    {"name": "get_conversation",
     "description": "1つの会話の中身（行ごとの時刻・話し手・文）。id はほかの道具が返す \"日|始まりのミリ秒\"。"
                    "同じ時間に PLAUD の文があれば、聞き違いの少ない PLAUD の文で返す（行の from が plaud。話し手が分からない行の voice は、"
                    "同じ録音の中で同じ番号なら同じ声。PLAUD の無い会話は、今までどおり家の PC の文）。"
                    "行の speaker_maybe は、声の近さでたぶんその人（確定ではない）。"
                    "PLAUD の録音は \"日|plaud|番号\"（search_text の plaud_hits）。長いので around に時刻を入れると、その前後 10 分だけ返す。"
                    "{WORK}"
                    "職場ではないと分かっている会話には、母艦が結んだ相手（支払い・写真・LINE・予定・場所・相手の推し）を"
                    "\"linked\"（{note, items, more?}。10 件まで）で添える。tier の「確か」は時刻や中身が強く合うもの"
                    "（既定では「確か」だけを添える。「たぶん」は当たらないことがあるもの）。職場のものは添えない。無ければ linked は付かない。",
     "inputSchema": {"type": "object", "required": ["id"], "properties": {
         "id": {"type": "string", "description": "会話の id（例 2026-11-07|1762498800000・PLAUD は 2026-11-07|plaud|0）"},
         "around": {"type": "string", "description": "PLAUD の録音だけ: この時刻（HH:MM）の前後 10 分にしぼる"},
         "raw": {"type": "boolean", "description": "true で、PLAUD の文を使わず、家の PC の元の行を返す（既定 false）"}}}},
    {"name": "search_digest",
     "description": "仕事のまとめ（取り込んだ会議などの、決まったこと・自分の宿題など）の行を、言葉で探す"
                    "（空白で区切った言葉が全部ある行。全角・半角と大文字・小文字は同じとみなす）。新しい日から。"
                    "各行は {kind: \"work-digest\", day, heading, text}（時刻は無い）。",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string", "description": "探す言葉"},
         "from": {"type": "string"}, "to": {"type": "string"},
         "limit": {"type": "integer", "description": f"出す行の数（{LIMIT_MAX} まで。既定 {LIMIT_DEFAULT}）"}}}},
    {"name": "get_digest",
     "description": "1日の仕事のまとめを、見出し（決まったこと・自分の宿題など）ごとに読む。",
     "inputSchema": {"type": "object", "required": ["day"], "properties": {
         "day": {"type": "string", "description": "日（YYYY-MM-DD）"}}}},
    {"name": "search_place",
     "description": "場所の名前（一部でよい）で、その場所にいた日と時間を探す（母艦の1日の年表の「位置」の行。新しい日から）。"
                    "座標は返さない。",
     "inputSchema": {"type": "object", "required": ["name"], "properties": {
         "name": {"type": "string", "description": "場所の名前（2 文字以上）"},
         "from": {"type": "string"}, "to": {"type": "string"},
         "limit": {"type": "integer", "description": f"出す数（{LIMIT_MAX} まで。既定 {LIMIT_DEFAULT}）"}}}},
    {"name": "where_at",
     "description": "その日のその時刻にどこにいたか（滞在の記録。無ければ直前と直後の滞在）。",
     "inputSchema": {"type": "object", "required": ["day", "time"], "properties": {
         "day": {"type": "string", "description": "日（YYYY-MM-DD）"},
         "time": {"type": "string", "description": "時刻（HH:MM。この PC の時刻）"}}}},
    {"name": "day_timeline",
     "description": "1日の年表（時刻・種類・文・場所・金額）。種類は 位置・予定・決済・写真・LINE・PC・閲覧・天気・体調。"
                    "会話の行は含めない（会話は list_conversations・get_conversation で）。",
     "inputSchema": {"type": "object", "required": ["day"], "properties": {
         "day": {"type": "string", "description": "日（YYYY-MM-DD）"},
         "lanes": {"type": "array", "items": {"type": "string"}, "description": "出す種類（無ければ全部）"},
         "limit": {"type": "integer", "description": f"出す行の数（{LIMIT_MAX} まで。既定 {LIMIT_DEFAULT}）"}}}},
    {"name": "list_promises",
     "description": "約束・宿題（母艦の TODO の open の行）。who に言葉（人の名前など）を入れると、それを含む行だけ。",
     "inputSchema": {"type": "object", "properties": {
         "who": {"type": "string", "description": "しぼる言葉"},
         "limit": {"type": "integer", "description": f"出す数（{LIMIT_MAX} まで。既定 {LIMIT_DEFAULT}）"}}}},
    {"name": "get_person_page",
     "description": "人のページ（母艦の people/<名前>.md。いまの様子などのまとめ）。名前の一部でよい。複数に当たれば候補を返す。",
     "inputSchema": {"type": "object", "required": ["name"], "properties": {
         "name": {"type": "string", "description": "人の名前"}}}},
    {"name": "get_place_page",
     "description": "場所のページ（母艦の places/<名前>.md。立ち寄りの表など）。名前の一部でよい。",
     "inputSchema": {"type": "object", "required": ["name"], "properties": {
         "name": {"type": "string", "description": "場所の名前"}}}},
]
TOOLS += s26pmcp.TOOLS
for _tool in TOOLS:
    _tool["annotations"] = {"readOnlyHint": _tool["name"] not in s26pmcp.WRITE_TOOLS, "openWorldHint": False}
    if _tool["name"] in s26pmcp.WRITE_TOOLS:
        _tool["annotations"].update(destructiveHint=False, idempotentHint=False)


class Tools:
    def __init__(self, home: Path, embedder=None, config: dict | None = None) -> None:
        self.home = Path(home)
        self.config = config if config is not None else load_config(self.home)
        self.digest_cache: tuple | None = None
        self.reader = Reader(self.home, self.config)
        self.index = ReadOnlyIndex(self.home / "semantic.db", embedder) if embedder is not None else None
        # 2026-12-25: 会話ごとの見出しと要点（convindex.py が作る。無ければ使わない）
        self.conv_index = ReadOnlyIndex(self.home / convindex.FILE, embedder) if embedder is not None else None
        self.plaud = askwide.PlaudLines(self._mother())   # 2026-12-25: 母艦の 1 日の正本の PLAUD の行
        # 2026-12-26: PLAUD の録音も意味で探す（母艦の文の索引を読むだけ）
        self.plaud_meaning = plaudmeaning.PlaudMeaning(self.index, self.plaud) if self.index is not None else None

    def call(self, name: str, args: dict) -> dict:
        if not isinstance(args, dict):
            raise ValueError("引数は JSON のまとまりです")
        method = {"list_conversations": self.list_conversations, "search_text": self.search_text,
                  "search_meaning": self.search_meaning, "conversations_with": self.conversations_with,
                  "get_conversation": self.get_conversation, "search_digest": self.search_digest,
                  "get_digest": self.get_digest, "search_place": self.search_place, "where_at": self.where_at,
                  "day_timeline": self.day_timeline, "list_promises": self.list_promises,
                  "get_person_page": self.get_person_page, "get_place_page": self.get_place_page,
                  "get_body": self.get_body, "search_line": self.search_line, "list_photos": self.list_photos,
                  "day_actuals": self.day_actuals, "events_since": self.events_since, "add_note": self.add_note,
                  "add_person_fact": self.add_person_fact}.get(name)
        if method is None:
            raise LookupError(f"知らない道具です: {name}")
        out = method(args)
        if name in ("search_text", "search_meaning", "conversations_with", "list_conversations"):
            self._unrecorded(args, out)
        return out

    def _unrecorded(self, args: dict, out: dict) -> None:
        """1 日だけを指した問いで、その日に録れていない時間があれば一言添える（2026-12-26。ふだんは何も足さない）"""
        try:
            day = _day(args, "day") or _day(args, "from")
            if not day or (not args.get("day") and _day(args, "to") != day):
                return
            gaps = plaudmeaning.unrecorded(self._mother(), self.plaud, day)
        except Exception as error:  # noqa: BLE001 — 答えは今までどおり返す
            note(f"録れていない時間を見られませんでした: {type(error).__name__}")
            return
        if gaps:
            fresh = day >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
            out["not_recorded"] = (f"{day} の {'・'.join(gaps)} は録れていません"
                                   + ("（PLAUD の文があとから届くことがあります）" if fresh else ""))

    def _digests(self) -> list[dict]:
        """仕事のまとめの行（日の新しい順）。読むだけ。ファイルが無い・--exclude-work のときは空"""
        if not INCLUDE_WORK:
            return []
        path = mothership.digest_file(self.config)
        try:
            stat = path.stat() if path is not None else None
        except OSError:
            stat = None
        if stat is None:
            return []
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        if self.digest_cache is not None and self.digest_cache[0] == key:
            return self.digest_cache[1]
        found = mothership.read_digests(path)
        lines = found["lines"] if found else []
        self.digest_cache = (key, lines)
        return lines

    @staticmethod
    def _digest_out(line: dict) -> dict:
        return {"kind": "work-digest", "day": line["day"], "heading": line["heading"], "text": line["text"]}

    def _digest_words(self, query: str, start: str | None, end: str | None, limit: int,
                      form=records.fold) -> tuple[list[dict], bool]:
        terms = [form(t) for t in query.split() if t.strip()]
        hits, more = [], False
        for line in self._digests():
            if (start and line["day"] < start) or (end and line["day"] > end):
                continue
            folded = form(f"{line['heading']} {line['text']}")
            if all(term in folded for term in terms):
                if len(hits) >= limit:
                    more = True
                    break
                hits.append(self._digest_out(line))
        return hits, more

    def search_digest(self, args: dict) -> dict:
        query = _text(args, "query", required=True)
        start, end = _range(args)
        limit = _count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX)
        if not INCLUDE_WORK:
            return {"hits": [], "message": "仕事のまとめは職場の話なので、この起動（--exclude-work）では出せません"}
        hits, more = self._digest_words(query, start, end, limit)
        out = {"hits": hits}
        if more:
            out["more"] = True
        return out

    # MARK: 場所・年表・約束・ページ（母艦を読むだけ。2026-11-16 強化案 129）

    def _mother(self) -> Path:
        return mothership.home(self.config)

    def search_place(self, args: dict) -> dict:
        start, end = _range(args)
        return motherquery.by_place(self._mother(), _text(args, "name", required=True), start, end,
                                    _count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX))

    def where_at(self, args: dict) -> dict:
        day = _day(args, "day")
        if day is None:
            raise ValueError("day がありません")
        return motherquery.where_at(self._mother(), day, _text(args, "time", required=True, limit=5))

    def day_timeline(self, args: dict) -> dict:
        day = _day(args, "day")
        if day is None:
            raise ValueError("day がありません")
        lanes = [x for x in args.get("lanes") or [] if isinstance(x, str)][:10]
        return motherquery.day_timeline(self._mother(), day, lanes, include_conversations=False,
                                        limit=_count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX))

    def list_promises(self, args: dict) -> dict:
        if not INCLUDE_WORK:
            return {"items": [], "count": 0, "message": "約束には職場の話も混ざるので、この起動（--exclude-work）では出せません"}
        return motherquery.promises(self._mother(), _text(args, "who"), _count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX))

    def _page(self, args: dict, person: bool) -> dict:
        if not INCLUDE_WORK:
            return {"found": False, "message": "ページには職場の話も混ざるので、この起動（--exclude-work）では出せません"}
        name = _text(args, "name", required=True)
        return (motherquery.person_page if person else motherquery.place_page)(self._mother(), name)

    def get_person_page(self, args: dict) -> dict:
        return self._page(args, True)

    def get_place_page(self, args: dict) -> dict:
        return self._page(args, False)

    # MARK: s26 結7（体・LINE・写真・予定の実績・出来事の流れ・候補を置く。中身は s26pmcp.py）

    def get_body(self, args: dict) -> dict:
        return s26pmcp.get_body(self._mother(), _text(args, "day", required=True, limit=10))

    def search_line(self, args: dict) -> dict:
        if not INCLUDE_WORK:
            return {"hits": [], "message": "LINE には職場の話も混ざるので、この起動（--exclude-work）では出せません"}
        start, end = _range(args)
        around = 0 if args.get("around") == 0 else _count(args, "around", s26pmcp.LINE_AROUND, s26pmcp.LINE_AROUND_MAX)
        return s26pmcp.search_line(self._mother(), _text(args, "query", required=True), start, end,
                                   _count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX), around)

    def list_photos(self, args: dict) -> dict:
        return s26pmcp.list_photos(self._mother(), _text(args, "day", required=True, limit=10))

    def day_actuals(self, args: dict) -> dict:
        day = _text(args, "day", required=True, limit=10)
        parsed = self.reader.day(day) if records.valid_day(day) else None
        spans = []
        for c in (parsed or {}).get("conversations") or []:
            if is_open(c):
                a, b = local_time(c["start"])[11:16], local_time(c["end"])[11:16]
                spans.append((int(a[:2]) * 60 + int(a[3:]), int(b[:2]) * 60 + int(b[3:])))
        return s26pmcp.day_actuals(self._mother(), day, spans)

    def events_since(self, args: dict) -> dict:
        return s26pmcp.events_since(self._mother(), _text(args, "since", limit=40),
                                    _count(args, "limit", 100, 300))

    def add_note(self, args: dict) -> dict:
        return s26pmcp.add_note(self._mother(), _text(args, "text", required=True, limit=1000), _text(args, "day", limit=10))

    def add_person_fact(self, args: dict) -> dict:
        return s26pmcp.add_person_fact(self._mother(), _text(args, "name", required=True, limit=40),
                                       _text(args, "fact", required=True, limit=500), _text(args, "evidence", limit=300))

    def get_digest(self, args: dict) -> dict:
        day = _day(args, "day")
        if day is None:
            raise ValueError("day がありません")
        if not INCLUDE_WORK:
            return {"day": day, "sections": [], "lines": 0,
                    "message": "仕事のまとめは職場の話なので、この起動（--exclude-work）では出せません"}
        sections: list[dict] = []
        for line in self._digests():
            if line["day"] != day:
                continue
            if not sections or sections[-1]["heading"] != line["heading"]:
                sections.append({"heading": line["heading"], "lines": []})
            sections[-1]["lines"].append(line["text"])
        return {"day": day, "sections": sections, "lines": sum(len(x["lines"]) for x in sections)}

    def _scan(self, start: str | None, end: str | None):
        """(日, 会話) を新しい日から（日の中は時刻の順）。返してよい会話と、外した数"""
        excluded = 0
        out = []
        for day in self.reader.days(start, end):
            parsed = self.reader.day(day)
            if parsed is None:
                continue
            for c in parsed["conversations"]:
                if is_open(c):
                    out.append((day, c))
                else:
                    excluded += 1
        return out, excluded

    def list_conversations(self, args: dict) -> dict:
        day = _day(args, "day")
        start, end = (day, day) if day else _range(args)
        limit = _count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX)
        found, excluded = self._scan(start, end)
        items = [brief(d, c) for d, c in found[:limit]]
        out = {"conversations": items, "count": len(found), "excluded_work": excluded}
        if len(found) > limit:
            out["more"] = len(found) - limit
        if day:
            parsed = self.reader.day(day)
            if parsed is not None:
                summary = day_summary(parsed)
                if summary:
                    out["day_summary"] = summary
        return out

    def search_text(self, args: dict) -> dict:
        query = _text(args, "query", required=True)
        start, end = _range(args)
        limit = _count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX)
        found, excluded = self._scan(start, end)
        out = self._words(found, query, start, end, limit, args, records.fold)
        if not any(out.get(key) for key in ("hits", "plaud_hits", "digest_hits")):
            # 2026-12-25: 1 件も無いときだけ、ひらがな・カタカナの違いをそろえて探し直す（いつもだと「ハイ」で「はい」が全部当たる）
            again = self._words(found, query, start, end, limit, args, askwide.wide)
            if any(again.get(key) for key in ("hits", "plaud_hits", "digest_hits")):
                out = dict(again, widened="ひらがな・カタカナの違いをそろえて探しました")
            else:
                out["message"] = "1 件もありません。文字起こしでは別の字になっていることがあります（search_meaning か、別の書き方で）"
        out["excluded_work"] = excluded
        return out

    def _words(self, found, query: str, start: str | None, end: str | None, limit: int, args: dict, form) -> dict:
        """言葉が全部ある行（form は比べ方）。会話の行・PLAUD の行・仕事のまとめの行"""
        terms = [form(t) for t in query.split() if t.strip()]
        hits = []
        more = False
        for day, c in found:
            for line in c["lines"]:
                folded = form(f"{line.get('speaker') or ''} {line.get('speaker_maybe') or ''} {line['text']}")
                if all(term in folded for term in terms):
                    if len(hits) >= limit:
                        more = True
                        break
                    hits.append(dict(line_out(line), day=day, conversation=conversation_id(day, c), title=c.get("title")))
            if more:
                break
        out: dict = {"hits": hits}
        if more:
            out["more"] = True
        if INCLUDE_WORK:   # PLAUD の行には職場の印が無いので、--exclude-work では出さない
            plaud, plaud_more = self.plaud.search(query, start, end, min(limit, askwide.PLAUD_LIMIT), form)
            if plaud:
                out["plaud_hits"] = plaud
            if plaud_more:
                out["plaud_more"] = True
        if args.get("include_digest", True) is not False and INCLUDE_WORK:
            digest, digest_more = self._digest_words(query, start, end, limit, form)
            out["digest_hits"] = digest
            if digest_more:
                out["digest_more"] = True
        return out

    def conversations_with(self, args: dict) -> dict:
        name = _text(args, "name", required=True)
        wanted = records.fold(name)
        if wanted == records.fold(records.SELF_NAME):
            raise ValueError("「自分」では探せません。相手の名前を入れてください")
        start, end = _range(args)
        limit = _count(args, "limit", LIMIT_DEFAULT, LIMIT_MAX)
        found, excluded = self._scan(start, end)
        known, candidates = askwide.names_for(self._mother(), name)   # 2026-12-25: 人の対応表で、同じ人の別の名前へ
        items = []
        total = 0
        for day, c in found:
            matched, likely = ([p for p in people if wanted in records.fold(p) or askwide.same_person(p, known)]
                               for people in (records.people(c), voicename.maybe_people(c)))
            if not matched and not likely:
                continue
            total += 1
            if len(items) < limit:
                said = sum(1 for line in c["lines"] if line.get("speaker") in matched)
                maybe = sum(1 for line in c["lines"] if line.get("speaker_maybe") in likely)
                items.append(dict(brief(day, c), matched=matched or likely, their_lines=said, **({"maybe_lines": maybe} if maybe else {})))
        out = {"conversations": items, "count": total, "excluded_work": excluded}
        if candidates:
            out["candidates"] = candidates   # 同じ呼び名の人が 2 人以上。混ぜないで、どの人かを確かめる
        elif INCLUDE_WORK:   # 台帳には職場の印が無いので、--exclude-work では付けない
            out.update(self._met(name, known, start, end, found, items[0]["day"] if items else ""))
        if total > len(items):
            out["more"] = total - len(items)
        return out

    def _met(self, name: str, known: set[str], start: str | None, end: str | None, found: list, newest: str) -> dict:
        """母艦の会った記録（2026-12-26。声に名前が付いていない日も分かる）。無ければ空。newest は、声の名前で見つかった最後の日"""
        rows, until = askwide.met_rows(self._mother(), name, known, start, end)
        if not rows:
            return {}
        for row in rows[:askwide.MET_OPEN]:
            talks = self._talks_then(row, found)
            if talks:
                row["talks"] = talks
        out = {"met_days": rows[:askwide.MET_LIMIT], "met_count": len({row["day"] for row in rows}), "met_until": until}
        if rows[0]["day"] > newest:
            out["note"] = "声に名前が付いていない会話があります。最後に会った日は met_days の 1 つ目です"
        return out

    @staticmethod
    def _talks_then(row: dict, found: list) -> list[dict]:
        """会った時間に重なる会話（重なりの長いものを MET_TALKS 個まで・時刻の順）。片方の時刻しか無ければ、そこから 1 時間とみる"""
        def at(clock: str) -> int:
            return int(time.mktime(time.strptime(f"{row['day']} {clock[:5]}", "%Y-%m-%d %H:%M")) * 1000)

        if not row.get("from") and not row.get("to"):
            return []
        try:
            begin = at(row["from"]) if row.get("from") else at(row["to"]) - 3_600_000
            finish = at(row["to"]) if row.get("to") else begin + 3_600_000
        except (ValueError, OverflowError):
            return []
        if finish <= begin:
            finish += 24 * 3_600_000        # 日をまたいだ
        near = [(min(c["end"], finish) - max(c["start"], begin), day, c) for day, c in found
                if c["start"] < finish and c["end"] > begin]
        near = sorted(near, key=lambda x: -x[0])[:askwide.MET_TALKS]
        return [{"id": conversation_id(day, c), "local": f"{local_time(c['start'])[11:16]}〜{local_time(c['end'])[11:16]}",
                 "title": c.get("title"), **({"media": c["media"]} if c.get("media") else {})}
                for _, day, c in sorted(near, key=lambda x: x[2]["start"])]

    def _find(self, ident: str):
        """会話の id（"日|ミリ秒"）→ (日, 会話, その日の記録)。無ければ (日, None, 記録)"""
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\|(-?\d{1,15})", ident.strip())
        if not match:
            raise ValueError("id は \"日|始まりのミリ秒\"（例 2026-11-07|1762498800000）です")
        day, start = match.group(1), int(match.group(2))
        parsed = self.reader.day(day)
        if parsed is None:
            return day, None, None
        for c in parsed["conversations"]:
            if abs(c["start"] - start) <= records.WORK_SLACK:
                return day, c, parsed
        return day, None, parsed

    def get_conversation(self, args: dict) -> dict:
        ident = _text(args, "id", required=True)
        if askwide.PLAUD_ID.fullmatch(ident):
            if not INCLUDE_WORK:
                return {"conversation": None, "excluded_work": 1,
                        "message": "PLAUD の録音には職場の話も混ざるので、この起動（--exclude-work）では出せません"}
            recording = self.plaud.recording(ident, _text(args, "around", limit=10))
            if recording is None:
                raise LookupError("その録音は母艦の正本にありません")
            return {"conversation": recording, "excluded_work": 0}
        day, c, _ = self._find(ident)
        if c is None:
            raise LookupError("その会話は PC の記録にありません")
        if not is_open(c):
            # 職場の会話かどうかも言わずに断る（中身・見出し・相手は返さない）
            return {"conversation": None, "excluded_work": 1,
                    "message": "この会話は出せません（職場の会話か、職場かどうか分からない会話です）"}
        out = dict(brief(day, c), lines=[line_out(line) for line in c["lines"]])
        if INCLUDE_WORK and args.get("raw") is not True:   # 2026-12-25: 同じ時間に PLAUD の文があれば、正本の行で見せる
            best = self._best_lines(day, c)
            if best:
                out.update(best)
        try:  # s26 結1: 場面の見込みを声で確かめた「たぶん」（確定ではない・本人の答えが上）
            import s26pvoice

            maybe = s26pvoice.read_maybe(self.home).get(conversation_id(day, c))
            if maybe:
                out["maybe_person"] = maybe
        except Exception:  # noqa: BLE001
            pass
        try:  # s63（案 32-19）: 母艦が結んだ相手。職場・分からない会話には添えない。無い・壊れているときは付けない
            # 追記 33-9: 母艦が "ai": false を付けた繋がりは返さない（"links_include_no_ai": true で前と同じ）
            # 追記 34-22: tier が「確か」の繋がりだけ返す（相手の推し＝たぶん も添えない。"links_sure_only": false で前と同じ）
            linked = s63pmcp_links.attachments(s63pmcp_links.links_home(self.config), day, c,
                                               include_no_ai=(self.config or {}).get("links_include_no_ai") is True,
                                               sure_only=(self.config or {}).get("links_sure_only") is not False)
            if linked:
                out["linked"] = linked
        except Exception:  # noqa: BLE001
            pass
        return {"conversation": out, "excluded_work": 0}

    def _best_lines(self, day: str, c: dict) -> dict | None:
        """会話の時間の正本の行（PLAUD の文＋PLAUD が拾わなかったアプリの行）。PLAUD が無い・読めないときは None"""
        clock = lambda ms: time.localtime(ms / 1000)  # noqa: E731
        begin, finish = clock(c["start"]), clock(c["end"])
        start = begin.tm_hour * 3600 + begin.tm_min * 60 + begin.tm_sec
        end = finish.tm_hour * 3600 + finish.tm_min * 60 + finish.tm_sec
        if time.strftime("%Y-%m-%d", begin) != day:
            return None
        if time.strftime("%Y-%m-%d", finish) != day:
            end = 24 * 3600        # 日をまたいだ会話は、その日の終わりまで
        try:
            got = self.plaud.merged(day, start, end)
        except Exception as error:  # noqa: BLE001 — 今までの行で答える
            note(f"正本の行を使えませんでした: {type(error).__name__}")
            return None
        if not got:
            return None
        said = "\n".join(line["text"] for line in c["lines"] if not line.get("media"))
        if askwide.alike(said, "\n".join(x["text"] for x in got["lines"] if x["from"] == "plaud")) < askwide.ALIKE_MIN:
            # 時刻がずれている（別の話）のか、家の PC がほとんど聞き取れなかったのかを決められない。差し替えずに、在りかだけ添える
            return {"plaud": got["recordings"],
                    "plaud_note": "同じ時間に PLAUD の録音もあるが、文があまり重ならない。必要なら plaud の id と around（この会話の時刻）で開く"}
        return {"lines": got["lines"], "plaud": got["recordings"], "app_lines": len(c["lines"]),
                **({"left_out": got["weak"]} if got["weak"] else {}),   # 聞き取りが弱くて省いた行の数（raw なら見える）
                "text_from": "PLAUD の文と、PLAUD が拾わなかった家の PC の文を時刻の順に並べたもの（行の from）。"
                             "聞き取りが弱い行は省いた（数は left_out）。家の PC の元の文は raw: true で"}

    def _near_conversations(self, query: str, start: str | None, end: str | None) -> list[dict]:
        """見出しと要点が問いに近い会話（CONV_K 個まで・近い順。2026-12-25）。索引がまだ無い・つまずいたときは空"""
        index = self.conv_index
        if index is None or not index.path.exists():
            return []
        try:
            raw = index.search({"query": query, "k": CONV_K * 3, "from": start, "to": end, "speaker": None,
                                "include_work": INCLUDE_WORK})
        except Exception as error:  # noqa: BLE001 — 行の答えは今までどおり返す
            note(f"会話ごとの索引を使えませんでした: {type(error).__name__}")
            return []
        out = []
        for hit in raw:
            try:
                day, c, _ = self._find(hit.get("conversation") or "")
            except ValueError:
                continue
            if c is None or not is_open(c):
                continue   # 記録が変わって無くなった会話・出してはいけない会話
            out.append(dict(brief(day, c), score=round(float(hit.get("score") or 0), 4)))
            if len(out) >= CONV_K:
                break
        return out

    def search_meaning(self, args: dict) -> dict:
        query = _text(args, "query", required=True, limit=semantic.TEXT_MAX)
        start, end = _range(args)
        k = _count(args, "k", K_DEFAULT, K_MAX)
        if self.index is None or not self.index.enabled:
            raise RuntimeError("意味で探す索引（semantic.db）がこの PC にありません。search_text を使ってください")
        if not self.index.available(force=not self.index.ok):
            raise RuntimeError("この PC の Ollama が動いていないか、bge-m3 がありません。search_text を使ってください")
        # 職場の行（iPhone の work の印）を除いて、多めに探してから、記録の職場の印でも外す
        request = {"query": query, "k": min(semantic.K_MAX, k * 4), "from": start, "to": end, "speaker": None,
                   "include_work": INCLUDE_WORK}
        raw = self.index.search(request)
        hits = []
        excluded = 0
        seen = set()
        for hit in raw:
            day = hit.get("day") or ""
            conversation = hit.get("conversation") or ""
            match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\|(-?\d{1,15})", conversation)
            c = None
            if match and match.group(1) == day:
                _, c, _ = self._find(conversation)
            if c is None or not is_open(c) or (hit.get("work") and not INCLUDE_WORK):
                excluded += 1
                continue
            if len(hits) >= k:
                continue
            ms = int(round(float(hit.get("time") or 0) * 1000))
            index = next((i for i, line in enumerate(c["lines"]) if abs(line["time"] - ms) <= 1), None)
            if index is None:
                excluded += 1   # 記録に無い行（記録が変わった）は、念のため出さない
                continue
            key = (day, c["lines"][index]["time"])
            if key in seen:
                continue
            seen.add(key)
            lines = c["lines"]
            item = dict(line_out(lines[index]), day=day, conversation=conversation_id(day, c), title=c.get("title"),
                        score=round(float(hit.get("score") or 0), 4))
            item["before"] = [line_out(line) for line in lines[max(0, index - CONTEXT):index]]
            item["after"] = [line_out(line) for line in lines[index + 1:index + 1 + CONTEXT]]
            hits.append(item)
        out = {"hits": hits, "excluded_work": excluded}
        near = self._near_conversations(query, start, end)
        if near:
            out["conversations"] = near
        if INCLUDE_WORK and self.plaud_meaning is not None:   # PLAUD の行には職場の印が無いので、--exclude-work では出さない
            try:
                recordings = self.plaud_meaning.search(query, start, end)
            except Exception as error:  # noqa: BLE001 — 行の答えは今までどおり返す
                note(f"PLAUD の索引を使えませんでした: {type(error).__name__}")
                recordings = []
            if recordings:
                out["plaud_recordings"] = recordings
        if args.get("include_digest", True) is not False and INCLUDE_WORK:
            # 仕事のまとめの行は、会話の行と競わないよう別に探す（行ごとに kind は work-digest。時刻・前後の行は無い）
            request.update({"k": k, "include_digest": True, "only_digest": True})
            out["digest_hits"] = [dict(h, score=round(float(h.get("score") or 0), 4)) for h in self.index.search(request)
                                  if h.get("kind") == "work-digest"]
        return out


# MARK: - MCP（JSON-RPC 2.0、1行に1つ）


class Server:
    def __init__(self, tools: Tools, write) -> None:
        self.tools = tools
        self.write = write

    def reply(self, ident, result=None, error=None) -> None:
        body = {"jsonrpc": "2.0", "id": ident}
        if error is not None:
            body["error"] = error
        else:
            body["result"] = result
        self.write(body)

    def handle(self, message) -> None:
        if not isinstance(message, dict):
            self.reply(None, error={"code": -32600, "message": "JSON-RPC のまとまりではありません"})
            return
        method = message.get("method")
        ident = message.get("id")
        notification = "id" not in message
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if not isinstance(method, str):
            if not notification and ("result" not in message and "error" not in message):
                self.reply(ident, error={"code": -32600, "message": "method がありません"})
            return
        if notification:
            return  # notifications/initialized など。答えない
        if method == "initialize":
            asked = params.get("protocolVersion")
            self.reply(ident, {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                               "capabilities": {"tools": {"listChanged": False}},
                               "serverInfo": {"name": NAME, "title": "LifeLog の記録（家の PC・読むだけ）",
                                              "version": SERVER_VERSION},
                               "instructions": told(INSTRUCTIONS)})
        elif method == "ping":
            self.reply(ident, {})
        elif method == "tools/list":
            self.reply(ident, {"tools": tool_list()})
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            started = time.time()
            try:
                result = self.tools.call(name, args)
            except LookupError as error:
                if str(error).startswith("知らない道具"):
                    self.reply(ident, error={"code": -32602, "message": str(error)})
                    return
                self.reply(ident, {"content": [{"type": "text", "text": str(error)}], "isError": True})
                return
            except (ValueError, RuntimeError) as error:
                self.reply(ident, {"content": [{"type": "text", "text": str(error)}], "isError": True})
                return
            except Exception as error:  # noqa: BLE001 — 何があっても受け付けは続ける
                note(f"{name} でつまずきました: {type(error).__name__}")
                self.reply(ident, {"content": [{"type": "text", "text": f"うまくいきませんでした（{type(error).__name__}）"}],
                                   "isError": True})
                return
            # 問い・文・名前は書かない（道具の名前と数だけ）
            note(f"{name}: 外した職場の会話 {result.get('excluded_work', 0)}・{time.time() - started:.2f} 秒")
            self.reply(ident, {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=1)}],
                               "isError": False})
        else:
            self.reply(ident, error={"code": -32601, "message": f"知らない method です: {method}"})

    def serve(self, stream) -> None:
        for raw in stream:
            raw = raw.strip()
            if not raw:
                continue
            try:
                # 頭に BOM が付いていても読む（PowerShell から流し込んだとき）
                message = json.loads((raw.decode("utf-8") if isinstance(raw, bytes) else raw).lstrip("﻿"))
            except (UnicodeDecodeError, ValueError):
                self.reply(None, error={"code": -32700, "message": "JSON が読めません"})
                continue
            if isinstance(message, list):
                for item in message:
                    self.handle(item)
            else:
                self.handle(message)


def stdout_writer():
    out = sys.stdout.buffer
    lock = threading.Lock()

    def write(body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") + b"\n"
        with lock:
            out.write(data)
            out.flush()

    return write


def load_config(home: Path) -> dict:
    try:
        body = json.loads((home / "config.json").read_text(encoding="utf-8"))
        return body if isinstance(body, dict) else {}
    except (OSError, ValueError):
        return {}


def make_tools(home: Path, ollama_url: str | None = None) -> Tools:
    config = load_config(home)
    embedder = None
    if config.get("semantic") is not False:
        url = ollama_url or str(config.get("ollama_url") or OLLAMA_URL)
        try:
            # LifeLog PC が GPU に文字起こしのモデルを載せているあいだ（<home>/gpu-state.json を読むだけ）は、
            # bge-m3 も CPU だけで動かす（options に num_gpu 0。2026-11-07）。ただし LifeLog PC が「空きがあるので
            # bge-m3 は GPU に」と決めていれば、それに合わせる（2026-11-15。違う num_gpu で頼むと読み込み直しになる）
            # 2026-11-16: 載せておく長さも LifeLog PC と同じ（config.json の "embed_keep_alive"）
            embedder = semantic.OllamaEmbedder(url, options=lambda: gpu.state_embed_options(home, config),
                                               keep_alive=semantic.embed_keep_alive(config))
        except ValueError as error:
            note(f"意味で探すは使いません: {error}")
    return Tools(home, embedder, config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LifeLog の記録を読む MCP サーバー（stdio・読むだけ）")
    parser.add_argument("--exclude-work", action="store_true",
                        help="職場の会話と、職場かどうか分からない会話を返さない（既定は全部返す。2026-11-07 本人の決定）")
    parser.add_argument("--home", default=None, help="LifeLog PC の置き場所（既定 %%LOCALAPPDATA%%\\LifeLogPC）")
    parser.add_argument("--ollama-url", default=None, help="この PC の中の Ollama（既定 config.json の ollama_url か 127.0.0.1:11434）")
    args = parser.parse_args(argv)
    global INCLUDE_WORK
    INCLUDE_WORK = not args.exclude_work
    home = Path(args.home) if args.home else default_home()
    tools = make_tools(home, args.ollama_url)
    note(f"始めました（記録のある日 {len(tools.reader.days())}）")
    try:
        Server(tools, stdout_writer()).serve(sys.stdin.buffer)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
