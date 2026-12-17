"""LifeLog PC: Claude（Anthropic の API）に頼む部品（2026-11-13。本人の決定で、鍵はこの PC にだけ置く）。

- 鍵: 環境変数 ANTHROPIC_API_KEY、無ければ %LOCALAPPDATA%\\LifeLogPC\\claude-key.txt の最初の空でない1行。
  鍵は記録（log.txt）・答え・エラー・/hello・見守りの画面のどこにも出さない（scrub で消してから外に出す）。
- 設定（無くてよい）: %LOCALAPPDATA%\\LifeLogPC\\claude-config.json
  {"monthly_usd": 100, "work": true, "judge": true, "judge_daily": 400,
   "daily_caps": {"<purpose の前方一致>": usd}, "stopped": ["<purpose>"]}
  2026-11-15（強化案 37。母艦の scripts/claude_call.py も同じ決まり）: stopped にある purpose は頼まない。daily_caps は、
  その日（この PC のローカルの日付）のその purpose の帳簿の合計が上限に届いたら頼まない（前方一致のうち一番長いもの）。
  どちらも 409 {"error", "purpose_off": "stopped"|"daily_cap"}（402 の今月の上限とは分ける。アプリはその用途だけを
  今までの作り方に戻す）。GET /costs（settle.py）が今月・見込み・今日の用途ごとの額を返す。
  2026-11-25（s26 軽2・取り決め K7）: 1 日の上限は月の残りから決め直す（today_cap。"auto_caps": false で今までどおり）。
  GET /costs の today の行に省ける "cap_today"（今日の上限）・"effect"（止まると困ること 1 行）を足した。
- 帳簿: %LOCALAPPDATA%\\LifeLogPC\\claude-usage.jsonl に、1回ごとに1行足す（母艦の scripts も同じ帳簿に足す）。
  会話の文は書かない（数と値段だけ）。月は "at" の YYYY-MM。
- 上限: 頼む前に、今月の値段の合計が monthly_usd 以上なら断る（1回分だけ少し越えるのはよい）。
- POST /claude・GET /claude/usage（lifelog_pc.py から呼ぶ。http_post・http_usage）
- 割れた行の審判（精6。judge）: 多数決の食い違いの大きい行で、候補の番号だけを Claude に選んでもらう。
  新しい文は書かせない。番号が正しくなければ、多数決の選んだ文のまま。
anthropic の部品（anthropic==2.8.0）は、頼むときに初めて読み込む（無くても PC はいつもどおり動く）。
"""

from __future__ import annotations

import base64
import datetime
import json as _json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

# MARK: - 値段（100 万トークンあたりのドル。入力・出力。claude-api の 2026-10 の表）

PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
HAIKU = "claude-haiku-5-5"
HAIKU_LONG = (0.50, 2.50)        # 頼む文が 10 万トークンを越えたときの haiku の値段
HAIKU_LONG_OVER = 100_000
CACHE_READ = 0.1                 # 覚えておいた分を読む: 入力の 0.1 倍
CACHE_WRITE = 1.25               # 覚えさせる（5 分）: 入力の 1.25 倍
BATCH = 0.5                      # Message Batches: 全部 0.5 倍
SEARCH_USD = 10.0 / 1000         # web 検索 1 回
UNKNOWN_PRICE = PRICES["claude-opus-5-5"]  # 表に無いモデルは、いちばん高い値段で数える

TIERS = {"light": "claude-haiku-5-5", "standard": "claude-sonnet-5-5", "deep": "claude-opus-5-5"}
# opus・sonnet は、混んでいるときに Anthropic の側で別のモデルに替えてもらう（Batches では使わない）
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5")

# 2026-12-18 本人「API のお金を減らしたい・可能な限りサブスクで吸収したい」→「母艦と家の PC 両方」。
# 家の PC の重い頼みのうち、iPhone を待たせない物（夜の読み直し・Opus のまとめ）は、まず定額の枠（subscription.py・
# claude -p）で頼み、だめなら（枠切れ・ログイン切れ・母艦の state/claude_route.json の on が false）今までどおり API。
# iPhone からの POST /claude は待たせないよう API のまま（http_post が route=False）
SUBSCRIPTION_FIRST = ("night-review", "deep-read")
SUB_TIMEOUT_TIMES = 3   # 定額の枠は API より遅いので、待つ秒は API の 3 倍（最低は route の timeout）
DEFAULTS = {"monthly_usd": 100.0, "work": True, "judge": True, "judge_daily": 400, "daily_caps": {}, "stopped": []}
# 用途ごとの止め・1日の上限で断るときの番号（2026-11-15。強化案 37）。402（今月の上限）・403（職場）と分けるのは、
# アプリがその用途だけを今までの作り方に戻し、ほかの用途は Claude に頼み続けられるようにするため
PURPOSE_OFF = 409

PURPOSE = re.compile(r"[0-9A-Za-z_.:-]{1,40}")
PROMPT_MAX = 200_000
BODY_LIMIT = 1_000_000
DEFAULT_TOKENS = 1024
MAX_TOKENS = 8192
# この PC の中から頼むときの上限（POST /claude の頼みは MAX_TOKENS まで。s51 の Opus のまとめは考える分も入るので長い）
CALL_MAX_TOKENS = 16_000
EFFORTS = ("low", "medium", "high", "xhigh")
TIMEOUT = 120.0

# 試すとき（v11checks）は、ここを作り物の相手に替える（本物の鍵・ネットは使わない）
CLIENT_FACTORY: Callable | None = None

_ledger_lock = threading.Lock()


