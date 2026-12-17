"""定額の枠（pc/subscription.py・2026-11-26／claude.call が先に試す・2026-12-18）の確かめ。
claude -p は呼ばない（偽物の exe と偽物の出力・偽物の subscription.ask で見る）。帳簿は書かない。"""
from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude  # noqa: E402
import subscription  # noqa: E402


def say(ok: bool, text: str) -> int:
    print(("OK  " if ok else "NG  ") + text, flush=True)
    return 0 if ok else 1


def check_parse() -> int:
    f = 0
    ok = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "答え", "total_cost_usd": 0.02})
    f += say(subscription.parse_output(ok)[:3] == ("答え", 0.02, False), "ふつうの答えを読める")
    so = json.dumps({"subtype": "success", "is_error": False, "result": "", "structured_output": {"a": 1}})
    f += say(json.loads(subscription.parse_output(so)[0]) == {"a": 1}, "決まった形の答え（structured_output）を読める")
    bad = json.dumps({"subtype": "success", "is_error": True, "result": "Failed to authenticate: OAuth session expired"})
    t, _, failed, why = subscription.parse_output(bad)
    f += say(failed and "authenticate" in why, "ログイン切れを失敗として読む")
    f += say(subscription.parse_output("こわれた")[2], "壊れた出力は失敗")
    return f


def check_route() -> int:
    f = 0
    saved = os.environ.get("LIFELOG_SUBSCRIPTION")
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp) / "state"
        state.mkdir()
        exe = Path(tmp) / "claude.exe"
        exe.write_text("x")
        orig = subscription._files
        subscription._files = lambda: (state / "claude_route.json", state / "claude_route_status.json")
        try:
            os.environ.pop("LIFELOG_SUBSCRIPTION", None)
            (state / "claude_route.json").write_text(json.dumps({"exe": str(exe), "daily_calls": 2}), encoding="utf-8")
            now = datetime.datetime(2026, 11, 26, 10, 0, tzinfo=subscription.JST)
            f += say(subscription.route_for("night-review", "standard", now) is not None, "Sonnet の頼みは定額の枠へ")
            f += say(subscription.route_for("correct", "light", now) is None, "Haiku の頼みは API のまま")
            (state / "claude_route_status.json").write_text(json.dumps({"rest_until": "2026-11-26T10:30:00+09:00"}), encoding="utf-8")
            f += say(subscription.route_for("night-review", "standard", now) is None, "休みのあいだは API に戻る")
            (state / "claude_route_status.json").write_text(json.dumps({"calls": {"2026-11-26": 2}}), encoding="utf-8")
            f += say(subscription.route_for("night-review", "standard", now) is None, "1 日の回数を越えたら API に戻る")
            (state / "claude_route_status.json").write_text("{}", encoding="utf-8")
            (state / "claude_route.json").write_text(json.dumps({"exe": str(exe), "purposes_api": ["night"]}), encoding="utf-8")
            f += say(subscription.route_for("night-review", "standard", now) is None, "purposes_api で API に決め打ちできる")
            (state / "claude_route.json").write_text(json.dumps({"exe": str(exe), "on": False}), encoding="utf-8")
            f += say(subscription.route_for("night-review", "standard", now) is None, "on false なら使わない")
            os.environ["LIFELOG_SUBSCRIPTION"] = "0"
            (state / "claude_route.json").write_text(json.dumps({"exe": str(exe)}), encoding="utf-8")
            f += say(subscription.route_for("night-review", "standard", now) is None, "確かめのときは呼ばない")
        finally:
            subscription._files = orig
            if saved is None:
                os.environ.pop("LIFELOG_SUBSCRIPTION", None)
            else:
                os.environ["LIFELOG_SUBSCRIPTION"] = saved
    return f


