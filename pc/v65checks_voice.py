"""2026-12-07（s65）: 声 → 人の新しい決め方（s65voice.py・影）の確かめ。作り物の声の特徴だけで動かす（本物の音声・記録は使わない）。

    python pc/v65checks_voice.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

- 平均つなぎが、離れた 3 人を 3 つに分け、しきい値を緩めると 1 つにまとめる
- 短い行（3 秒未満）は固まりを作らない・札を付けない（近い固まりは near に入るだけ）
- 登録の声と十分近く・2 位と差があるときだけ人を決める。似た 2 人のあいだの声は「分からない」のまま、候補を上位 3 人まで
- 1 つの会話で 1 人は 1 つの固まりまで
- 本人の登録は小分け（2 つ）にできる。機械別の登録が無ければ全体の登録を使う
- サーバ（lifelog_pc.py）は s65voice を import しない（今回はつながない）
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import s65voice as S  # noqa: E402
from v6checks import say  # noqa: E402

DIM = 32


def voice(rng, base, noise=0.25):
    v = base + noise * rng.normal(size=DIM)
    return v / np.linalg.norm(v)


def run_all() -> int:
    failed = 0
    rng = np.random.default_rng(7)
    a, b, c = (rng.normal(size=DIM) for _ in range(3))
    X = np.stack([voice(rng, a) for _ in range(6)] + [voice(rng, b) for _ in range(6)] + [voice(rng, c) for _ in range(6)])
    lab = S.cluster_vectors(X, "avg", 0.5)
    failed += say(len(set(lab)) == 3 and len(set(lab[:6])) == len(set(lab[6:12])) == len(set(lab[12:])) == 1,
                  "平均つなぎ: 離れた 3 人は 3 つに分かれる")
    failed += say(len(set(S.cluster_vectors(X, "avg", 1.9))) == 1, "平均つなぎ: しきい値を緩めると 1 つ")
    for m in ("seq", "two", "spec"):
        failed += say(len(S.cluster_vectors(X, m, 0.5)) == len(X), f"まとめ方 {m} も行の数だけ番号を返す")

    book = S.enroll(np.stack([voice(rng, a) for _ in range(5)] + [voice(rng, b) for _ in range(5)]
                             + [voice(rng, a + b) for _ in range(5)]),
                    ["me"] * 5 + ["B"] * 5 + ["AB"] * 5, ["watch"] * 15, protos={"me": 2})
    failed += say(set(book["any"]) == {"me", "B", "AB"} and "phone" not in book, "登録は人ごと・機械ごと")
    failed += say(S.score_people(voice(rng, a), book, "phone")[0][0] == "me", "機械の登録が無ければ全体の登録で比べる")

    items = []
    for i in range(4):
        items.append({"line_id": f"a{i}", "t": i * 10.0, "dur": 4.0, "dev": "watch", "v": voice(rng, a, 0.1)})
        items.append({"line_id": f"c{i}", "t": i * 10.0 + 5, "dur": 4.0, "dev": "watch", "v": voice(rng, c, 0.1)})
    items.append({"line_id": "short", "t": 41.0, "dur": 1.0, "dev": "watch", "v": voice(rng, a, 0.1)})
    items.append({"line_id": "novec", "t": 42.0, "dur": 5.0, "dev": "watch", "v": None})
    out = {r["line_id"]: r for r in S.label_conversation(items, book, tag="k")}
    failed += say(all(out[f"a{i}"]["person"] == "me" and out[f"a{i}"]["decided"] for i in range(4)), "登録に近い固まりは人を決める")
    failed += say(all(not out[f"c{i}"]["decided"] and out[f"c{i}"]["cluster"].startswith("k#") for i in range(4))
                  and len({out[f"c{i}"]["cluster"] for i in range(4)}) == 1,
                  "登録に無い声は「分からない（この会話の人）」の 1 つの札")
    failed += say(len(out["c0"]["cands"]) == 3 and all("score" in x for x in out["c0"]["cands"]), "分からない固まりにも候補を上位 3 人")
    failed += say(out["short"]["cluster"] is None and not out["short"]["decided"] and out["short"].get("near", {}).get("cluster") == "me",
                  "短い行は札を付けない・近い固まりは near に入るだけ")
    failed += say(out["novec"]["cluster"] is None and out["novec"]["cands"] == [], "特徴の無い行は何も付けない")

    # 似た 2 人のあいだ（差が小さい）→ 決めない
    mid = S._unit(book["any"]["me"].mean(0) + book["any"]["AB"][0])
    named = S.name_clusters({0: mid}, {0: "watch"}, book, accept=0.3, margin=0.2)
    failed += say(named[0]["person"] is None and len(named[0]["cands"]) == 3, "2 位との差が小さいときは決めない")
    # 1 つの会話で 1 人は 1 つの固まりまで
    named = S.name_clusters({0: voice(rng, b, 0.05), 1: voice(rng, b, 0.2)}, {0: "watch", 1: "watch"}, book, accept=0.3, margin=0.0)
    failed += say(sorted(str(x["person"]) for x in named.values()) == ["B", "None"], "同じ人は 1 つの会話で 1 つの固まりまで")
    # 前後が同じ固まりでも、既定（neighbor_gap=0）では短い行を入れない
    t = np.array([0.0, 4.2, 5.5]); dur = np.array([4.0, 1.0, 4.0]); lm = np.array([True, False, True])
    Xs = np.stack([voice(rng, a, 0.05) for _ in range(3)])
    full, _ = S.attach_short(t, dur, np.array([0, 0]), Xs, lm, 0.0)
    failed += say(full[1] == -1, "既定では短い行を前後の固まりに入れない")
    full, _ = S.attach_short(t, dur, np.array([0, 0]), Xs, lm, 1.0)
    failed += say(full[1] == 0, "neighbor_gap を開けると、間が短いときだけ入れる")

    src = (Path(__file__).resolve().parent / "lifelog_pc.py").read_text(encoding="utf-8")
    failed += say("s65voice" not in src and "s65night" not in src, "サーバ本体は s65voice・s65night を import しない（夜の流れの 1 段から）")
    failed += run_stage2(rng, a, b, c)
    return failed


def run_stage2(rng, a, b, c) -> int:
    """s65 第 2 段（2026-12-08）: 日の中で結ぶ・短い行の決まり・登録の芯・単位のまとめ方・夜の影"""
    import datetime
    import json
    import tempfile

    import quality
    import s65night
    import voices

    failed = 0
    # 日の中で結ぶ: 別の単位の似た 2 つは結ぶ・同じ単位の 2 つは結ばない・決めた固まりは結ばない
    cents = {"u0#A": {"v": voice(rng, c, 0.05), "unit": "u0", "person": None},
             "u1#A": {"v": voice(rng, c, 0.05), "unit": "u1", "person": None},
             "u1#B": {"v": voice(rng, c, 0.05), "unit": "u1", "person": None},
             "u2#A": {"v": voice(rng, b, 0.05), "unit": "u2", "person": None},
             "me": {"v": voice(rng, c, 0.05), "unit": "u3", "person": "me"}}
    m = S.link_day(cents, 0.4, prefix="12-06")
    failed += say("u0#A" in m and m["u0#A"] in (m.get("u1#A"), m.get("u1#B")) and not ("u1#A" in m and "u1#B" in m and m["u1#A"] == m["u1#B"])
                  and "u2#A" not in m and "me" not in m, "日の中で結ぶ: 別の単位の似た声だけ・同じ単位どうしと決めた固まりは結ばない")
    failed += say(S.link_day(cents, None) == {}, "DAY_LINK が None なら結ばない")
    # 短い行: 固まりが 2 つ以上で 1 位が近く 2 位と差があるときだけ入れる
    t = np.array([0.0, 5.0, 10.0, 15.0]); dur = np.array([4.0, 4.0, 2.0, 2.0]); lm = np.array([True, True, False, False])
    Xs = np.stack([voice(rng, a, 0.05), voice(rng, b, 0.05), voice(rng, a, 0.05), S._unit(voice(rng, a, 0.01) + voice(rng, b, 0.01))])
    full, near = S.attach_short(t, dur, np.array([0, 1]), Xs, lm, 0.0, None, 0.6, 0.15)
    failed += say(full[2] == 0 and near[2].get("short") and full[3] == -1, "短い行: 差が大きいときだけ固まりに入れ、あいだの声は入れない")
    full, _ = S.attach_short(t, dur, np.array([0, 1]), Xs, lm, 0.0, None, None)
    failed += say(full[2] == -1 and S.SHORT_ACCEPT is None, "既定（SHORT_ACCEPT=None）では短い行を入れない")
    # 芯: 平均から遠い混ざりを外す
    V = np.stack([voice(rng, a, 0.1) for _ in range(9)] + [voice(rng, b, 0.1)])
    failed += say(9 not in set(S.core_index(V, 0.8).tolist()) and len(S.core_index(V, 0.8)) == 8, "登録の芯: 混ざった 1 行を外す")
    big = np.stack([voice(rng, a, 0.3) for _ in range(S.PROTO_MAX + 50)])
    failed += say(S.prototypes(big, 2).shape[1] == DIM, "小分けは行が多くても間引いて作る")
    # 単位: 間 5 分以内・同じ機械・同じ場所だけまとめる
    convs = [{"conv": 0, "start": 0, "end": 100, "dev": "watch", "place": "自宅"},
             {"conv": 1, "start": 200, "end": 300, "dev": "watch", "place": "自宅"},
             {"conv": 2, "start": 400, "end": 500, "dev": "phone", "place": "自宅"},
             {"conv": 3, "start": 2000, "end": 2100, "dev": "phone", "place": "自宅"},
             {"conv": 4, "start": 2150, "end": 2200, "dev": "phone", "place": "駅"},
             {"conv": 5, "start": 2250, "end": 2300, "dev": "phone", "place": None}]
    u = s65night.join_units(convs, 5.0)
    failed += say(u[0] == u[1] and u[2] != u[1] and u[3] != u[2] and u[4] != u[3] and u[5] == u[4],
                  "単位: 間が短く機械と場所が同じ会話だけまとめる（場所が分からなければ機械と間だけ）")
    failed += say(s65night.place_key("たぶん自宅") == s65night.place_key("自宅"), "場所の「たぶん」は外して比べる")

    # 夜の影: 作り物の家で 2 日ぶん（前の日で登録・次の日を決める）
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        d0, d1 = "2026-12-05", "2026-12-06"
        base = datetime.datetime(2026, 12, 5, 10, 0, tzinfo=datetime.timezone.utc)

        def iso(sec: float, day: int) -> str:
            return (base + datetime.timedelta(days=day, seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        days: dict = {}
        for di, day in enumerate((d0, d1)):
            ds = voices.DayStore(home, day)
            lines = []
            for i in range(8):
                who, vec, sid, name = (("me", a, "me", "本人の名") if i % 2 == 0 else ("u", c, "7", "人物7")) if di == 1 \
                    else (("me", a, "me", "本人の名") if i % 2 == 0 else ("n", b, "41", "見本さん"))
                aud = f"{day.replace('-', '')}-1000{i:02d}-w.m4a"
                lines.append({"audio": aud, "offset": 1.0, "end": 5.0, "time": iso(i * 10, di), "speakerID": sid,
                              "speaker": name, "text": "秘密の文"})
                ds.vectors[voices.seg_key(aud, 1.0, 5.0)] = voice(rng, vec, 0.05)
            ds.save()
            days[day] = {"conversations": [{"start": iso(0, di), "end": iso(35, di), "place": "自宅", "lines": lines[:4]},
                                           {"start": iso(40, di), "end": iso(80, di), "place": "たぶん自宅", "lines": lines[4:]}]}
        before = json.dumps(days, ensure_ascii=False)
        store = type("Store", (), {"day": lambda self, d: days.get(d)})()
        logged: list[str] = []
        daily: dict = {}
        got = s65night.nightly(home, store, datetime.date(2026, 12, 7), logged.append, {},
                               update_day=lambda h, d, v: daily.setdefault(d, {}).update(v))
        out = json.loads((home / "s65voice" / f"{d1}.json").read_text(encoding="utf-8"))
        rows = out["lines"]
        failed += say(got is not None and got["units"] == 1 and got["convs"] == 2, "夜の影: 間の短い 2 つの会話を 1 つの単位にする")
        failed += say(all(r["person"] == "me" for r in rows if r["audio"][-8:-6] in ("00", "02", "04", "06"))
                      and all(not r["decided"] and r["cands"] for r in rows if r["audio"][-8:-6] in ("01", "03", "05", "07")),
                      "夜の影: 登録にある本人は決め、登録に無い声は分からない（候補つき）")
        failed += say(got["differ"] == 0 and got["decided"] == 4 and got["unknown"] == 4, f"夜の影の数（{got}）")
        failed += say((home / "s65voice" / "enroll.npz").exists() and set(s65night.load_enroll(home).get("any", {})) == {"me", "n:41"},
                      "登録は enroll.npz に置き、読み直せる（人の印は me・n:番号）")
        failed += say(json.dumps(days, ensure_ascii=False) == before, "記録は変えない")
        text = (home / "s65voice" / f"{d1}.json").read_text(encoding="utf-8") + "".join(logged)
        failed += say("秘密の文" not in text and "見本さん" not in text and "本人の名" not in text, "書き出しと log に文・名前を入れない")
        failed += say(len(logged) == 1 and "s65 声の影" in logged[0] and daily.get(d1, {}).get("s65voice", {}).get("decided") == 4,
                      "log は 1 行・quality-daily に数だけ")
        failed += say(s65night.nightly(home, store, datetime.date(2026, 12, 7), logged.append, {"voice_s65_shadow": False}) is None,
                      "\"voice_s65_shadow\": false で止まる")
    import inspect
    failed += say("s65voice" in inspect.signature(quality.run_night).parameters["steps"].default,
                  "夜の流れの段に s65voice がある（最後の段）")
    return failed


if __name__ == "__main__":
    n = run_all()
    print("ぜんぶ OK" if not n else f"NG の数: {n}", flush=True)
    sys.exit(1 if n else 0)
