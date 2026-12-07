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
    failed += say("s65voice" not in src, "サーバは s65voice を import しない（影のまま）")
    return failed


if __name__ == "__main__":
    n = run_all()
    print("ぜんぶ OK" if not n else f"NG の数: {n}", flush=True)
    sys.exit(1 if n else 0)