def check_call_routes() -> int:
    """claude.call: 夜の読み直し・Opus のまとめは定額の枠を先に。だめなら API。iPhone の頼みは API のまま"""
    f = 0
    asked: list = []
    rows: list = []
    plan = {"on": True, "timeout": 300, "fallback_api": True}
    orig = (subscription.route_for, subscription.ask, claude.append_ledger, claude.load_key, claude.load_config)

    def fake_ask(system, prompt, tier, schema, r, purpose, effort=None):
        asked.append({"purpose": purpose, "tier": tier, "timeout": r.get("timeout"), "effort": effort, "schema": schema})
        return '{"a": 1}', "claude-sonnet", 0.05

    def api_blocked(*_a, **_k):
        return None   # 鍵が無い＝API へ行けば 503 で分かる

    cfg = dict(claude.DEFAULTS)
    cfg["stopped"] = []
    try:
        subscription.route_for = lambda purpose, tier, now=None: dict(plan)
        subscription.ask = fake_ask
        claude.append_ledger = lambda entry: rows.append(entry)
        claude.load_key = api_blocked
        claude.load_config = lambda: dict(cfg)
        got = claude.call("頭", "本文", json=True, tier="standard", purpose="night-review", timeout=180.0,
                          schema={"type": "object"})
        f += say(got.get("via") == "subscription" and got.get("data") == {"a": 1} and got.get("usd") == 0.0,
                 "夜の読み直しは定額の枠で頼み、答えの形も読む")
        f += say(bool(asked) and asked[-1]["timeout"] == 540.0 and asked[-1]["schema"] == {"type": "object"},
                 "定額の枠は API の 3 倍まで待ち、決まった形も渡す")
        f += say(bool(rows) and rows[-1].get("via") == "subscription" and rows[-1].get("usd") == 0.0
                 and rows[-1].get("usd_equiv") == 0.05, "帳簿には usd 0・via subscription・API ならの目安")
        claude.call("頭", "本文", json=True, tier="deep", purpose="deep-read", timeout=300.0, effort="medium")
        f += say(asked[-1]["purpose"] == "deep-read" and asked[-1]["effort"] == "medium" and asked[-1]["timeout"] == 900.0,
                 "Opus のまとめも定額の枠で（考える深さを渡す・900 秒まで待つ）")
        n = len(asked)
        for purpose, route in (("day", None), ("night-review", False)):
            try:
                claude.call("頭", "本文", tier="standard", purpose=purpose, route=route)
                went_api = False
            except claude.ClaudeError as error:
                went_api = error.status == 503
            f += say(went_api and len(asked) == n,
                     f"{purpose}（route={route}）は定額の枠を使わず API へ（iPhone の頼み・POST /claude）")
        cfg["stopped"] = ["night-review"]
        try:
            claude.call("頭", "本文", tier="standard", purpose="night-review")
            went = "subscription"
        except claude.ClaudeError as error:
            went = str(error.status)
        f += say(len(asked) == n and went != "subscription", "止めた用途は定額の枠でも頼まない")
        cfg["stopped"] = []

        def fail_ask(*_a, **_k):
            raise subscription.CliFailed("usage limit")

        subscription.ask = fail_ask
        try:
            claude.call("頭", "本文", tier="standard", purpose="night-review")
            went_api = False
        except claude.ClaudeError as error:
            went_api = error.status == 503
        f += say(went_api, "定額の枠で頼めなければ API に戻る")
        plan["fallback_api"] = False
        try:
            claude.call("頭", "本文", tier="standard", purpose="night-review")
            msg = ""
        except claude.ClaudeError as error:
            msg = str(error.body.get("error", ""))
        f += say("定額の枠" in msg, "fallback_api false なら API に戻らない")
        subscription.route_for = lambda purpose, tier, now=None: None
        subscription.ask = fake_ask
        n = len(asked)
        try:
            claude.call("頭", "本文", tier="standard", purpose="night-review")
        except claude.ClaudeError:
            pass
        f += say(len(asked) == n, "route の on が false（route_for が None）なら今までどおり API")
    finally:
        (subscription.route_for, subscription.ask, claude.append_ledger, claude.load_key, claude.load_config) = orig
    return f


CHECKS = [check_parse, check_route, check_call_routes]


def run_all() -> int:
    failed = 0
    for check in CHECKS:
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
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