def home() -> Path:
    """%LOCALAPPDATA%\\LifeLogPC（確かめるときは、isolate_home が替えた LOCALAPPDATA の下）"""
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "LifeLogPC"


def key_path() -> Path:
    return home() / "claude-key.txt"


def config_path() -> Path:
    return home() / "claude-config.json"


def ledger_path() -> Path:
    return home() / "claude-usage.jsonl"


# MARK: - 鍵（どこにも出さない）


def load_key() -> str | None:
    """環境変数 ANTHROPIC_API_KEY、無ければ claude-key.txt の最初の空でない1行。無ければ None"""
    value = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if value:
        return value
    try:
        text = key_path().read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line
    return None


_KEYLIKE = re.compile(r"sk-ant-[0-9A-Za-z_\-]{4,}")


def scrub(text: object, key: str | None = None) -> str:
    """文から鍵（と、鍵に見える文字の並び）を消す。外に出す文は、全部これを通す"""
    out = str(text)
    for k in {key, load_key()}:
        if k and len(k) >= 8:
            out = out.replace(k, "[鍵]")
    return _KEYLIKE.sub("[鍵]", out)


class ClaudeError(Exception):
    """Claude に頼めなかった。status は HTTP の答えの番号、body は返す中身（鍵は入れない）"""

    def __init__(self, status: int, message: str, **extra) -> None:
        super().__init__(message)
        self.status = status
        self.body = {"error": message, **extra}


# MARK: - 設定


def load_config() -> dict:
    """claude-config.json（無い・読めない・おかしな値は既定に）"""
    config = dict(DEFAULTS)
    try:
        data = _json.loads(config_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return config
    if not isinstance(data, dict):
        return config
    usd = data.get("monthly_usd")
    if isinstance(usd, (int, float)) and not isinstance(usd, bool) and 0 <= usd <= 100_000:
        config["monthly_usd"] = float(usd)
    for name in ("work", "judge"):
        if isinstance(data.get(name), bool):
            config[name] = data[name]
    daily = data.get("judge_daily")
    if isinstance(daily, int) and not isinstance(daily, bool) and 0 <= daily <= 100_000:
        config["judge_daily"] = daily
    # 2026-11-15（強化案 37。母艦の scripts/claude_call.py も同じ読み方）: 省ける2つ
    caps = data.get("daily_caps")
    if isinstance(caps, dict):
        config["daily_caps"] = {k: float(v) for k, v in caps.items()
                                if isinstance(k, str) and 0 < len(k) <= 40 and isinstance(v, (int, float))
                                and not isinstance(v, bool) and 0 <= v <= 100_000}
    stopped = data.get("stopped")
    if isinstance(stopped, list):
        config["stopped"] = sorted({s for s in stopped if isinstance(s, str) and 0 < len(s) <= 40})
    if isinstance(data.get("auto_caps"), bool):  # s26 軽2・K7: false で 1 日の上限を月の残りから決めない
        config["auto_caps"] = data["auto_caps"]
    return config


def cap_for(purpose: str, caps: dict) -> tuple[str, float] | None:
    """purpose に効く1日の上限（前方一致のうち、いちばん長いもの）。無ければ None"""
    best = None
    for prefix, usd in caps.items():
        if purpose.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, usd)
    return best


def purpose_gate(purpose: str, config: dict | None = None, day: str | None = None) -> tuple[str, str] | None:
    """この用途を今は頼まないなら (わけの印 "stopped"|"daily_cap", 文)。頼んでよければ None。
    daily_cap は、その日（この PC のローカルの日付）のその用途の台帳の合計が上限に届いたとき"""
    config = config or load_config()
    if purpose in config.get("stopped", []):
        return "stopped", "この用途は止めてあります（claude-config.json の stopped）"
    found = cap_for(purpose, config.get("daily_caps") or {})
    if found is not None:
        cap = today_cap(purpose, config, day=day)
        if cap is not None and LEDGER.day_usd(day or today(), purpose) >= cap:
            return "daily_cap", f"この用途の今日の上限 ${cap:.2f} に届きました"
    return None


# MARK: - 1 日の上限を月の残りから決める（s26 軽2・取り決め K7。母艦の scripts/claude_call.py も同じ決め方）
#
#   今日の上限(用途) = min(基の上限×4, max(基の上限, 月の残り×0.8 ÷ 月の残り日数 × 用途の直近 7 日の割合))
# - 基の上限: daily_caps の前方一致のうち一番長いもの（今までの上限）。基の上限が無い用途は上限なし（今までどおり）
# - 月の残り: monthly_usd − 今月の合計（0 より下は 0）。月の残り日数: 今日を入れて月末まで
# - 用途の直近 7 日の割合: 昨日までの 7 日の、その基の上限（前方一致の名前）に入る用途の合計 ÷ 基の上限のある用途の合計。
#   その 7 日に 1 回も使っていない用途と、7 日の合計が 0 のときは 1/用途の数（用途の数＝daily_caps の数）
# - claude-config.json の "auto_caps": false で今までの決まり（基の上限のまま）。初めはオン。月 $100 の上限は変えない

AUTO_CAP_TIMES = 4.0
AUTO_CAP_SPEND = 0.8
AUTO_CAP_DAYS = 7


