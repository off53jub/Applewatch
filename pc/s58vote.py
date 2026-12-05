"""LifeLog PC: s58（2026-12-05）約束の拾い出しを 3 回中 2 回の多数決に（強化案 8）。

なぜ
----
言語モデルの 1 回の答えはぶれる。母艦の scripts/votelib.py（s56 B9）で、同じ材料を 3 回たずねて 2 回以上そろった
ものだけ残すと、1 回きりの思い違いが消えた（だれと会ったかの判断で、そろったのは 9 割ほど）。
家の PC は母艦のコードを動くときに読み込まない（読み込めない時がある）ので、考え方と決まりをここに写した
（norm・grams・similar・cluster・vote・settled・ask_until は votelib と同じ決まり。違うのは match を渡せることだけ）。

約束（promises.py）での使い方
- 1 回目は今までどおり（用途 "promises"・1 日の回数 DAILY_CALLS も今までどおり）。
- 1 回目に（接地を通った）項目があるときだけ、最大 2 回たずね直す（用途 VOTE_PURPOSE）。2 回以上に出た項目だけ残す。
  「同じ」= 行の番号の差が 1 以内で、quote か what が近い（votelib の similar の文の既定）。
  1 回目と 2 回目が全部そろったら 3 回目は頼まない。2 回目・3 回目が失敗したら、そこまでの回で決める（足りなければ 1 回目のまま）。
- 予算: たずね直す前に 1 度だけ確かめる。止めてある・Claude が使えない・今日のたずね直しが VOTE_DAILY_CALLS 回に届いた・
  今日の上限（claude-config.json の daily_caps。用途の名前の前方一致なので "promises" の上限が効く）の残りが
  1 回目の額 × 2 回 × 1.2 に足りない、のどれかなら、たずね直さず 1 回目の答えのまま（前のやり方）。
  たずね直しは別の用途の名前で台帳に付くので、1 回目（"promises"）の 1 日の上限は食わない
  （claude.purpose_gate は、上限は前方一致・使った額は用途の名前そのもので数える）。
- 止めるのは config.json の "s58_promise_vote": false（書かなければオン）。
- 記録（log.txt）には数だけ（約束の中身は書かない）。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable, Iterable

SWITCH = "s58_promise_vote"
VOTE_PURPOSE = "promises-vote"
N, K = 3, 2
VOTE_DAILY_CALLS = 40        # 1 日のたずね直しの回数の上限（仮）
MARGIN = 1.2

JACCARD = 0.3
OVERLAP = 0.5
MIN_GRAMS = 3
MAYBE = "（たぶん）"


def on(config: dict | None) -> bool:
    return (config or {}).get(SWITCH) is not False


# MARK: - votelib と同じ決まり


def norm(text: Any) -> str:
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    s = s.replace(unicodedata.normalize("NFKC", MAYBE), "").replace(MAYBE, "")
    s = re.sub(r"\[\[([^\]|]*)(?:\|[^\]]*)?\]\]", r"\1", s)
    return re.sub(r"[\s\W_]+", "", s)


def grams(text: Any, n: int = 2) -> set[str]:
    s = norm(text)
    if len(s) < n:
        return {s} if s else set()
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def similar(a: Any, b: Any, jac: float = JACCARD, ovl: float = OVERLAP, min_grams: int = MIN_GRAMS) -> bool:
    ga, gb = grams(a), grams(b)
    if not ga or not gb:
        return False
    inter = len(ga & gb)
    if inter / len(ga | gb) >= jac:
        return True
    return min(len(ga), len(gb)) >= min_grams and inter / min(len(ga), len(gb)) >= ovl


def same(a: Any, b: Any, key: Callable | None = None, text: Callable | None = None,
         match: Callable | None = None, **kw) -> bool:
    if match is not None:
        return bool(match(a, b))
    if key is not None and key(a) != key(b):
        return False
    if text is not None:
        return similar(text(a), text(b), **kw)
    return key is not None


def cluster(runs: Iterable[Iterable[Any]], key: Callable | None = None, text: Callable | None = None,
            match: Callable | None = None, **kw) -> list[dict]:
    """全部の回の項目を「同じもの」の塊に分ける。[{"item": 最初に出た形, "items", "runs": {回の番号}, "count"}]"""
    if key is None and text is None and match is None:
        raise ValueError("key・text・match のどれかが要る")
    out: list[dict] = []
    for i, run in enumerate(runs):
        for it in run or []:
            hit = next((c for c in out if any(same(it, m, key, text, match, **kw) for m in c["items"])), None)
            if hit is None:
                out.append({"item": it, "items": [it], "runs": {i}})
            else:
                hit["items"].append(it)
                hit["runs"].add(i)
    for c in out:
        c["count"] = len(c["runs"])
    return out


def vote(runs: list[list[Any]], k: int = K, key: Callable | None = None, text: Callable | None = None,
         match: Callable | None = None, **kw) -> tuple[list[Any], list[dict]]:
    """k 回以上の回に出た塊だけ残す（1 回目に出た形で返す）"""
    cl = cluster(runs, key, text, match, **kw)
    return [c["item"] for c in cl if c["count"] >= k], cl


def settled(cl: list[dict], k: int, left: int) -> bool:
    """残り left 回で結果が動かないか"""
    return left < k and all(c["count"] >= k or c["count"] + left < k for c in cl)


def ask_until(ask_one: Callable[[], list[Any]], n: int = N, k: int = K, key: Callable | None = None,
              text: Callable | None = None, match: Callable | None = None, valid: Callable[[Any], bool] | None = None,
              lazy: bool = True, more_ok: Callable[[int, list], bool] | None = None, **kw) -> dict:
    """ask_one() を最大 n 回呼んで k 回以上そろったものを返す（votelib.ask_until と同じ）。
    {"items", "mode": "vote"|"single"|"empty", "runs", "dropped", "agree", "why"}"""
    def keep(items):
        return [it for it in (items or []) if valid is None or valid(it)]
    runs = [keep(ask_one())]
    if lazy and not runs[0]:
        return {"items": [], "mode": "empty", "runs": 1, "dropped": 0, "agree": 1.0, "why": "1 回目に何も無い"}
    why = ""
    while len(runs) < n:
        cl = cluster(runs, key, text, match, **kw)
        if len(runs) >= k and settled(cl, k, n - len(runs)):
            why = "結果が動かないので打ち切り"
            break
        if len(runs) == 1 and more_ok is not None and not more_ok(n - 1, runs):
            why = "予算・上限が足りないので聞き直さない"
            break
        try:
            runs.append(keep(ask_one()))
        except Exception as e:  # noqa: BLE001
            why = f"{len(runs) + 1} 回目が失敗（{type(e).__name__}）"
            break
    if len(runs) < k:
        return {"items": runs[0], "mode": "single", "runs": len(runs), "dropped": 0, "agree": 1.0, "why": why or "回数が足りない"}
    kept, cl = vote(runs, k, key, text, match, **kw)
    return {"items": kept, "mode": "vote", "runs": len(runs), "dropped": len(cl) - len(kept),
            "agree": sum(c["count"] == len(runs) for c in cl) / len(cl) if cl else 1.0, "why": why}


# MARK: - 約束


def promise_same(a: dict, b: dict) -> bool:
    """同じ約束か: 行の番号の差が 1 以内で、quote か what が近い"""
    try:
        if abs(int(a.get("line")) - int(b.get("line"))) > 1:
            return False
    except (TypeError, ValueError):
        return False
    return similar(a.get("quote"), b.get("quote")) or similar(a.get("what"), b.get("what"))


def budget_ok(first_usd: float, config: dict | None, claude_module=None, day: str | None = None) -> Callable[[int, list], bool]:
    """あと calls 回たずね直してよいか（読めないときは頼まない＝前のやり方）"""
    def ok(calls: int, _runs: list) -> bool:
        try:
            if not on(config):
                return False
            c = claude_module
            if c is None:
                import claude as c  # noqa: PLC0415
            if not c.available() or c.purpose_gate(VOTE_PURPOSE) is not None:
                return False
            today = day or c.today()
            if c.LEDGER.day_calls(today, VOTE_PURPOSE) + calls > VOTE_DAILY_CALLS:
                return False
            cap = c.today_cap(VOTE_PURPOSE, day=today)
            if cap is None:
                return True
            need = max(0.0, float(first_usd or 0.0)) * max(1, int(calls)) * MARGIN
            return cap - c.LEDGER.day_usd(today, VOTE_PURPOSE) >= need
        except Exception:  # noqa: BLE001
            return False
    return ok


def settle(first: list[dict], again: Callable[[], list[dict]], first_usd: float, config: dict | None,
           claude_module=None) -> tuple[list[dict], dict]:
    """1 回目の答え（接地を通った項目）を、たずね直しの多数決で絞る。(残す項目, 数だけの記録)。
    止めてある・1 回目が空・予算が無いときは 1 回目のまま"""
    if not first or not on(config):
        return list(first or []), {"mode": "off" if first else "empty", "runs": 1, "dropped": 0}
    answers = [list(first)]

    def ask_one() -> list[dict]:
        if answers:
            return answers.pop()
        return again()

    got = ask_until(ask_one, N, K, match=promise_same, more_ok=budget_ok(first_usd, config, claude_module))
    return list(got["items"]), {k: got[k] for k in ("mode", "runs", "dropped")}
