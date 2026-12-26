"""LifeLog PC: Opus のまとめ読み（s51。2026-12-03。本人の決定）。

その日の会話の文字を Claude の Opus（claude.py の deep）にまるごと読ませて、まとめと会議の議事録を作る。
材料は、アプリの記録（store.day）の文と、あれば母艦の archive/plaud の PLAUD の公式の文字起こし。
2 つは時刻を合わせて 1 本に並べる（PLAUD の時刻は judgecheck.estimate_t0 で記録の文に合わせる。合わなければ startTime）。

- いつ（この PC の時刻。claude-config.json の "deep_read_times" で替えられる）:
  - noon（平日 12:00。00:00〜12:00 を読む）・four（平日 16:00。12:00〜16:00 と、同じ日の noon のまとめ）
  - night（毎日 23:00。その日の全部。次の日の 12:00 までなら取り戻す）
  - その枠の次の枠の時刻を過ぎたら、その枠は飛ばす（PC が止まっていた日の分をまとめて頼まない）
  - PLAUD が後から届いたら（その日の PLAUD のファイルの印が night のときと変わったら。3 日前まで）、night を作り直す
- 頼み方: 1 回目でまとめと会議の場面（15 分以上・要点 3 つまで）を出させる。night だけ、会議ごとに 2 回目でその時間の文だけを
  読ませて議事録にする（昼・夕方は要点だけにして、議事録は夜に 1 回。同じ会議を 2 回議事録にしない）。
  決まったこと・宿題には根拠の文（quote）を写させ、材料の文に無ければ「要確認」の印を付ける（捨てない）。
  会社の会話も読む（claude.call の work=True。"work": false の設定なら頼まない）。
- 1 日の上限: claude-config.json の "deep_read_usd"（既定 3.00 ドル。その日の deep-read の帳簿の合計と、次の 1 回の多めの
  見積りで決める）。"deep_read": false で使わない。月の上限・用途の止め（"stopped"）は claude.call が守る。
- 置き場所: HOME/deep-read/<日>-<枠>.json と .md（60 日より古いものは消す）。読む人向けの .md は、ドライブの
  「マイドライブ/LifeLog/Opus のまとめ/<日> <時刻> <名前>.md」にも置く（"deep_read_folder" で替えられる。無ければ置かない）。
- 仕事の結びつけ（2026-12-03 s51。本人の決定で夜だけ）: night（平日か、その日の仕事のまとめがある日）は、母艦の
  案件の手引き（state/s32_work_guide.md）と、仕事の台帳の開いている項目（state/work_for_app.json の項目を
  state/s36m_refs.json の W-番号で）を前置きに、その日の仕事のまとめ（archive/work-digest/YYYY/MM/DD.md。職場の AI の答え）を
  材料に足す。決まったこと・宿題に台帳の W-番号（無ければ「新」）を付けさせ、台帳の項目の動き（進んだ・済んだらしい・止まっている）を
  候補として出させる。台帳は書き換えない（閉じるのは今までどおり本人と母艦）。一覧に無い番号は捨てる。
  claude-config.json の "deep_read_work": false で使わない。
- 確かな繋がり（2026-12-19 追記 34-22）: night には、その日の母艦の繋がり（digests/links/<日>.jsonl）のうち tier が「確か」のものだけを
  短い 1 行ずつ（12 本まで・1 日 約 1,000 トークンの見込み＝仮）参考として足す。たぶん・切ったもの・"ai": false・職場の出来事は入れない。
  claude-config.json の "deep_read_links": false で使わない（既定は使う）。"deep_read_links_max" で本数を替えられる（0〜30）。
- 定額の枠（2026-12-03 s51。本人「API がやばそうだったら Opus のまとめを定額の枠に」）: 今月の API の合計が
  claude-config.json の "deep_read_sub_over"（既定 80 ドル。null で使わない）以上なら、Claude Code の claude -p（subscription.py）で
  頼む。API には戻さない（だめなら 15 分おきに 3 回まで頼み直して、その枠はやめる）。帳簿には usd 0・via "subscription"・
  usd_equiv（API ならの目安）で書く。定額の枠の週の上限は本人の Claude と同じ枠。
- 夜は Fable（2026-12-05 s54。本人「定額で Fable」）: night（会議ごとの議事録も）は、まず定額の枠の Fable で頼む。
  12/4 の比べで、決まっていないことを「決まったこと」に入れず、宿題の落としも少なかったため（1 日分の比べ。仮説）。
  考える深さは今までと同じ medium。API の Fable は使わない（Opus の 2 倍の値段）。定額の枠がだめなとき
  （枠切れ・ログイン切れなど）は、その回だけ今までの道（Opus。API か、80 ドル越えなら定額の枠）で作る。
  claude-config.json の "deep_read_night_model"（既定 "fable"。"opus" で定額の枠の Opus・null で今までの道だけ）で替えられる。
- 記録（log.txt）には、数とドルだけを書く（文・名前・題は書かない）。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

import claude
import judgecheck
import notme
import s63pmcp_links

PURPOSE = "deep-read"
TIER = "deep"
FOLDER = "deep-read"
STATE_FILE = "state.json"
OUT_NAME = "Opus のまとめ"
DRIVE_LIFELOG = Path("マイドライブ") / "LifeLog"
MANUAL = Path("docs") / "manual-for-ai.md"    # 母艦の「AI への取扱説明書」（あれば前置きに入れる）
WORK_GUIDE = Path("state") / "s32_work_guide.md"   # 母艦の案件の手引き（AI が読む正本・週 1 で作り直される）
WORK_LEDGER = Path("state") / "work_for_app.json"  # 仕事の台帳（アプリの仕事の画面と同じもの）
WORK_REFS = Path("state") / "s36m_refs.json"       # 台帳の項目の W-番号（一度付けたら変わらない）
WORK_DIGEST = Path("archive") / "work-digest"      # 仕事のまとめの日ごとの写し（YYYY/MM/DD.md）
GUIDE_CHARS = 30_000
LEDGER_MAX = 260
LEDGER_TEXT = 90
DIGEST_CHARS = 20_000
LEDGER_MOVES = ("進んだ", "済んだらしい", "止まっている")

SLOTS = ("noon", "four", "night")
DEFAULT_TIMES = {"noon": "12:00", "four": "16:00", "night": "23:00"}
LABELS = {"noon": "午前のまとめ", "four": "午後のまとめ", "night": "1日のまとめ"}
WEEKDAYS_ONLY = {"noon": True, "four": True, "night": False}
NIGHT_CATCHUP_HOUR = 12        # 前の日の night を、次の日のこの時刻まで取り戻す

DEFAULT_USD = 3.00
DEFAULT_SUB_OVER = 80.0        # 今月の API がこれ以上なら定額の枠で頼む（本人の決定）
SUB_TIMEOUT = 900              # 定額の枠で 1 回待つ秒（1 日分を読むと 1〜2 分。多めに）
MAX_CHARS = 150_000            # 1 回に渡す文の長さの上限（越えたら、PLAUD のある分のアプリの文から落とす）
MEETING_CHARS = 80_000
MIN_LINES = 5                  # これより少なければ頼まない
MEETING_MIN = 15 * 60
MEETING_MAX = 8
MEETING_PAD = 120              # 会議の前後に足して読む秒
GAP_MARK = 10 * 60             # これより長く文が無ければ印の行を入れる
OVERVIEW_TOKENS = 12_000         # 考える分も入る（effort medium で 1 日分の 1 回目に約 6,000 使った。2026-12-03 の試し）
MINUTES_TOKENS = 12_000
EFFORT = "medium"
DEFAULT_NIGHT_MODEL = "fable"    # 夜は定額の枠のこの型で先に頼む（s54。Claude Code の --model の名前）
NIGHT_MODELS = ("fable", "opus")
REDO_DAYS = 3
KEEP_DAYS = 60
CHECK_EVERY = 60
RETRY_AFTER = 15 * 60
RETRY_MAX = 3
TIMEOUT = 300.0
QUOTE_MIN = 4
# 頼み直しても同じ答えになる断り（月の上限・会社の会話を送らない設定・用途の止め・鍵が無い・断られた）
FINAL_STATUS = {402, 403, 409, 422, 503}

SYSTEM_RULES = """あなたは、ある人（以下「本人」）の 1 日の会話の文字起こしを読んで、本人のためのまとめと会議の議事録を作る係です。必ず日本語で、指定された JSON だけを返します。

