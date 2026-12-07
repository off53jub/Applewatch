"""s65 第 2 段（2026-12-08）の測り。試験セットの派生物 derived/convs.json・conv_now.json は voice_s2_convs.py で作る。
B の下ごしらえ: 本番と同じく「アプリの札」から登録を作るとき、芯（互いに近い部分）だけを使うと良くなるか。
調整用の 1 日抜き（登録はほかの調整用の日のアプリの札）。物差しは弱い正解と、本人は PLAUD の本人の名前"""
from pathlib import Path
import re, sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import s65voice  # noqa
import voice_shadow as VS  # noqa
import voice_s2_join as A1  # noqa
import voice_s2_plaudself as A3B  # noqa

GEN = re.compile(r"(話者|Speaker )\d+$")


def app_person(r):
    sid, nm = r["app"]["sid"], r["app"]["name"]
    if sid == "me":
        return "me"
    if sid and nm and not str(nm).startswith("人物"):
        return nm
    return None


def book_app(lines, keep, min_dur=3.0):
    sel = [r for r in lines if app_person(r) and r["dur"] >= min_dur]
    by = defaultdict(list)
    for r in sel:
        by[app_person(r)].append(r)
    vecs, persons, devs = [], [], []
    for p, rs in by.items():
        V = np.stack([r["v"] for r in rs])
        idx = s65voice.core_index(V, keep) if hasattr(s65voice, "core_index") else core_index(V, keep)
        for i in idx:
            vecs.append(V[i]); persons.append(p); devs.append(rs[i]["dev"])
    return s65voice.enroll(np.stack(vecs), persons, devs, 3, {"me": 2}) if vecs else {}


def core_index(V, keep):
    """平均に近い順に keep の割合だけ残す（2 回くり返す）"""
    idx = np.arange(len(V))
    if keep >= 1.0 or len(V) < 5:
        return idx
    for _ in range(2):
        c = V[idx].mean(0)
        c = c / max(np.linalg.norm(c), 1e-9)
        s = V @ c
        k = max(3, int(round(len(V) * keep)))
        idx = np.argsort(-s)[:k]
    return idx


KEEPS = [float(x) for x in sys.argv[1:]] or [1.0, 0.8, 0.6, 0.5, 0.4]


def main():
    info, names, lines = VS.load_all()
    A1.assign(lines, "join", 5, True, True)
    plaud_self = {r["rec"]: r["grp"] for r in info["lines"] if not GEN.match(r["spk"])}
    tune = [r for r in lines if r["half"] == "tune"]
    test = [r for r in lines if r["half"] == "test"]
    for keep in KEEPS:
        labs = []
        for d in sorted({r["day"] for r in tune}):
            book = book_app([r for r in tune if r["day"] != d], keep)
            labs.extend(A1.run_units([r for r in tune if r["day"] == d], book))
        L = {x["line_id"]: x for x in labs}
        print(f"keep {keep} TUNE {A1.short(VS.measure(tune, labs, names))} | PLAUD本人 {A3B.self_pr(tune, L, plaud_self)}", flush=True)
        book = book_app(tune, keep)
        labs2 = A1.run_units(test, book)
        L2 = {x["line_id"]: x for x in labs2}
        print(f"keep {keep} TEST {A1.short(VS.measure(test, labs2, names))} | PLAUD本人 {A3B.self_pr(test, L2, plaud_self)}", flush=True)
    # 比べ: 弱い正解（PLAUD の組）から作る今までの登録
    labs = []
    for d in sorted({r["day"] for r in tune}):
        book = VS.book_from([r for r in tune if r["day"] != d], names)
        labs.extend(A1.run_units([r for r in tune if r["day"] == d], book))
    print("names-book TUNE", A1.short(VS.measure(tune, labs, names)), "| PLAUD本人",
          A3B.self_pr(tune, {x['line_id']: x for x in labs}, plaud_self))


if __name__ == "__main__":
    main()