def month_days_left(day: str) -> int:
    """今日を入れて月末まで何日か"""
    moment = datetime.date.fromisoformat(day)
    following = (moment.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    return (following - moment).days


def recent_shares(caps: dict, day: str, days: int = AUTO_CAP_DAYS) -> dict[str, float]:
    """基の上限の名前 → 昨日までの days 日の使った割合（使っていない名前は入れない）"""
    moment = datetime.date.fromisoformat(day)
    by_prefix: dict[str, float] = {}
    for back in range(1, days + 1):
        for purpose, usd in LEDGER.day_by_purpose((moment - datetime.timedelta(days=back)).isoformat()).items():
            found = cap_for(purpose, caps)
            if found is not None and usd > 0:
                by_prefix[found[0]] = by_prefix.get(found[0], 0.0) + usd
    total = sum(by_prefix.values())
    return {k: v / total for k, v in by_prefix.items()} if total > 0 else {}


def today_cap(purpose: str, config: dict | None = None, day: str | None = None) -> float | None:
    """その用途の今日の上限（基の上限が無ければ None）"""
    config = config or load_config()
    caps = config.get("daily_caps") or {}
    found = cap_for(purpose, caps)
    if found is None:
        return None
    base = float(found[1])
    if config.get("auto_caps") is False or base <= 0:
        return base
    day = day or today()
    left = max(0.0, float(config.get("monthly_usd") or 0.0) - LEDGER.month(day[:7])["usd"])
    shares = recent_shares(caps, day)
    share = shares.get(found[0], 1.0 / max(1, len(caps)))
    dynamic = left * AUTO_CAP_SPEND / month_days_left(day) * share
    return round(min(base * AUTO_CAP_TIMES, max(base, dynamic)), 4)


# 止まると困ること（1 行。費用の画面の「今日はここまで」に添える。s26 軽2・K7 の effect。無い用途は出さない・仮）
EFFECTS = {
    "today-plan": "今日の三つが朝の分のまま新しくならない",
    "night-review": "夜の読み直し（話し手が違うかもの疑い）が出ない",
    "brief-compare": "朝のまとめの比べが片方だけになる",
    "people-pages": "人のページの「いまの様子」が前のまま",
    "proposals": "母艦からの新しい提案が出ない",
    "proposal-research": "提案の下調べが付かない",
    "minutes": "会議のまとめが下書きのまま",
    "correct": "聞き違いの直しの候補が出ない",
    "misheard": "聞き違いの見つけ出しが止まる",
    "weekly": "週のふり返りが前の週のまま",
    "week": "週のまとめが前の週のまま",
    "place-guess": "場所の名前の見当が付かない（町と駅だけ）",
    "rehearse-seeds": "話す練習の種が前のまま",
    "day": "1 日のまとめが Claude なしの形になる",
    "threads": "話題の糸が前のまま",
    "threads-daily": "今日の話題の糸が増えない",
    "broadcast": "便りの文が決まった形のままになる",
    "headline": "会話の見出しが機械の決まりの形になる",
    "notes": "会話のメモが付かない",
    "unify": "同じ話のまとめが分かれたまま",
    "tasks": "会話からのタスクの候補が言葉の決まりだけになる",
    "promises": "約束の拾い出しが言葉の決まりだけになる",
    "activity": "1 日の動きの説明が数だけになる",
    "questions": "母艦からの問いが増えない",
    "prep": "会う前の一枚が前のまま",
    "mark-sure": "「まとめて OK」の印が増えない",
    "photo-notes": "写真の控えが増えない",
    "photo-sign": "写真の看板・レシートが読まれない",
    "checks": "正しさの抜き取りが増えない",
    "wish": "欲しい物の拾い出しが止まる",
    "digest-fallback": "日次ダイジェストの代役が動かない",
    "replies": "返事の下書きが出ない",
    "meeting-live": "会議中の耳打ちが止まる",
    "speaking-coach": "話し方の成績表が前のまま",
    "link-search": "つながりの探し直しが止まる",
    "profile-candidates": "プロフィールの候補が増えない",
    "asr-judge": "割れた行は多数決の文のまま",
    "honne": "本音メモの読み直しが止まる",
    "askmother": "「聞く」の答えが探した文だけになる",
    "paypay-shot": "PayPay の写真が読まれない",
    "s25-precheck": "迷った問いを先に見ない（今の問いのまま）",
    "know-": "見立て・自分を知る分の作り直しが止まる",
    "deep-read": "Opus のまとめ（昼・夕方・夜）と議事録の作り直しが出ない",
}


def effect_for(purpose: str) -> str | None:
    best = None
    for prefix, text in EFFECTS.items():
        if purpose.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, text)
    return best[1] if best is not None else None


# MARK: - 値段と帳簿


def cost(model: str, tokens_in: int, tokens_out: int, cache_read: int = 0, cache_write: int = 0,
         batch: bool = False, searches: int = 0) -> float:
    """1回分のドル。input_tokens は覚えておいた分を含まない（Anthropic の usage の数え方）"""
    price_in, price_out = PRICES.get(model, UNKNOWN_PRICE)
    if model == HAIKU and tokens_in + cache_read + cache_write > HAIKU_LONG_OVER:
        price_in, price_out = HAIKU_LONG
    usd = (tokens_in * price_in + cache_read * price_in * CACHE_READ + cache_write * price_in * CACHE_WRITE
           + tokens_out * price_out) / 1_000_000 + searches * SEARCH_USD
    if batch:
        usd *= BATCH
    return round(usd, 6)


def now_iso(when: float | None = None) -> str:
    moment = datetime.datetime.fromtimestamp(time.time() if when is None else when)
    return moment.astimezone().isoformat(timespec="seconds")


