"""2026-11-28（s37。担当 v）: 家の PC の s37 精2 の分を確かめる。

    python pc/v37checks_s37v.py          （v36checks_s36p.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）

- 精2: 自分の声の見本を、母艦の「PLAUD の音で本人と確かめた区間だけ」の見本（state/s37v_self_center.json）に切り替える。
  use が true・同じ型・同じ次元・30 日以内（仮）のときだけ。だめなら前の見本（center.json）のまま。
  config.json の "self_lines": {"clean_center": false} で止められる。前の見本は今まで通り作って残す。

本物の HOME・母艦は使わない（一時フォルダに作りもの）。
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import selflines  # noqa: E402
import voices  # noqa: E402
from v6checks import say  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="v37s-"))
TODAY = datetime.date(2026, 11, 29)


def _mother(data: dict | None) -> Path:
    m = Path(tempfile.mkdtemp(prefix="mother-", dir=TMP))
    if data is not None:
        (m / "state").mkdir(parents=True, exist_ok=True)
        (m / selflines.CLEAN_FILE).write_text(json.dumps(data), encoding="utf-8")
    return m


def check_clean_center() -> int:
    failed = 0
    cfg = selflines.settings({})
    dim = 8
    vec = list(np.linspace(0.1, 0.8, dim))
    good = {"use": True, "model": voices.MODEL, "made_at": "2026-11-28T12:00:00+09:00", "vec": vec, "lines": 120,
            "sha": "abc", "auc_now": 0.48, "auc_new": 0.68}
    got, why = selflines.clean_center(_mother(good), cfg, TODAY, dim)
    failed += say(got is not None and abs(float(np.linalg.norm(got)) - 1) < 1e-6 and why["source"] == "clean",
                  "精2: 母艦の確かめた見本（use true・同じ型・同じ次元・新しい）を使う")
    cases = [({**good, "use": False}, "not used", "母艦の見張りが use を false に戻したら使わない（前の見本へ）"),
             ({**good, "model": "another.onnx"}, "other model", "型が違えば使わない"),
             ({**good, "vec": vec[:4]}, "bad vector", "次元が違えば使わない"),
             ({**good, "made_at": "2026-10-01T00:00:00+09:00"}, "old", "30 日（仮）より古ければ使わない"),
             (None, "none", "母艦に見本が無ければ前の見本のまま")]
    for data, reason, text in cases:
        got, why = selflines.clean_center(_mother(data), cfg, TODAY, dim)
        failed += say(got is None and why.get("clean") == reason, f"精2: {text}")
    got, why = selflines.clean_center(_mother(good), selflines.settings({"self_lines": {"clean_center": False}}), TODAY, dim)
    failed += say(got is None and why.get("clean") == "stopped", "精2: config の clean_center false で止めて前の見本に戻せる")
    got, why = selflines.clean_center(None, cfg, TODAY, dim)
    failed += say(got is None, "精2: 母艦が無ければ前の見本のまま")
    return failed


def check_run_switch() -> int:
    """run() が確かめた見本で測り、前の見本（center_of の作るもの）は残すか"""
    failed = 0
    dim = 8
    own = voices._unit(np.ones(dim))
    clean = voices._unit(np.arange(1, dim + 1, dtype=np.float64))
    seen = []
    keep_center_of, keep_build = selflines.center_of, selflines.build_day
    try:
        selflines.center_of = lambda home, store, cfg, today, heavy: (own, {"lines": 50, "made_on": today.isoformat(), "cached": True})

        def fake_build(home, store, day, center, meta, cfg):
            seen.append((center.copy(), dict(meta)))
            return {"day": day, "summary": {"self_lines": 3, "far": 1}}
        selflines.build_day = fake_build
        home = TMP / "home"
        m = _mother({"use": True, "model": voices.MODEL, "made_at": "2026-11-28T12:00:00+09:00", "vec": list(clean), "sha": "x1"})
        out = selflines.run(home, None, m, {}, lambda s: None, [TODAY.isoformat()], heavy=False, mother_copy=False, today=TODAY)
        c, meta = seen[-1]
        failed += say(out.get("source") == "clean" and np.allclose(c, clean) and meta.get("own_lines") == 50 and meta.get("clean_sha") == "x1",
                      "精2: run は確かめた見本で測り、各日の center に source clean と前の見本の行数を書く")
        out = selflines.run(home, None, m, {"self_lines": {"clean_center": False}}, lambda s: None, [TODAY.isoformat()], heavy=False,
                            mother_copy=False, today=TODAY)
        c, meta = seen[-1]
        failed += say(out.get("source") == "own" and np.allclose(c, own) and meta.get("clean") == "stopped",
                      "精2: スイッチを切ると前の見本で測る（source own）")
        (m / selflines.CLEAN_FILE).write_text(json.dumps({"use": False, "model": voices.MODEL, "made_at": "2026-11-28", "vec": list(clean)}),
                                             encoding="utf-8")
        out = selflines.run(home, None, m, {}, lambda s: None, [TODAY.isoformat()], heavy=False, mother_copy=False, today=TODAY)
        failed += say(out.get("source") == "own" and np.allclose(seen[-1][0], own), "精2: 母艦が戻したら（use false）次の回から前の見本")
    finally:
        selflines.center_of, selflines.build_day = keep_center_of, keep_build
    return failed


CHECKS = [check_clean_center, check_run_switch]


def run_all() -> int:
    failed = 0
    for check in CHECKS:
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001 — 1 つが落ちても、ほかは確かめる
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が途中で落ちました: {error!r}")
    # s39（2026-11-29。2 台の記録のつなぎ合わせ）の確かめも続けて（CI の手順を増やさないため）
    import v39checks_s39two

    failed += v39checks_s39two.run_all()
    # s39（2026-11-29。声の特徴の割り方の直し）の確かめも続けて
    import v39checks_voicefix

    failed += v39checks_voicefix.run_all()
    # s41（2026-11-29。時計の抜けの原因の記録）の確かめも続けて
    import v41checks_gaptrail

    failed += v41checks_gaptrail.run_all()
    # s51（2026-12-03。Opus のまとめ読み）の確かめも続けて
    import v51checks_deepread

    failed += v51checks_deepread.run_all()
    # s52（2026-12-04。PLAUD の分け方で話し手を付け直す案を数える）の確かめも続けて
    import v52checks_speakers

    failed += v52checks_speakers.run_all()
    # s52（2026-12-04。休みの日の「その日の同行者？」）の確かめも続けて
    import v52checks_companion

    failed += v52checks_companion.run_all()
    # s53（2026-12-04。夜の Opus のテレビの印と約束の絞り込み）の確かめも続けて
    import v53checks_opus

    failed += v53checks_opus.run_all()
    # s55（2026-12-05。人物ノートを正本に一本化・アプリから足すメモ）の確かめも続けて
    import v55checks_personmemo

    failed += v55checks_personmemo.run_all()
    # s57（2026-12-05。場所のノート・案件のノートも正本に一本化）の確かめも続けて
    import v57checks_placenote

    failed += v57checks_placenote.run_all()
    # s59（2026-12-05。自分で入れ替えるのは夜の窓だけ・答えなければ前の版に戻す）の確かめも続けて
    import v59checks_updater

    failed += v59checks_updater.run_all()
    # s57（2026-12-05。B7 PLAUD で人物N をそろえる・B8 会話の相手の候補）の確かめも続けて
    import v57checks_speakers

    failed += v57checks_speakers.run_all()
    # s58（2026-12-05。名前のヒント・音の印・約束の多数決）の確かめも続けて
    import v58checks_text

    failed += v58checks_text.run_all()
    failed += __import__("v58checks_voices").run_all()  # s58（2026-12-05。人ごとの声の見本・たぶん・日をまたぐしきい）
    failed += __import__("v59checks_worknames").run_all()  # s59（2026-12-05。職場の名前の候補を相手の候補の出どころに）
    failed += __import__("v60checks_summaries").run_all()  # s60（2026-12-05。月・年のまとめと会った記録を GET /summaries で）
    failed += __import__("v61checks_ipadaway").run_all()  # s61（2026-12-05。外出中に家の iPad が拾った行に夜に印）
    failed += __import__("v63checks_mcplinks").run_all()  # s63（2026-12-06。get_conversation に母艦が結んだ相手を添える）
    failed += __import__("v65checks_voice").run_all()  # s65（2026-12-07。声 → 人の新しい決め方・影）
    failed += __import__("v66checks_voiceends").run_all()  # s66（2026-12-08。終わりの無い行の終わりを補って声を測る）
    failed += __import__("v68checks_voicecands").run_all()  # s68（2026-12-08。GET /voice-cands。夜の声の影の候補をアプリへ）
    failed += __import__("v79checks_s79p").run_all()  # s79（2026-12-13。追記 33 の PC の分。docs/s79-pc.md）
    failed += __import__("v80checks_s80q").run_all()  # s80（2026-12-14。遅れている昼の順。docs/s80-queue-order.md）
    failed += __import__("v81checks_askfound").run_all()  # 2026-12-14 外部レビュー: 母艦への質問の found と根拠
    failed += __import__("v81checks_r1214b").run_all()  # 2026-12-14 レビュー 2 回目（20 分待った仕事を先に回す・待ちだけ消す）
    failed += __import__("v81checks_r1215voice").run_all()  # 2026-12-15 2 人が混ざった声を声の高さで分ける（voicesplit.py）
    failed += __import__("v81checks_r1215short").run_all()  # 2026-12-15 レビューの後半（行になっていない短い返事を夜に聞き直す）
    failed += __import__("v81checks_r1216gain").run_all()  # 2026-12-16 小さい声の持ち上げのオン・オフと正解集の比べ
    failed += __import__("v82checks_r1216rub").run_all()  # 2026-12-16 時計の袖のこすれ（こすれた行の確からしさを下げる）
    failed += __import__("v83checks_haas15").run_all()  # 2026-12-23 Haas-ja v1.5 を多数決の 1 票に足す（haas15.py）
    failed += __import__("v84checks_whole").run_all()  # 2026-12-23 声の判定で落とさない（v1.5 に区切りをまるごと読ませる）
    failed += __import__("v85checks_conv").run_all()  # 2026-12-25 会話ごとの見出しと要点でも意味で探す（convindex.py）
    failed += __import__("v86checks_askwide").run_all()  # 2026-12-25 PLAUD の行・呼び名・かなの違いでも探す（askwide.py）
    failed += __import__("v87checks_notme").run_all()  # 2026-12-25 声が本人と違う行の「自分」を外して読む（notme.py）
    failed += __import__("v88checks_opentext").run_all()  # 2026-12-25 会話を開いたとき PLAUD の文で見せる（askwide.py）
    failed += __import__("v89checks_onewindow").run_all()  # 2026-12-26 Whisper に捨てるための窓を読ませない
    failed += __import__("v90checks_voicename").run_all()  # 2026-12-26 名前の無い声に、声の近さで「たぶん〇〇」を添える（voicename.py）
    failed += __import__("v91checks_kari").run_all()       # 2026-12-26 会話の「いつ」を日にする関数と門（kari.py）
    failed += __import__("v92checks_plaudmeaning").run_all()  # 2026-12-26 PLAUD の録音も意味で探す・録れていない時間の一言
    failed += __import__("v93checks_linecontext").run_all()  # 2026-12-28 LINE の前後の行・2 行目からの文・呼び名
    failed += __import__("v94checks_daypage").run_all()  # 2026-12-31 1 日のページ（s87）
    return failed


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(main())
