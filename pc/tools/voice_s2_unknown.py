"""s65 第 2 段（2026-12-08）の測り。試験セットの派生物 derived/convs.json・conv_now.json は voice_s2_convs.py で作る。
A2: 「分からない」を減らす。(1) 日の中で決めない固まりどうしを結ぶ (2) 3 秒未満の行を、1 位と 2 位の差が大きいときだけ決める。
単位は A1 で選んだもの（間 5 分以内・同じ機械・同じ場所でつなぐ）。調整用は 1 日抜き、試験用は調整用で登録"""
from pathlib import Path
import statistics, sys
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import s65voice  # noqa
import voice_shadow as VS  # noqa
import voice_s2_join as A1  # noqa


def run_day(lines, book, day_th, **kw):
    groups = defaultdict(list)
    for r in lines:
        groups[r["unit"]].append(r)
    out = []
    by_day = defaultdict(dict)
    for key, ls in groups.items():
        ls = sorted(ls, key=lambda r: r["T"])
        t0 = ls[0]["T"]
        items = [{"line_id": r["line_id"], "t": r["T"] - t0, "dur": r["dur"], "dev": r["dev"], "v": r["v"]} for r in ls]
        cents = {}
        out.extend(s65voice.label_conversation(items, book, tag=key, cents_out=cents, **kw))
        by_day[ls[0]["day"]].update(cents)
    if day_th is not None:
        m = {}
        for d, cents in by_day.items():
            m.update(s65voice.link_day(cents, day_th, prefix=d))
        for x in out:
            if x["cluster"] in m and not x["decided"]:
                x["unit_cluster"] = x["cluster"]
                x["cluster"] = m[x["cluster"]]
    return out


def extra(lines, labs):
    """割れ（正解の 1 人＝組あたりの札の種類）・札の種類の数・短い行で決めた行の外れ"""
    L = {x["line_id"]: x for x in labs}
    per = defaultdict(set)
    for r in lines:
        c = (L.get(r["line_id"]) or {}).get("cluster")
        if c:
            per[r["grp"]].add(c)
    cnt = Counter(r["grp"] for r in lines if (L.get(r["line_id"]) or {}).get("cluster"))
    split = statistics.mean(len(per[g]) for g in per if cnt[g] >= 5) if per else 0
    kinds = len({x["cluster"] for x in labs if x.get("cluster")})
    # 短い行: 同じ録音の長い行の多数の話者と同じか
    maj = defaultdict(Counter)
    for r in lines:
        x = L.get(r["line_id"]) or {}
        if x.get("cluster") and not x.get("short"):
            maj[(r["rec"], x["cluster"])][r["grp"]] += 1
    sh = [r for r in lines if (L.get(r["line_id"]) or {}).get("short")]
    ok = [r for r in sh if maj[(r["rec"], L[r["line_id"]]["cluster"])] and
          maj[(r["rec"], L[r["line_id"]]["cluster"])].most_common(1)[0][0] == r["grp"]]
    nshort = sum(1 for r in lines if r["dur"] < 3)
    return (f"割れ {split:.2f} 札の種類 {kinds} | 短い行 {nshort} のうち決めた {len(sh)}"
            + (f"・当たり {len(ok) / len(sh):.3f}" if sh else ""))


def evaluate(lines, names, day_th, **kw):
    tune = [r for r in lines if r["half"] == "tune"]
    test = [r for r in lines if r["half"] == "test"]
    labs = []
    for d in sorted({r["day"] for r in tune}):
        book = VS.book_from([r for r in tune if r["day"] != d], names)
        labs.extend(run_day([r for r in tune if r["day"] == d], book, day_th, **kw))
    t1 = A1.short(VS.measure(tune, labs, names)) + " | " + extra(tune, labs)
    book = VS.book_from(tune, names)
    labs2 = run_day(test, book, day_th, **kw)
    t2 = A1.short(VS.measure(test, labs2, names)) + " | " + extra(test, labs2)
    return t1, t2


DAY_THS = [float(x) for x in sys.argv[2:]] or [None, 0.2, 0.25, 0.3, 0.35, 0.4]


def main():
    info, names, lines = VS.load_all()
    A1.assign(lines, "join", 5, True, True)
    which = sys.argv[1] if len(sys.argv) > 1 else "day"
    if which == "day":
        for th in DAY_THS:
            a, b = evaluate(lines, names, th)
            print(f"day_th {th}\n  TUNE {a}\n  TEST {b}", flush=True)
    else:
        for acc, mg, mn in ((-1, 0, 0), (0.5, 0.1, 0), (0.5, 0.15, 0), (0.5, 0.2, 0), (0.6, 0.1, 0), (0.6, 0.15, 0),
                            (0.6, 0.2, 0), (0.7, 0.1, 0), (0.6, 0.15, 1.5), (0.5, 0.2, 1.5)):
            a, b = evaluate(lines, names, None, short_accept=acc, short_margin=mg, short_min=mn)
            print(f"short acc {acc} mg {mg} min {mn}\n  TUNE {a}\n  TEST {b}", flush=True)


if __name__ == "__main__":
    main()