def append_ledger(entry: dict) -> None:
    """帳簿に1行足す（UTF-8・BOM なし）。会話の文は入れない"""
    row = {"at": entry.get("at") or now_iso(), "who": entry.get("who") or "pc",
           "purpose": str(entry.get("purpose") or "")[:40], "model": str(entry.get("model") or ""),
           "in": int(entry.get("in") or 0), "out": int(entry.get("out") or 0),
           "cache_read": int(entry.get("cache_read") or 0), "cache_write": int(entry.get("cache_write") or 0),
           "batch": bool(entry.get("batch")), "searches": int(entry.get("searches") or 0),
           "usd": float(entry.get("usd") or 0.0)}
    # 2026-12-03（s51）: 定額の枠で頼んだ分の印（母艦の claude_call.py と同じ。usd は 0 で、API ならの目安を usd_equiv に）
    if entry.get("via") == "subscription":
        row["via"] = "subscription"
        row["usd_equiv"] = round(float(entry.get("usd_equiv") or 0.0), 6)
    path = ledger_path()
    with _ledger_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(_json.dumps(row, ensure_ascii=False) + "\n")


class _Ledger:
    """帳簿の合計（増えた所だけ読み足す。母艦が同じファイルに足しても数える）"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset(None)

    def reset(self, path: Path | None) -> None:
        self.path = path
        self.pos = 0
        self.months: dict[str, dict] = {}
        self.days: dict[str, dict[str, int]] = {}
        self.days_usd: dict[str, dict[str, float]] = {}

    def add(self, row: dict) -> None:
        at = row.get("at")
        if not isinstance(at, str) or not re.match(r"\d{4}-\d{2}-\d{2}", at):
            return
        usd = row.get("usd")
        usd = float(usd) if isinstance(usd, (int, float)) and not isinstance(usd, bool) and usd >= 0 else 0.0
        purpose = str(row.get("purpose") or "")[:40] or "?"
        who = str(row.get("who") or "")[:20] or "?"
        month = self.months.setdefault(at[:7], {"usd": 0.0, "calls": 0, "by_purpose": {}, "by_who": {},
                                                "purpose_calls": {}})
        month["usd"] += usd
        month["calls"] += 1
        month["by_purpose"][purpose] = month["by_purpose"].get(purpose, 0.0) + usd
        month["by_who"][who] = month["by_who"].get(who, 0.0) + usd
        month["purpose_calls"][purpose] = month["purpose_calls"].get(purpose, 0) + 1
        day = self.days.setdefault(at[:10], {})
        day[purpose] = day.get(purpose, 0) + 1
        spent = self.days_usd.setdefault(at[:10], {})
        spent[purpose] = spent.get(purpose, 0.0) + usd

    def refresh(self) -> None:
        path = ledger_path()
        with self.lock:
            if path != self.path:
                self.reset(path)
            try:
                size = path.stat().st_size
            except OSError:
                self.reset(path)
                return
            if size < self.pos:  # 作り直された
                self.reset(path)
            if size == self.pos:
                return
            try:
                with path.open("rb") as f:
                    f.seek(self.pos)
                    data = f.read(size - self.pos)
            except OSError:
                return
            end = data.rfind(b"\n")
            if end < 0:
                return
            for raw in data[:end].splitlines():
                try:
                    row = _json.loads(raw.decode("utf-8-sig"))
                except (UnicodeDecodeError, ValueError):
                    continue
                if isinstance(row, dict):
                    self.add(row)
            self.pos += end + 1

    def month(self, month: str) -> dict:
        self.refresh()
        with self.lock:
            got = self.months.get(month) or {"usd": 0.0, "calls": 0, "by_purpose": {}, "by_who": {},
                                             "purpose_calls": {}}
            return {"usd": got["usd"], "calls": got["calls"], "by_purpose": dict(got["by_purpose"]),
                    "by_who": dict(got["by_who"]), "purpose_calls": dict(got.get("purpose_calls") or {})}

    def day_calls(self, day: str, purpose: str) -> int:
        self.refresh()
        with self.lock:
            return int((self.days.get(day) or {}).get(purpose, 0))

    def day_usd(self, day: str, purpose: str) -> float:
        self.refresh()
        with self.lock:
            return float((self.days_usd.get(day) or {}).get(purpose, 0.0))

    def day_by_purpose(self, day: str) -> dict[str, float]:
        self.refresh()
        with self.lock:
            return dict(self.days_usd.get(day) or {})


LEDGER = _Ledger()


def this_month(when: float | None = None) -> str:
    return time.strftime("%Y-%m", time.localtime(time.time() if when is None else when))


def today(when: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(time.time() if when is None else when))


def month_usd(month: str | None = None) -> float:
    return round(LEDGER.month(month or this_month())["usd"], 6)


def available() -> bool:
    """鍵があり、今月の上限に届いていないか（/hello の features の "claude"）"""
    try:
        return load_key() is not None and month_usd() < load_config()["monthly_usd"]
    except Exception:  # noqa: BLE001 — 分からなければ使えないことにする
        return False


def usage_report() -> dict:
    """GET /claude/usage の中身（鍵は入れない）"""
    month = this_month()
    got = LEDGER.month(month)
    cap = load_config()["monthly_usd"]
    by_who = {"pc": 0.0, "mothership": 0.0}
    by_who.update(got["by_who"])
    return {"available": load_key() is not None and got["usd"] < cap, "month": month,
            "month_usd": round(got["usd"], 6), "cap_usd": cap, "calls": got["calls"],
            "by_purpose": {k: round(v, 6) for k, v in sorted(got["by_purpose"].items())},
            "by_who": {k: round(v, 6) for k, v in sorted(by_who.items())}}


def projected(spent: float, when: float | None = None) -> float:
    """今月の終わりの見込み（今月のここまでの額を、過ぎた日数で割って月の日数を掛ける。過ぎた日数は 1 日から数える）"""
    moment = datetime.datetime.fromtimestamp(time.time() if when is None else when)
    start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    following = (start + datetime.timedelta(days=32)).replace(day=1)
    days_in_month = (following - start).days
    elapsed = max(1.0, (moment - start).total_seconds() / 86400)
    return round(spent * days_in_month / elapsed, 6)


def costs_report(when: float | None = None) -> dict:
    """GET /costs の中身（2026-11-15。強化案 37。共有の帳簿から。鍵は入れない）。
    today は、今日使った用途と、止めてある用途（使っていなくても出す）。多い順"""
    month = this_month(when)
    day = today(when)
    config = load_config()
    got = LEDGER.month(month)
    spent_today = LEDGER.day_by_purpose(day)
    names = set(spent_today) | set(config["stopped"])
    rows = []
    for purpose in names:
        found = cap_for(purpose, config["daily_caps"])
        row = {"purpose": purpose, "usd": round(spent_today.get(purpose, 0.0), 6),
               "cap": found[1] if found is not None else None, "stopped": purpose in config["stopped"]}
        # s26 軽2・K7（省ける）: 今日の上限（月の残りから決めたもの）と、止まると困ること 1 行
        cap_today = today_cap(purpose, config, day=day) if found is not None else None
        if cap_today is not None:
            row["cap_today"] = cap_today
        effect = effect_for(purpose)
        if effect:
            row["effect"] = effect
        rows.append(row)
    rows.sort(key=lambda r: (-r["usd"], r["purpose"]))
    by_month = [{"purpose": p, "usd": round(u, 6), "calls": int(got["purpose_calls"].get(p, 0))}
                for p, u in got["by_purpose"].items()]
    by_month.sort(key=lambda r: (-r["usd"], r["purpose"]))
    return {"available": True, "month": month, "month_usd": round(got["usd"], 6),
            "projected_usd": projected(got["usd"], when), "monthly_usd": config["monthly_usd"],
            "today": rows[:60], "month_by_purpose": by_month[:80]}


# MARK: - 頼む


def _client(key: str):
    if CLIENT_FACTORY is not None:
        return CLIENT_FACTORY(key)
    import anthropic  # 頼むときに初めて読み込む（無ければ ClaudeError）

    return anthropic.Anthropic(api_key=key, max_retries=2, timeout=TIMEOUT)


def _usage_numbers(response) -> dict:
    usage = getattr(response, "usage", None)

    def number(name: str) -> int:
        value = getattr(usage, name, 0) if usage is not None else 0
        return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    tool = getattr(usage, "server_tool_use", None) if usage is not None else None
    searches = getattr(tool, "web_search_requests", 0) if tool is not None else 0
    return {"in": number("input_tokens"), "out": number("output_tokens"),
            "cache_read": number("cache_read_input_tokens"), "cache_write": number("cache_creation_input_tokens"),
            "searches": int(searches) if isinstance(searches, int) and not isinstance(searches, bool) else 0}


def parse_json_text(text: str):
    """JSON の答えを読む（```json の囲み・前後の文があっても）。読めなければ ValueError"""
    body = (text or "").strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", body, re.S)
    if fenced:
        body = fenced.group(1)
    try:
        return _json.loads(body)
    except ValueError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        a, b = body.find(opener), body.rfind(closer)
        if 0 <= a < b:
            try:
                return _json.loads(body[a:b + 1])
            except ValueError:
                continue
    raise ValueError("JSON を読めません")


IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")
IMAGE_MAX = 4 * 1024 * 1024      # 1枚の大きさ（base64 にする前）
IMAGES_MAX = 4                   # 1回に渡す枚数


def image_blocks(images: list | None) -> list[dict]:
    """[(media_type, bytes)] を Claude の画像の部品に（2026-11-14。PayPay の写真）。おかしければ ValueError。
    画像はどこにも書かない（帳簿・記録にも、枚数と大きさ以外は残さない）"""
    blocks = []
    for item in images or []:
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError("画像は (種類, 中身) の組です")
        media_type, data = item
        if media_type not in IMAGE_TYPES:
            raise ValueError("画像の種類は JPEG・PNG・WebP・GIF です")
        if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= IMAGE_MAX:
            raise ValueError("画像が空か、大きすぎます（4MB まで）")
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": media_type,
                                                   "data": base64.b64encode(bytes(data)).decode("ascii")}})
    if len(blocks) > IMAGES_MAX:
        raise ValueError(f"画像は {IMAGES_MAX} 枚までです")
    return blocks


def call(system: str | None, prompt: str, json: bool = False, max_tokens: int = DEFAULT_TOKENS,
         tier: str = "light", purpose: str = "pc", work: bool = False, schema: dict | None = None,
         who: str = "pc", timeout: float | None = None, log: Callable[[str], None] | None = None,
         images: list | None = None, effort: str | None = None, route: bool | None = None) -> dict:
    """Claude に1回頼む。{"text", "data"（json のとき）, "model", "usd", "month_usd", "cap_usd"} を返す。
    images は [(media_type, bytes)]（2026-11-14。文の前に画像を置く）。
    effort は考える量（low・medium・high・xhigh。2026-12-03 s51。haiku には付けない。母艦の claude_call.ask と同じ）。
    route: 定額の枠（claude -p）を先に試すか。None なら SUBSCRIPTION_FIRST の用途だけ（2026-12-18）。
    頼めなければ ClaudeError（status と body。鍵は入れない）。おかしな頼み方は ValueError。"""
    if tier not in TIERS:
        raise ValueError("tier は light・standard・deep のどれかです")
    if not isinstance(purpose, str) or not PURPOSE.fullmatch(purpose):
        raise ValueError("purpose は英数字と _ . : - で 40 文字までです")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt がありません")
    pictures = image_blocks(images)
    config = load_config()
    cap = config["monthly_usd"]
    if work and not config["work"]:
        raise ClaudeError(403, "職場の会話は Claude に送らない設定です")
    if route is None:
        route = purpose in SUBSCRIPTION_FIRST
    if route and not pictures and purpose not in config["stopped"]:
        got = _via_subscription(system, prompt, json, tier, purpose, schema, who, timeout, log, effort, config)
        if got is not None:
            return got
    key = load_key()
    if key is None:
        raise ClaudeError(503, "Claude の鍵がありません")
    spent = month_usd()
    if spent >= cap:
        raise ClaudeError(402, "今月の上限に達しました", month_usd=round(spent, 6), cap_usd=cap)
    gate = purpose_gate(purpose, config)
    if gate is not None:
        raise ClaudeError(PURPOSE_OFF, gate[1], purpose_off=gate[0])
    model = TIERS[tier]
    if effort is not None and effort not in EFFORTS:
        raise ValueError("effort は low・medium・high・xhigh のどれかです")
    tokens = int(min(CALL_MAX_TOKENS, max(1, max_tokens)))
    content = pictures + [{"type": "text", "text": prompt}] if pictures else prompt
    kwargs: dict = {"model": model, "max_tokens": tokens, "messages": [{"role": "user", "content": content}]}
    if system:
        # 決まった長い頭の部分は覚えておいてもらう（毎回まったく同じ文にする）
        kwargs["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    output_config: dict = {}
    if json and schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    if effort and model != HAIKU:
        output_config["effort"] = effort
    if output_config:
        kwargs["output_config"] = output_config
    if timeout is not None:
        kwargs["timeout"] = timeout
    started = time.time()
    failure: ClaudeError | None = None
    response = None
    try:
        client = _client(key)
        if model in FALLBACK_MODELS:
            response = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
        else:
            response = client.messages.create(**kwargs)
    except ClaudeError:
        raise
    except ImportError:
        failure = ClaudeError(503, "Claude の部品（anthropic）が入っていません")
    except Exception as error:  # noqa: BLE001 — 何があっても、鍵を出さずに断る
        status = getattr(error, "status_code", None)
        name = type(error).__name__
        if status == 401:
            failure = ClaudeError(503, "Claude の鍵が使えません（鍵を確かめてください）")
        elif status == 429:
            failure = ClaudeError(429, "Claude が混んでいます。少し待ってから頼んでください")
        else:
            failure = ClaudeError(502, scrub(f"Claude に頼めませんでした: {name}" + (f"（{status}）" if status else ""),
                                             key))
    if failure is not None:
        # except の外で投げる（元のエラー＝鍵を含むかもしれないものを __context__ に残さない）
        raise failure
    used = _usage_numbers(response)
    answered = str(getattr(response, "model", "") or model)
    priced = answered if answered in PRICES else model
    usd = cost(priced, used["in"], used["out"], used["cache_read"], used["cache_write"], False, used["searches"])
    try:
        append_ledger({"who": who, "purpose": purpose, "model": answered, **used, "batch": False, "usd": usd})
    except OSError as error:
        if log:
            log(f"Claude の帳簿に書けませんでした: {type(error).__name__}")
    total = month_usd()
    stop = getattr(response, "stop_reason", None)
    text = "".join(str(getattr(block, "text", "") or "") for block in getattr(response, "content", None) or []
                   if getattr(block, "type", None) == "text")
    if log:
        # 頼んだ文と答えの中身は書かない（長さ・モデル・値段だけ）
        log(f"Claude（{purpose}・{answered}）: 入 {used['in']}+{used['cache_read']}（覚えた分）・出 {used['out']} トークン、"
            f"{len(prompt)} 文字" + (f"・画像 {len(pictures)} 枚" if pictures else "") + f" → {len(text)} 文字、${usd:.4f}（今月 ${total:.2f}／${cap:.0f}）、"
            f"{time.time() - started:.1f} 秒" + (f"、{stop}" if stop not in (None, "end_turn") else ""))
    if stop == "refusal":
        raise ClaudeError(422, "断られました", refusal=True)
    if stop == "max_tokens" and json:
        raise ClaudeError(502, "答えが長すぎて途中で切れました（max_tokens を増やしてください）")
    result = {"text": text, "model": answered, "usd": usd, "month_usd": round(total, 6), "cap_usd": cap}
    if json:
        try:
            result["data"] = parse_json_text(text)
        except ValueError:
            raise ClaudeError(502, "答えが JSON ではありませんでした") from None
    return result


def _via_subscription(system, prompt, as_json, tier, purpose, schema, who, timeout, log, effort, config) -> dict | None:
    """定額の枠で 1 回頼む（2026-12-18）。使わない・頼めなかったときは None（呼んだ側が API で頼む）"""
    try:
        import subscription
        plan = subscription.route_for(purpose, tier)
    except Exception:  # noqa: BLE001
        return None
    if plan is None:
        return None
    plan = dict(plan)
    plan["timeout"] = max(float(plan.get("timeout") or 300), float(timeout or 0) * SUB_TIMEOUT_TIMES)
    started = time.time()
    try:
        text, answered, equiv = subscription.ask(system, prompt, tier, schema if as_json else None, plan, purpose,
                                                 effort=effort)
        data = parse_json_text(text) if as_json else None
    except Exception as error:  # noqa: BLE001 — CliFailed・読めない答え。API に戻る
        if log:
            log(f"Claude（{purpose}）: 定額の枠で頼めず API に戻ります（{type(error).__name__}）")
        if not plan.get("fallback_api", True):
            raise ClaudeError(503, "定額の枠で頼めませんでした") from None
        return None
    try:
        append_ledger({"who": who, "purpose": purpose, "model": answered, "in": 0, "out": 0, "cache_read": 0,
                       "cache_write": 0, "searches": 0, "batch": False, "usd": 0.0,
                       "via": "subscription", "usd_equiv": round(float(equiv or 0.0), 6)})
    except OSError:
        pass
    if log:
        # 文の中身は書かない（長さ・モデル・秒・API ならの目安だけ）
        log(f"Claude（{purpose}・{answered}・定額の枠）: {len(prompt)} 文字 → {len(text)} 文字、"
            f"{time.time() - started:.1f} 秒（API なら ${float(equiv or 0.0):.4f}）")
    result = {"text": text, "model": answered, "usd": 0.0, "month_usd": round(month_usd(), 6),
              "cap_usd": config["monthly_usd"], "via": "subscription"}
    if as_json:
        result["data"] = data
    return result


# MARK: - POST /claude・GET /claude/usage


def parse_request(data: bytes) -> dict:
    """POST /claude の中身。おかしければ ValueError"""
    try:
        body = _json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("中身が JSON ではありません") from None
    if not isinstance(body, dict):
        raise ValueError("中身が JSON ではありません")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt がありません")
    if len(prompt) > PROMPT_MAX:
        raise ValueError(f"prompt が長すぎます（{PROMPT_MAX} 文字まで）")
    system = body.get("system")
    if system is not None and not isinstance(system, str):
        raise ValueError("system は文です")
    if system and len(system) > PROMPT_MAX:
        raise ValueError(f"system が長すぎます（{PROMPT_MAX} 文字まで）")
    as_json = body.get("json", False)
    if not isinstance(as_json, bool):
        raise ValueError("json は true か false です")
    tokens = body.get("max_tokens", DEFAULT_TOKENS)
    if isinstance(tokens, bool) or not isinstance(tokens, int) or not 1 <= tokens <= MAX_TOKENS:
        raise ValueError(f"max_tokens は 1〜{MAX_TOKENS} の数です")
    tier = body.get("tier", "light")
    if tier not in TIERS:
        raise ValueError("tier は light・standard・deep のどれかです")
    purpose = body.get("purpose", "app")
    if not isinstance(purpose, str) or not PURPOSE.fullmatch(purpose):
        raise ValueError("purpose は英数字と _ . : - で 40 文字までです")
    # work が無いときは「職場かもしれない」として扱う（職場を送らない設定のときに、うっかり送らない）
    work = body.get("work", True)
    if not isinstance(work, bool):
        raise ValueError("work は true か false です")
    return {"system": system or None, "prompt": prompt, "json": as_json, "max_tokens": tokens, "tier": tier,
            "purpose": purpose, "work": work}


def http_post(handler, data: bytes, log: Callable[[str], None]) -> None:
    try:
        request = parse_request(data)
    except ValueError as error:
        handler.send_json(400, {"error": str(error)})
        return
    try:
        got = call(request["system"], request["prompt"], json=request["json"], max_tokens=request["max_tokens"],
                   tier=request["tier"], purpose=request["purpose"], work=request["work"], who="pc", log=log,
                   route=False)   # iPhone のアプリからの頼みは待たせないよう API のまま（2026-11-26・12-18）
    except ClaudeError as error:
        log(f"{handler.client_address[0]} から /claude（{request['purpose']}）: {error.status} "
            f"{scrub(error.body.get('error', ''))}")
        handler.send_json(error.status, {k: (scrub(v) if isinstance(v, str) else v) for k, v in error.body.items()})
        return
    except Exception as error:  # noqa: BLE001 — 何があっても受け付けは続ける（鍵は出さない）
        log(f"/claude で答えを作れませんでした: {type(error).__name__}")
        handler.send_json(500, {"error": "Claude の答えを作れませんでした"})
        return
    handler.send_json(200, {"text": got["text"], "model": got["model"], "usd": got["usd"],
                            "month_usd": got["month_usd"], "cap_usd": got["cap_usd"]})


def http_usage(handler) -> None:
    try:
        handler.send_json(200, usage_report())
    except Exception as error:  # noqa: BLE001
        handler.send_json(500, {"error": f"帳簿を読めませんでした: {type(error).__name__}"})


# MARK: - 割れた行の審判（精6）

JUDGE_PURPOSE = "asr-judge"
JUDGE_BELOW = 0.5          # 食い違いの大きい行（多数決の確からしさがこれより小さい。log.txt の「食い違いの大きい行」と同じ）
JUDGE_BATCH = 40           # 1回で見てもらう行の数
JUDGE_MAX_LINES = 160      # 1つの区切りで見てもらう行の数の上限
JUDGE_CANDIDATES = 8
JUDGE_TOKENS = 2048
JUDGE_TIMEOUT = 60.0
JUDGE_SYSTEM = (
    "あなたは日本語の音声認識の審判です。\n"
    "入力は JSON で、lines の各行に、いくつかの音声認識エンジンが同じ音声から書いた候補 candidates があります。\n"
    "各行について、実際に話されたとおりである見込みがいちばん高い候補を、candidates の番号（0 から）で1つ選びます。\n"
    "決まり:\n"
    "- 新しい文を書いてはいけません。候補を直す・混ぜる・言い換えることもしません。答えるのは番号だけです。\n"
    "- before と after はその行の前後の行で、文脈の手がかりです。選ぶ対象ではありません。\n"
    "- words は本人が登録した言葉（人や場所の名前など）です。候補の中にその言葉を正しく書いたものがあれば重んじます。\n"
    "- 日本語として意味の通る候補を選びます。同じくらいなら、小さい番号を選びます。\n"
    "- 答えは JSON だけで、{\"picks\": [{\"line\": 行の番号, \"index\": 候補の番号}]} の形にします。"
)
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"picks": {"type": "array", "items": {
        "type": "object", "properties": {"line": {"type": "integer"}, "index": {"type": "integer"}},
        "required": ["line", "index"], "additionalProperties": False}}},
    "required": ["picks"], "additionalProperties": False,
}


def judge_candidates(line: dict) -> list[str]:
    """審判に出す候補（0 番は多数決が選んだ文。ほかはモデルごとの違う文。同じ文は1つ）"""
    out = [str(line.get("text") or "").strip()]
    votes = line.get("votes") if isinstance(line.get("votes"), dict) else {}
    for text in list(votes.values()) + list(line.get("alternatives") or []):
        text = str(text or "").strip()
        if text and text not in out:
            out.append(text)
    return [t for t in out if t][:JUDGE_CANDIDATES]


def split_lines(lines: list[dict]) -> list[int]:
    """審判に出す行の番号（食い違いの大きい行で、違う候補が2つ以上あるもの）"""
    picked = []
    for i, line in enumerate(lines):
        confidence = line.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or confidence >= JUDGE_BELOW:
            continue
        if len(judge_candidates(line)) >= 2:
            picked.append(i)
    return picked[:JUDGE_MAX_LINES]


def judge_gate(work: bool | None) -> str | None:
    """審判を使えるか。使えなければ理由（記録用の短い文）。work は区切りが職場の会話か（None は分からない）"""
    config = load_config()
    if not config["judge"]:
        return "使わない設定"
    if load_key() is None:
        return "鍵が無い"
    if not config["work"] and work is not False:
        return "職場（かもしれない）の会話は送らない設定"
    if month_usd() >= config["monthly_usd"]:
        return "今月の上限"
    if LEDGER.day_calls(today(), JUDGE_PURPOSE) >= config["judge_daily"]:
        return "今日の回数の上限"
    gate = purpose_gate(JUDGE_PURPOSE, config)
    if gate is not None:
        return "止めた用途" if gate[0] == "stopped" else "今日の額の上限"
    return None


def validate_picks(data, asked: dict[int, int]) -> dict[int, int]:
    """Claude の答えから、正しい番号だけを取り出す。asked は {行の番号: 候補の数}。おかしなものは捨てる"""
    picks: dict[int, int] = {}
    items = data.get("picks") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return picks
    for item in items:
        if not isinstance(item, dict):
            continue
        line, index = item.get("line"), item.get("index")
        if isinstance(line, bool) or isinstance(index, bool) or not isinstance(line, int) or not isinstance(index, int):
            continue
        if line in asked and line not in picks and 0 <= index < asked[line]:
            picks[line] = index
    return picks


def judge(lines: list[dict], hints: list[str] | None = None, work: bool | None = None,
          log: Callable[[str], None] | None = None) -> dict:
    """食い違いの大きい行を Claude に番号で選んでもらい、lines をその場で直す。数だけを返す:
    {"split", "asked", "changed", "calls", "usd", "skipped"（使えなかった理由）}。
    審判が番号を返した行には "judge": {"picked", "model"} を付け、文を替えた行には "before"（前の文）も付ける
    （前の文は "alternatives" にも残す）。答えが無い行・番号がおかしい行は、多数決の文のまま（"judge" も付けない）。"""
    targets = split_lines(lines)
    result = {"split": len(targets), "asked": 0, "changed": 0, "calls": 0, "usd": 0.0, "skipped": None}
    if not targets:
        return result
    for begin in range(0, len(targets), JUDGE_BATCH):
        reason = judge_gate(work)
        if reason:
            result["skipped"] = reason
            break
        part = targets[begin:begin + JUDGE_BATCH]
        candidates = {i: judge_candidates(lines[i]) for i in part}
        rows = []
        for i in part:
            rows.append({"line": i, "candidates": candidates[i],
                         "before": str(lines[i - 1].get("text") or "") if i > 0 else "",
                         "after": str(lines[i + 1].get("text") or "") if i + 1 < len(lines) else ""})
        prompt = _json.dumps({"words": [str(w) for w in (hints or [])][:80], "lines": rows},
                             ensure_ascii=False, sort_keys=True)
        try:
            got = call(JUDGE_SYSTEM, prompt, json=True, max_tokens=JUDGE_TOKENS, tier="light", purpose=JUDGE_PURPOSE,
                       work=work is not False, schema=JUDGE_SCHEMA, timeout=JUDGE_TIMEOUT, log=log)
        except ClaudeError as error:
            result["skipped"] = scrub(error.body.get("error", ""))
            if error.status in (402, 403, 503, PURPOSE_OFF):
                break
            continue
        except Exception as error:  # noqa: BLE001 — 審判が使えなくても、多数決の文で続ける
            result["skipped"] = type(error).__name__
            continue
        result["calls"] += 1
        result["usd"] = round(result["usd"] + got["usd"], 6)
        picks = validate_picks(got.get("data"), {i: len(c) for i, c in candidates.items()})
        result["asked"] += len(part)
        for i, index in picks.items():
            line = lines[i]
            chosen = candidates[i][index]
            line["judge"] = {"picked": index, "model": got["model"]}
            if chosen == str(line.get("text") or "").strip():
                continue
            before = str(line.get("text") or "")
            line["judge"]["before"] = before
            line["text"] = chosen
            # 言葉ごとの時刻は前の文を書いたモデルのものなので外す。前の文は候補に残す（あとで比べられるように）
            line.pop("words", None)
            line["alternatives"] = [t for t in candidates[i] if t != chosen]
            result["changed"] += 1
    return result