入力の文の形
- 1 行が 1 つの発言で、「時刻 出どころ 話し手: 文」の形です。時刻は本人のいる所の時刻（24 時間）です。
- 出どころ A は本人のアプリの文です。本人の腕時計と iPhone のマイクで録り、いくつかの音声認識の多数決で書いています。話し手「自分」は本人です。
- 出どころ P は PLAUD という別の録音機の文字起こしです。本人のスマホの裏に貼ってあり、机の上に置くと会議の声をよく拾います。話し手の「話者N」は、その録音の中だけの番号です。
- どちらも音声認識なので、聞き違い・抜け・同じ発言の重なりがあります。A と P の両方がある時間は、2 つを突き合わせて、意味の通るほうを採ってください。
- 「--- 文なし ---」の行は、その間に文が無かった印です。

守ること
- 文に無いことは書かないでください。推し量ったことは、推し量りだと分かる書き方にしてください。
- 話し手の名前（人物N・話者N・音声から付いた名前）は当てになりません。発言を名前の付いた人に結び付けて書かないでください。本人の発言だけは「自分」と書いてかまいません。
- summary・decided・asked・points・topics・decisions・todos には、人の名前を書かないでください（文の中で呼ばれた名前も）。人を指すときは「相手」「職場の人」「先方」のように書き、名前のゆれは unclear にだけ書いてください。会社名・製品名は書いてかまいません。
- 文の中で呼ばれた人の名前・会社名・製品名は、聞き違いかもしれません。書き方がゆれているものは一つに決めつけず、unclear に挙げてください。
- テレビ・動画・配信・ゲームの音声は、本人や周りの人の発言として扱わないでください。
- 恋愛の独り言はまとめに入れないでください。「彼女」という言葉だけで本人の話と決めないでください。
- 「決定」と書くのは、提案や問いかけを、その場の人がはっきり受け入れた言葉が文にあるときだけです。返事が無いもの、問いかけで終わったもの、一人が意見を言っただけのものは「方向」か「意見」にしてください。
- quote には、根拠の発言の一部を、入力の文からそのまま写してください（6〜40 文字。書き直さないでください）。
- 頼まれごと（asked・todos）は控えめにしてください。相手か中身が特定できるものだけです。
- 会議の議事録では、始まる前と終わった後の雑談を外し、議題ごとにまとめてください。"""

OVERVIEW_SPEC = """次の JSON で返してください。無いものは空の配列にしてください。
{"summary": ["この範囲にあったことを、時刻の順に短い文で（3〜10 個）"],
 "decided": [{"text": "決まったこと", "level": "決定 か 方向", "quote": "根拠の発言の一部"}],
 "asked": [{"text": "本人が頼まれた・引き受けたこと", "due": "期限（文にあれば。無ければ空）", "quote": "根拠の発言の一部"}],
 "soon": [{"text": "3 日以内に期限が来るもの", "due": "期限"}],
 "meetings": [{"start": "HH:MM", "end": "HH:MM", "title": "会議の名前か主な議題（分からなければ空）", "points": ["大きな決定や論点（3 個まで）"]}],
 "unclear": ["聞き取りが崩れて中身が分からなかった所や、書き方がゆれた名前（時刻を添えて）"]}
meetings には、3 人以上が仕事の話を 15 分以上続けた場面だけを入れてください。start と end は、雑談を除いた本題の始まりと終わりの時刻です。
summary・decided・asked では、会議の細かい中身は書かずに、会議があったことと大きな決定だけにしてください（議事録は別に作ります）。"""

WORK_RULES = """仕事の結びつけ
- 下の「仕事の台帳」は、本人の仕事のやることの一覧で、W-番号が付いています。
- decided・asked・decisions・todos の各項目の ref には、同じ話の台帳の W-番号を 1 つだけ入れてください。台帳に無い新しい仕事の話なら「新」、仕事の話でなければ空にしてください。番号は一覧にあるものだけを使ってください。
- 「職場の AI のまとめ」は、本人の職場の AI が Teams などを読んで書いた答えです。会話の文ではありません。会話の文と同じ話をしていれば、つないで読んでください。
- 案件の手引きの言葉・体制・番号の決まりを使って、聞き違いを読み解いてください。ただし手引きに無いことを足さないでください。"""

OVERVIEW_WORK_SPEC = """仕事の前提を渡してあるので、次も足してください。
- decided と asked の各項目に "ref": "W-番号 か 新 か 空"
- "ledger": [{"ref": "W-番号", "move": "進んだ か 済んだらしい か 止まっている", "text": "今日あったこと（1 文）", "quote": "根拠の発言の一部"}]
  （今日の会話の文か職場の AI のまとめに出てきた台帳の項目だけ。15 個まで。quote は会話の文か、職場の AI のまとめからそのまま写してください）"""

MINUTES_WORK_SPEC = """仕事の前提を渡してあるので、decisions と todos の各項目に "ref": "W-番号 か 新 か 空" も足してください。"""

MINUTES_SPEC = """これは 1 つの会議の時間の文です。この会議の議事録を、次の JSON で返してください。無いものは空にしてください。
{"title": "議題をまとめた短い名前",
 "purpose": "会議の目的・主な議題（1〜2 文）",
 "topics": [{"title": "議題", "points": ["議論の要点"]}],
 "decisions": [{"text": "決まったこと・決まりかけたこと", "level": "決定 か 方向 か 意見", "quote": "根拠の発言の一部"}],
 "todos": [{"what": "やること", "who": "担当（文で分かるときだけ。本人なら「自分」。分からなければ空）", "due": "期限（分からなければ空）", "quote": "根拠の発言の一部"}],
 "unclear": ["聞き取りが崩れて中身が分からなかった所や、書き方がゆれた名前"]}"""


class State:
    home: Path | None = None
    store = None
    base: Callable[[], Path | None] | None = None
    log: Callable[[str], None] = staticmethod(lambda _text: None)
    thread: threading.Thread | None = None
    lock = threading.Lock()
    failures: dict = {}          # (day, slot) → (回数, 次に頼んでよい時刻)


# MARK: - 設定


def settings() -> dict:
    """claude-config.json の "deep_read"・"deep_read_usd"・"deep_read_times"・"deep_read_folder" """
    out = {"on": True, "usd": DEFAULT_USD, "times": dict(DEFAULT_TIMES), "folder": None, "work": True,
           "sub_over": DEFAULT_SUB_OVER, "night_model": DEFAULT_NIGHT_MODEL, "links": True,
           "links_max": s63pmcp_links.DAY_MAX_LINKS}
    try:
        data = json.loads(claude.config_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    if isinstance(data.get("deep_read"), bool):
        out["on"] = data["deep_read"]
    if isinstance(data.get("deep_read_work"), bool):
        out["work"] = data["deep_read_work"]
    if isinstance(data.get("deep_read_links"), bool):
        out["links"] = data["deep_read_links"]
    links_max = data.get("deep_read_links_max")
    if isinstance(links_max, int) and not isinstance(links_max, bool) and 0 <= links_max <= 30:
        out["links_max"] = links_max
    if "deep_read_sub_over" in data:
        over = data["deep_read_sub_over"]
        if over is None:
            out["sub_over"] = None
        elif isinstance(over, (int, float)) and not isinstance(over, bool) and 0 <= over <= 1000:
            out["sub_over"] = float(over)
    if "deep_read_night_model" in data:
        night = data["deep_read_night_model"]
        if night is None or night in NIGHT_MODELS:
            out["night_model"] = night
    usd =data.get("deep_read_usd")
    if isinstance(usd, (int, float)) and not isinstance(usd, bool) and 0 <= usd <= 20:
        out["usd"] = float(usd)
    times = data.get("deep_read_times")
    if isinstance(times, dict):
        merged = dict(DEFAULT_TIMES)
        for slot, value in times.items():
            if slot in merged and isinstance(value, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                merged[slot] = value
        if merged["noon"] < merged["four"] < merged["night"]:  # 順が崩れる組は使わない（枠の範囲が決まらない）
            out["times"] = merged
    folder = data.get("deep_read_folder")
    if isinstance(folder, str) and folder.strip():
        out["folder"] = folder.strip()
    return out


def out_folder(config: dict) -> Path | None:
    """読む人向けの .md を置くフォルダ（"deep_read_folder"。無ければドライブ文字を順に探して LifeLog の下）

    ⚠️ LOCALAPPDATA を一時フォルダに替えても、ここは本物の Drive を見つける。2026-12-02〜25 の 13 日分の 1 日のまとめが、
    確かめの作り物（770 バイト）で上書きされていた。だから run_slot は、頼む先を替えた試しのときはここを呼ばない。
    """
    if config.get("folder"):
        return Path(config["folder"])
    for letter in "GHIJKLMNOPQRSTUVWXYZDEF":
        base = Path(f"{letter}:\\") / DRIVE_LIFELOG
        try:
            if base.is_dir():
                return base / OUT_NAME
        except OSError:
            continue
    return None


# MARK: - 時刻


def _at(day: str, hhmm: str = "00:00", add_days: int = 0) -> float:
    """その日の hh:mm（この PC の時刻）の 1970 年からの秒"""
    hour, minute = (int(x) for x in hhmm.split(":"))
    base = datetime.datetime.strptime(day, "%Y-%m-%d") + datetime.timedelta(days=add_days, hours=hour, minutes=minute)
    return base.timestamp()


def _clock(epoch: float, seconds: bool = True) -> str:
    return time.strftime("%H:%M:%S" if seconds else "%H:%M", time.localtime(epoch))


def window(day: str, slot: str, times: dict) -> tuple[float, float]:
    """その枠で読む範囲（始まり, 終わり）"""
    if slot == "noon":
        return _at(day), _at(day, times["noon"])
    if slot == "four":
        return _at(day, times["noon"]), _at(day, times["four"])
    return _at(day), _at(day, add_days=1)


# MARK: - 材料


def app_rows(parsed: dict | None, off: dict | None = None) -> list[dict]:
    """アプリの記録の文（テレビなどの声は外す）。{"t"（秒）, "src": "A", "who", "text"}
    off（notme.off_times）にある行は、声が本人と違うので「自分」と書かない（2026-12-25。宿題が別の人の分になっていた）"""
    out = []
    for conversation in (parsed or {}).get("conversations") or []:
        if not isinstance(conversation, dict) or conversation.get("media"):
            continue
        for line in conversation.get("lines") or []:
            if not isinstance(line, dict) or line.get("media") is not None:
                continue
            text = " ".join(str(line.get("text") or "").split())
            try:
                epoch = int(line["time"]) / 1000.0
            except (KeyError, TypeError, ValueError):
                continue
            if text:
                wrong = bool(off) and line.get("speakerID") == "me" and line["time"] in off
                out.append({"t": epoch, "src": "A", "who": "" if wrong else str(line.get("speaker") or ""), "text": text})
    return out


def plaud_rows(home: Path, base: Path | None, day: str) -> tuple[list[dict], int, int]:
    """PLAUD の公式の文字起こしの文。(文, 録音の数, 時刻を決められた録音の数)"""
    if base is None:
        return [], 0, 0
    recs = judgecheck.load_officials(base, day)
    if not recs:
        return [], 0, 0
    lines = judgecheck.record_lines(home, day)
    out, placed = [], 0
    for rec in recs:
        t0 = judgecheck.estimate_t0(rec["blocks"], lines, rec["hint"]) if lines else None
        if t0 is None:
            t0 = rec["hint"]
        if t0 is None:
            continue
        placed += 1
        for block in rec["blocks"]:
            text = " ".join(str(block.get("text") or "").split())
            if text:
                out.append({"t": t0 + block["t"], "src": "P", "who": str(block.get("spk") or ""), "text": text})
    return out, len(recs), placed


def plaud_signature(base: Path | None, day: str) -> str:
    """その日の PLAUD のファイルの印（名前・大きさ・時刻）。無ければ空"""
    if base is None:
        return ""
    folder = Path(base) / "archive" / "plaud" / day[:4] / day[5:7]
    parts = []
    try:
        files = sorted(folder.glob(f"{day[8:10]}*.md"))
    except OSError:
        return ""
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        parts.append(f"{path.name}|{stat.st_size}|{int(stat.st_mtime)}")
    return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()[:12] if parts else ""


def _line(row: dict) -> str:
    return f"{_clock(row['t'])} {row['src']} {row['who'] or '?'}: {row['text']}"


def material(rows: list[dict], start: float, end: float, budget: int = MAX_CHARS) -> tuple[str, dict]:
    """範囲の文を時刻の順に並べた文と、数 {"lines", "app", "plaud", "chars", "dropped"}"""
    picked = sorted((r for r in rows if start <= r["t"] < end), key=lambda r: (r["t"], r["src"]))
    dropped = 0
    if sum(len(_line(r)) + 1 for r in picked) > budget:
        # 長すぎるときは、PLAUD のある分（同じ分の中）のアプリの文から落とす
        covered = {int(r["t"] // 60) for r in picked if r["src"] == "P"}
        kept = [r for r in picked if not (r["src"] == "A" and int(r["t"] // 60) in covered)]
        dropped += len(picked) - len(kept)
        picked = kept
    while picked and sum(len(_line(r)) + 1 for r in picked) > budget:
        # それでも長ければ、古いほうから落とす（後ろのほうが新しい話）
        cut = max(1, len(picked) // 20)
        picked = picked[cut:]
        dropped += cut
    out, last = [], None
    for row in picked:
        if last is not None and row["t"] - last >= GAP_MARK:
            out.append(f"--- 文なし（{_clock(last, False)}〜{_clock(row['t'], False)}）---")
        out.append(_line(row))
        last = row["t"]
    text = "\n".join(out)
    return text, {"lines": len(picked), "app": sum(1 for r in picked if r["src"] == "A"),
                  "plaud": sum(1 for r in picked if r["src"] == "P"), "chars": len(text), "dropped": dropped}


def system_text(base: Path | None) -> str:
    """毎回まったく同じになる前置き（claude.call が覚えておいてもらう）。母艦の取扱説明書があれば足す"""
    text = SYSTEM_RULES
    if base is not None:
        try:
            manual = (Path(base) / MANUAL).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            manual = ""
        if manual:
            text += "\n\n以下は、本人が AI に向けて書いた取扱説明書です。まとめの書き方の参考にしてください。\n\n" + manual[:20_000]
    return text


def _read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def work_context(base: Path | None, day: str) -> dict | None:
    """母艦の仕事の前提 {"guide", "ledger": [{"ref","day","text","project"}], "digest"}。どれも無ければ None"""
    if base is None:
        return None
    base = Path(base)
    try:
        guide = (base / WORK_GUIDE).read_text(encoding="utf-8").strip()[:GUIDE_CHARS]
    except (OSError, UnicodeDecodeError):
        guide = ""
    refs = (_read_json(base / WORK_REFS) or {})
    refs = refs.get("ids") if isinstance(refs, dict) else None
    board = _read_json(base / WORK_LEDGER)
    ledger = []
    for project in (board.get("projects") or []) if isinstance(board, dict) and isinstance(refs, dict) else []:
        if not isinstance(project, dict):
            continue
        for item in project.get("items") or []:
            if not isinstance(item, dict) or item.get("state") != "open" or item.get("auto") == "done" \
                    or item.get("merged_into"):
                continue
            ref, text = refs.get(str(item.get("id"))), _s(item.get("text"), LEDGER_TEXT)
            if isinstance(ref, str) and re.fullmatch(r"W-\d+", ref) and text:
                ledger.append({"ref": ref, "day": _s(item.get("day"), 10), "text": text,
                               "project": _s(project.get("name"), 30)})
    ledger.sort(key=lambda x: x["day"], reverse=True)
    try:
        digest = (base / WORK_DIGEST / day[:4] / day[5:7] / f"{day[8:10]}.md").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        digest = ""
    if not (guide or ledger or digest):
        return None
    return {"guide": guide, "ledger": ledger[:LEDGER_MAX], "digest": digest[:DIGEST_CHARS]}


def work_system(context: dict) -> str:
    """前置きに足す仕事の前提（同じ夜の 2 回目からは覚えておいた分として安く読める）"""
    text = "\n\n" + WORK_RULES
    if context.get("guide"):
        text += "\n\n以下は、本人の仕事の案件の手引きです（AI 向けに作られたもの）。\n\n" + context["guide"]
    if context.get("ledger"):
        text += "\n\n仕事の台帳の開いている項目（W-番号 出た日 中身（案件））:\n" + "\n".join(
            f"{x['ref']} {x['day'][5:]} {x['text']}（{x['project']}）" for x in context["ledger"])
    return text


def _ref(value, refs: set | None) -> str:
    ref = _s(value, 12)
    return ref if refs is not None and (ref in refs or ref == "新") else ""


# MARK: - 答えを確かめる


def _s(value, limit: int = 200) -> str:
    return " ".join(str(value or "").split())[:limit] if isinstance(value, (str, int, float)) else ""


def _texts(value, count: int = 12, limit: int = 200) -> list[str]:
    if not isinstance(value, list):
        return []
    return [t for t in (_s(v, limit) for v in value) if t][:count]


def grounded(quote: str, haystack: str) -> bool:
    """quote が材料の文にそのまま（記号と空白を除いて）あるか"""
    q = judgecheck.norm(quote)
    return len(q) >= QUOTE_MIN and q in haystack


def _items(value, keys: tuple[str, ...], haystack: str, count: int = 12, levels: tuple[str, ...] = (),
           refs: set | None = None) -> list[dict]:
    """{"text"/"what", ..., "quote"} の並びを確かめる。quote が材料に無ければ "sure": False"""
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        row = {key: _s(item.get(key)) for key in keys}
        if not row[keys[0]]:
            continue
        quote = _s(item.get("quote"), 60)
        row["quote"] = quote
        row["sure"] = grounded(quote, haystack)
        if levels:
            level = _s(item.get("level"), 10)
            row["level"] = level if level in levels else levels[-1]
        if refs is not None:
            row["ref"] = _ref(item.get("ref"), refs)
        out.append(row)
        if len(out) >= count:
            break
    return out


def clean_overview(data, haystack: str, day: str, start: float, end: float, refs: set | None = None) -> dict:
    data = data if isinstance(data, dict) else {}
    meetings = []
    for item in data.get("meetings") if isinstance(data.get("meetings"), list) else []:
        if not isinstance(item, dict):
            continue
        a, b = _s(item.get("start"), 5), _s(item.get("end"), 5)
        if not (re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", a) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", b)):
            continue
        s, e = max(start, _at(day, a)), min(end, _at(day, b))
        if e - s < MEETING_MIN or any(not (e <= m["s"] or s >= m["e"]) for m in meetings):
            continue
        meetings.append({"s": s, "e": e, "start": _clock(s, False), "end": _clock(e, False),
                         "title": _s(item.get("title"), 60), "points": _texts(item.get("points"), 3, 200)})
        if len(meetings) >= MEETING_MAX:
            break
    return {"summary": _texts(data.get("summary"), 12),
            "decided": _items(data.get("decided"), ("text",), haystack, levels=("決定", "方向"), refs=refs),
            "asked": _items(data.get("asked"), ("text", "due"), haystack, refs=refs),
            "ledger": clean_ledger(data.get("ledger"), haystack, refs),
            "soon": [r for r in ({"text": _s(i.get("text")), "due": _s(i.get("due"), 40)}
                                 for i in (data.get("soon") if isinstance(data.get("soon"), list) else [])
                                 if isinstance(i, dict)) if r["text"]][:8],
            "meetings": sorted(meetings, key=lambda m: m["s"]),
            "unclear": _texts(data.get("unclear"), 12)}


def clean_ledger(value, haystack: str, refs: set | None) -> list[dict]:
    """台帳の項目の動きの候補。一覧に無い番号は捨てる"""
    if refs is None:
        return []
    out, seen = [], set()
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        ref, text = _s(item.get("ref"), 12), _s(item.get("text"))
        if ref not in refs or ref in seen or not text:
            continue
        seen.add(ref)
        move = _s(item.get("move"), 10)
        quote = _s(item.get("quote"), 60)
        out.append({"ref": ref, "move": move if move in LEDGER_MOVES else LEDGER_MOVES[0], "text": text,
                    "quote": quote, "sure": grounded(quote, haystack)})
        if len(out) >= 15:
            break
    return out


def clean_minutes(data, haystack: str, refs: set | None = None) -> dict:
    data = data if isinstance(data, dict) else {}
    topics = []
    for item in data.get("topics") if isinstance(data.get("topics"), list) else []:
        if isinstance(item, dict) and _s(item.get("title")):
            topics.append({"title": _s(item.get("title"), 80), "points": _texts(item.get("points"), 15, 300)})
    return {"title": _s(data.get("title"), 80), "purpose": _s(data.get("purpose"), 300), "topics": topics[:15],
            "decisions": _items(data.get("decisions"), ("text",), haystack, 15, levels=("決定", "方向", "意見"), refs=refs),
            "todos": _items(data.get("todos"), ("what", "who", "due"), haystack, 15, refs=refs),
            "unclear": _texts(data.get("unclear"), 12)}


# MARK: - 1 回分


def estimate_usd(system: str, prompt: str, tokens: int) -> float:
    """頼む前の見積り（日本語は 1 文字 1 トークンほどとみなす。多めに見る）"""
    price_in, price_out = claude.PRICES[claude.TIERS[TIER]]
    return (len(system) + len(prompt)) * price_in / 1_000_000 + tokens * price_out / 1_000_000


class Stop(Exception):
    """この枠をここで止める（final は、頼み直しても同じ答えになる断り）"""

    def __init__(self, reason: str, final: bool) -> None:
        super().__init__(reason)
        self.reason, self.final = reason, final


def use_subscription(config: dict) -> bool:
    """今月の API の合計が決めた額以上か（それなら定額の枠で頼む）"""
    over = config.get("sub_over")
    return over is not None and claude.month_usd() >= over


def subscription_ask(system: str, prompt: str, model: str | None = None) -> tuple[str, str, float]:
    """定額の枠で 1 回頼む（答えの文, モデル, API ならの目安）。model は Claude Code の --model（無ければ設定の deep）。だめなら例外"""
    import subscription

    route = subscription.config()
    if model:
        route["models"] = {**(route.get("models") or {}), TIER: model}
    if not os.path.exists(str(route.get("exe") or "")):
        raise subscription.CliFailed("Claude Code が見つかりません")
    rest = subscription.status().get("rest_until")
    if rest and rest > datetime.datetime.now(subscription.JST).isoformat(timespec="seconds"):
        raise subscription.CliFailed("定額の枠は休み中です")
    route["timeout"] = max(float(route.get("timeout") or 0), SUB_TIMEOUT)
    return subscription.ask(system, prompt, TIER, None, route, PURPOSE, effort=EFFORT)


def _ask_sub(sub, system: str, prompt: str, log) -> tuple[dict, float, str]:
    try:
        text, model, equiv = sub(system, prompt)
        data = claude.parse_json_text(text)
    except Exception as error:  # noqa: BLE001 — ログイン切れ・枠切れ・読めない答え。API には戻さない
        raise Stop(f"定額の枠で頼めませんでした（{type(error).__name__}）", False) from None
    try:
        claude.append_ledger({"who": "pc", "purpose": PURPOSE, "model": model, "in": 0, "out": 0, "cache_read": 0,
                              "cache_write": 0, "batch": False, "searches": 0, "usd": 0.0, "via": "subscription",
                              "usd_equiv": round(float(equiv or 0.0), 6)})
    except OSError as error:
        log(f"Claude の帳簿に書けませんでした: {type(error).__name__}")
    log(f"Claude（{PURPOSE}・定額の枠・{model}）: {len(prompt)} 文字 → {len(text)} 文字、API なら ${float(equiv or 0):.4f}")
    return data, 0.0, "subscription"


def _ask(call, system: str, prompt: str, tokens: int, config: dict, today: str, log,
         sub=None, night_model: str | None = None) -> tuple[dict, float, str]:
    if night_model:
        # 夜は定額の枠の Fable（など）を先に。だめならこの回だけ今までの道へ（s54）
        ask = (lambda s, p: sub(s, p, model=night_model)) if sub is not None else \
            (lambda s, p: subscription_ask(s, p, model=night_model))
        try:
            data, usd, _via = _ask_sub(ask, system, prompt, log)
            return data, usd, f"subscription:{night_model}"
        except Stop as stop:
            log(f"Opus のまとめ: 定額の枠の {night_model} で頼めなかったので、今までの道で作ります（{stop.reason}）")
    if use_subscription(config):
        return _ask_sub(sub or subscription_ask, system, prompt, log)
    spent = claude.LEDGER.day_usd(today, PURPOSE)
    if spent + estimate_usd(system, prompt, tokens) > config["usd"]:
        raise Stop("1 日の上限", True)
    try:
        got = call(system, prompt, json=True, max_tokens=tokens, tier=TIER, purpose=PURPOSE, work=True,
                   timeout=TIMEOUT, log=log, effort=EFFORT)
    except claude.ClaudeError as error:
        status = getattr(error, "status", None)
        raise Stop(f"Claude が断りました（{status}）", status in FINAL_STATUS) from None
    return got.get("data"), float(got.get("usd") or 0.0), got.get("via") or "api"   # 2026-12-18: claude.call が定額の枠を先に試す


def run_slot(home: Path, store, base: Path | None, day: str, slot: str, log: Callable[[str], None],
             call: Callable[..., dict] | None = None, config: dict | None = None,
             out_dir: Path | None = None, sub=None) -> dict:
    """1 つの枠を作って置く。sub は定額の枠で頼む道（試すときに替える）。置いた結果（"stopped" があれば途中で止めた）を返す。Stop は頼み直せる止まり方のときだけ投げる"""
    trial = call is not None or sub is not None      # 頼む先が替えてある＝試しか確かめ
    call = call or claude.call
    config = config or settings()
    if out_dir is None and not (trial and not config.get("folder")):
        out_dir = out_folder(config)                 # 試しでは、ドライブを探してまで置かない（2026-12-26。上の out_folder の注）
    start, end = window(day, slot, config["times"])
    parsed = store.day(day) if store is not None else None
    rows = app_rows(parsed, notme.off_times(home, day))
    prows, recordings, placed = plaud_rows(home, base, day)
    rows += prows
    text, counts = material(rows, start, end)
    result = {"version": 1, "day": day, "slot": slot, "label": LABELS[slot],
              "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "range": [_clock(start, False), "24:00" if slot == "night" else _clock(end, False)],
              "counts": counts, "plaud_recordings": recordings, "plaud_placed": placed,
              "plaud": plaud_signature(base, day), "calls": 0, "usd": 0.0, "stopped": None,
              "overview": None, "minutes": [], "via": []}
    if counts["lines"] < MIN_LINES:
        result["stopped"] = "文が少ない"
        return result
    today = claude.today()
    system = system_text(base)
    context = work_context(base, day) if slot == "night" and config.get("work", True) else None
    if context is not None and datetime.date.fromisoformat(day).weekday() >= 5 and not context["digest"]:
        context = None  # 土日は、その日の仕事のまとめがあるときだけ
    refs = {x["ref"] for x in context["ledger"]} if context is not None else None
    digest_block = ""
    if context is not None:
        system += work_system(context)
        if context["digest"]:
            digest_block = "\n--- 職場の AI のまとめ（その日の Teams などから。会話の文ではありません）---\n" + context["digest"] + "\n"
        result["work"] = {"guide": bool(context["guide"]), "ledger": len(context["ledger"]),
                          "digest_chars": len(context["digest"])}
    head = f"日付: {day}（{'月火水木金土日'[datetime.date.fromisoformat(day).weekday()]}）\n" \
           f"範囲: {result['range'][0]}〜{result['range'][1]}（{LABELS[slot]}）\n" \
           f"文: アプリ {counts['app']} 行・PLAUD {counts['plaud']} 行\n"
    if slot == "four":
        before = read_result(home, day, "noon")
        lines = ((before or {}).get("overview") or {}).get("summary") or []
        if lines:
            head += "同じ日の午前のまとめ（参考。この範囲の文ではありません）:\n" + "\n".join("・" + x for x in lines) + "\n"
    if slot == "night" and config.get("links", True):   # 追記 34-22: その日の確かな繋がり（参考。根拠の文の照合には入れない）
        sure = s63pmcp_links.day_sure_lines(base, day, int(config.get("links_max", s63pmcp_links.DAY_MAX_LINKS)))
        if sure:
            head += ("母艦が結んだ、確かな繋がり（その日の記録どうしの結び。参考。この範囲の文ではありません）:\n"
                     + "\n".join("・" + x for x in sure) + "\n")
            result["links"] = len(sure)
    haystack = judgecheck.norm(text + digest_block)
    night = config.get("night_model") if slot == "night" else None
    spec = OVERVIEW_SPEC + ("\n" + OVERVIEW_WORK_SPEC if context is not None else "")
    try:
        data, usd, via = _ask(call, system, head + "\n" + spec + "\n" + digest_block + "\n--- 文 ---\n" + text,
                              OVERVIEW_TOKENS, config, today, log, sub, night)
        result["via"].append(via)
        result["calls"] += 1
        result["usd"] += usd
        result["overview"] = clean_overview(data, haystack, day, start, end, refs)
        for meeting in result["overview"]["meetings"] if slot == "night" else []:
            mtext, mcounts = material(rows, meeting["s"] - MEETING_PAD, meeting["e"] + MEETING_PAD, MEETING_CHARS)
            if mcounts["lines"] < MIN_LINES:
                continue
            mhead = f"日付: {day}\n会議の時間: {meeting['start']}〜{meeting['end']}（前後 2 分も入れてあります）\n" \
                    f"文: アプリ {mcounts['app']} 行・PLAUD {mcounts['plaud']} 行\n"
            mspec = MINUTES_SPEC + ("\n" + MINUTES_WORK_SPEC if context is not None else "")
            data, usd, via = _ask(call, system, mhead + "\n" + mspec + "\n\n--- 文 ---\n" + mtext, MINUTES_TOKENS,
                                  config, today, log, sub, night)
            result["via"].append(via)
            result["calls"] += 1
            result["usd"] += usd
            minutes = clean_minutes(data, judgecheck.norm(mtext), refs)
            minutes.update({"start": meeting["start"], "end": meeting["end"], "counts": mcounts})
            result["minutes"].append(minutes)
    except Stop as stop:
        if result["overview"] is None and not stop.final:
            raise
        result["stopped"] = stop.reason
    for meeting in (result["overview"] or {}).get("meetings") or []:
        meeting.pop("s", None)
        meeting.pop("e", None)
    result["usd"] = round(result["usd"], 6)
    if result["overview"] is not None:
        save(home, result, out_dir, log)
    return result


# MARK: - 置く


def _folder(home: Path) -> Path:
    return Path(home) / FOLDER


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_result(home: Path, day: str, slot: str) -> dict | None:
    try:
        data = json.loads((_folder(home) / f"{day}-{slot}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _mark(item: dict) -> str:
    ref = item.get("ref")
    return (f"（{ref}）" if ref else "") + ("" if item.get("sure") else "（要確認：根拠の文が見つからない）")


def to_markdown(result: dict) -> str:
    day = result["day"]
    weekday = "月火水木金土日"[datetime.date.fromisoformat(day).weekday()]
    counts = result["counts"]
    first = (result.get("via") or [""])[0]
    maker = first.split(":", 1)[1].capitalize() if first.startswith("subscription:") else "Opus"
    out = [f"# {int(day[5:7])}/{int(day[8:10])}({weekday}) {result['label']}（{maker}）", "",
           f"読んだ範囲: {result['range'][0]}〜{result['range'][1]}・アプリ {counts['app']} 行・PLAUD {counts['plaud']} 行"
           f"・作った時刻 {result['generated_at'][11:16]}・${result['usd']:.2f}"]
    vias = result.get("via") or []
    if any(v.startswith("subscription:") for v in vias):
        names = sorted({v.split(":", 1)[1] for v in vias if v.startswith("subscription:")})
        out.append(f"定額の枠（Claude Code）の {'・'.join(n.capitalize() for n in names)} で作りました（夜は定額の枠で先に頼む設定）。"
                   + ("一部は定額の枠がだめで、今までの道で作りました。" if any(not v.startswith("subscription:") for v in vias) else ""))
    elif "subscription" in vias:
        out.append("定額の枠（Claude Code）で作りました（今月の API が決めた額を越えたため）。")
    if result.get("work"):
        work = result["work"]
        out.append(f"仕事の前提: 手引き {'あり' if work['guide'] else 'なし'}・台帳 {work['ledger']} 項目"
                   f"・仕事のまとめ {work['digest_chars']} 字")
    if counts.get("dropped"):
        out.append(f"長すぎたので {counts['dropped']} 行を読まずにおきました（PLAUD と重なるアプリの文から）。")
    if result.get("stopped"):
        out.append(f"途中で止めました: {result['stopped']}")
    out.append("自動で作ったまとめです。聞き違いや抜けがあります。人の名前は当てにしないでください。")
    view = result.get("overview") or {}

    def section(title: str, rows: list[str]) -> None:
        if rows:
            out.extend(["", f"## {title}", *rows])

    section("あったこと", [f"- {x}" for x in view.get("summary") or []])
    section("決まったこと", [f"- {'' if d.get('level') == '決定' else '【' + d.get('level', '') + '】'}{d['text']}{_mark(d)}"
                         for d in view.get("decided") or []])
    section("頼まれたこと・引き受けたこと", [f"- {a['text']}" + (f"（期限: {a['due']}）" if a.get("due") else "") + _mark(a)
                                   for a in view.get("asked") or []])
    section("台帳とのつながり（候補。台帳は書き換えていません）",
            [f"- {x['ref']}【{x['move']}】{x['text']}" + ("" if x.get("sure") else "（要確認：根拠の文が見つからない）")
             for x in view.get("ledger") or []])
    section("3 日以内の期限", [f"- {s['text']}" + (f"（{s['due']}）" if s.get("due") else "") for s in view.get("soon") or []])
    if not result.get("minutes") and view.get("meetings"):
        out.extend(["", "## 会議（議事録は 1 日のまとめで作ります）"])
        for m in view["meetings"]:
            out.extend(["", f"### {m['start']}〜{m['end']} {m.get('title') or '会議'}", *[f"- {p}" for p in m.get("points") or []]])
    if result.get("minutes"):
        out.extend(["", "## 会議"])
        for m in result["minutes"]:
            out.extend(["", f"### {m['start']}〜{m['end']} {m.get('title') or '会議'}"])
            if m.get("purpose"):
                out.append(f"目的: {m['purpose']}")
            for topic in m.get("topics") or []:
                out.extend(["", f"**{topic['title']}**", *[f"- {p}" for p in topic.get("points") or []]])
            if m.get("decisions"):
                out.extend(["", "**決まったこと**", *[
                    f"- {'' if d.get('level') == '決定' else '【' + d.get('level', '') + '】'}{d['text']}{_mark(d)}"
                    for d in m["decisions"]]])
            if m.get("todos"):
                out.extend(["", "**宿題**", *[
                    f"- {t['what']}" + (f"（{t['who']}）" if t.get("who") else "") + (f"（期限: {t['due']}）" if t.get("due") else "")
                    + _mark(t) for t in m["todos"]]])
            if m.get("unclear"):
                out.extend(["", "**聞き取れなかった所**", *[f"- {u}" for u in m["unclear"]]])
    section("聞き取れなかった所", [f"- {u}" for u in view.get("unclear") or []])
    return "\n".join(out) + "\n"


def file_name(result: dict, times: dict) -> str:
    return f"{result['day']} {times[result['slot']].replace(':', '')} {result['label']}.md"


def save(home: Path, result: dict, out_dir: Path | None, log: Callable[[str], None]) -> None:
    folder = _folder(home)
    _write(folder / f"{result['day']}-{result['slot']}.json", json.dumps(result, ensure_ascii=False, indent=1))
    markdown = to_markdown(result)
    _write(folder / f"{result['day']}-{result['slot']}.md", markdown)
    if out_dir is not None:
        try:
            _write(Path(out_dir) / file_name(result, settings()["times"]), markdown)
        except OSError as error:
            log(f"Opus のまとめをドライブに置けませんでした: {type(error).__name__}")
    prune(home)


def prune(home: Path, keep: int = KEEP_DAYS) -> None:
    limit = (datetime.date.today() - datetime.timedelta(days=keep)).isoformat()
    try:
        for path in _folder(home).glob("20*-*"):
            if path.name[:10] < limit:
                path.unlink(missing_ok=True)
    except OSError:
        pass


# MARK: - 済んだ枠


def read_state(home: Path) -> dict:
    try:
        data = json.loads((_folder(home) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def mark_done(home: Path, day: str, slot: str, result: dict) -> None:
    state = read_state(home)
    state.setdefault(day, {})[slot] = {"at": result.get("generated_at"), "plaud": result.get("plaud") or "",
                                       "usd": result.get("usd", 0.0), "stopped": result.get("stopped")}
    limit = (datetime.date.today() - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    state = {d: v for d, v in state.items() if d >= limit}
    _write(_folder(home) / STATE_FILE, json.dumps(state, ensure_ascii=False, indent=1))


def due(now: datetime.datetime, done: dict, times: dict) -> list[tuple[str, str]]:
    """今やる枠 [(日, 枠)]。前の日の night（次の日の 12:00 まで）→ 今日の枠の順"""
    out = []
    today = now.date()
    clock = now.strftime("%H:%M")
    if now.hour < NIGHT_CATCHUP_HOUR:
        yesterday = (today - datetime.timedelta(days=1)).isoformat()
        if "night" not in (done.get(yesterday) or {}):
            out.append((yesterday, "night"))
    day = today.isoformat()
    deadlines = {"noon": times["four"], "four": times["night"], "night": "24:00"}
    for slot in SLOTS:
        if WEEKDAYS_ONLY[slot] and today.weekday() >= 5:
            continue
        if not (times[slot] <= clock < deadlines[slot]) or slot in (done.get(day) or {}):
            continue
        out.append((day, slot))
    return out


def redo_due(base: Path | None, done: dict, today: datetime.date) -> list[str]:
    """PLAUD が night のあとに届いた（印が変わった）日。今日から 3 日前まで"""
    out = []
    for back in range(REDO_DAYS + 1):
        day = (today - datetime.timedelta(days=back)).isoformat()
        night = (done.get(day) or {}).get("night")
        if not night:
            continue
        sign = plaud_signature(base, day)
        if sign and sign != night.get("plaud"):
            out.append(day)
    return out


# MARK: - 見回り


def tick(now: datetime.datetime | None = None, call=None) -> int:
    """やる枠があれば作る。作った数を返す"""
    if State.home is None or State.store is None:
        return 0
    config = settings()
    if not config["on"] or (call is None and claude.load_key() is None):
        return 0
    now = now or datetime.datetime.now()
    base = State.base() if State.base else None
    done = read_state(State.home)
    todo = due(now, done, config["times"]) + [(d, "night") for d in redo_due(base, done, now.date())]
    made = 0
    for day, slot in todo:
        tries, after = State.failures.get((day, slot), (0, 0.0))
        if time.time() < after:
            continue
        try:
            result = run_slot(State.home, State.store, base, day, slot, State.log, call=call, config=config)
        except Stop as stop:
            tries += 1
            State.log(f"Opus のまとめ（{day} {LABELS[slot]}）: {stop.reason}。{tries} 回目" +
                      ("。やめます" if tries >= RETRY_MAX else "。あとで頼み直します"))
            if tries < RETRY_MAX:
                State.failures[(day, slot)] = (tries, time.time() + RETRY_AFTER)
                continue
            result = {"generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "plaud": plaud_signature(base, day), "usd": 0.0, "stopped": stop.reason}
        State.failures.pop((day, slot), None)
        mark_done(State.home, day, slot, result)
        made += 1
        counts = result.get("counts") or {}
        State.log(f"Opus のまとめ（{day} {LABELS[slot]}）: 文 {counts.get('lines', 0)} 行（PLAUD {counts.get('plaud', 0)} 行）・"
                  f"会議 {len(result.get('minutes') or [])}・{result.get('calls', 0)} 回・${result.get('usd', 0.0):.3f}"
                  + ("（定額の枠）" if any(str(v).startswith("subscription") for v in (result.get("via") or [])) else "")
                  + (f"。止めた理由: {result['stopped']}" if result.get("stopped") else ""))
    return made


def _loop() -> None:
    while True:
        try:
            with State.lock:
                tick()
        except Exception as error:  # noqa: BLE001 — まとめが止まっても、受け付けは続ける
            State.log(f"Opus のまとめ: {type(error).__name__}")
        time.sleep(CHECK_EVERY)


def start(home: Path, store, base: Callable[[], Path | None] | None, log: Callable[[str], None]) -> None:
    """見回りを始める（lifelog_pc.py の start_v6 から）。記録が無ければ始めない"""
    State.home, State.store, State.base, State.log = Path(home), store, base, log
    if store is None or State.thread is not None:
        return
    State.thread = threading.Thread(target=_loop, name="deep-read", daemon=True)
    State.thread.start()
