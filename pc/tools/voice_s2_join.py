"""s65 第 2 段（2026-12-08）の測り。試験セットの派生物 derived/convs.json・conv_now.json は voice_s2_convs.py で作る。
A1: となり合うアプリの会話をつないで 1 つの単位にしてから固まりを作ると、どう動くか（調整用は 1 日抜き・試験用は run と同じ）"""
import datetime, json, os, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import s65voice  # noqa
import voice_shadow as VS  # noqa
import voice_eval  # noqa

TS = voice_eval.TS
convs = json.loads((TS / "derived" / "convs.json").read_text(encoding="utf-8"))
CONV_NOW = json.loads((TS / "derived" / "conv_now.json").read_text(encoding="utf-8"))


def ts(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def place_key(p):
    if not p:
        return None
    return p.replace("たぶん", "").strip()


def units_for_day(day, gap_min, need_dev=True, need_place=True):
    """会話の番号 → 単位の番号"""
    cs = [c for c in convs[day] if c["start"] and c["end"]]
    cs.sort(key=lambda c: ts(c["start"]))
    unit, cur, prev = {}, -1, None
    for c in cs:
        ok = False
        if prev is not None and gap_min is not None:
            gap = ts(c["start"]) - ts(prev["end"])
            ok = gap <= gap_min * 60
            if ok and need_dev and prev["dev"] and c["dev"] and prev["dev"] != c["dev"]:
                ok = False
            if ok and need_place:
                a, b = place_key(prev["place"]), place_key(c["place"])
                if a and b and a != b:
                    ok = False
        if not ok:
            cur += 1
        unit[c["conv"]] = cur
        # 単位の終わりは、いちばん遅い終わり
        if prev is None or not ok:
            prev = dict(c)
        else:
            if ts(c["end"]) > ts(prev["end"]):
                prev["end"] = c["end"]
            prev["dev"], prev["place"] = c["dev"] or prev["dev"], c["place"] or prev["place"]
    return unit


def assign(lines, mode, gap=None, need_dev=True, need_place=True):
    if mode == "conv":
        for r in lines:
            r["unit"] = f"{r['day']}|c{r['conv']}"
    elif mode == "convnow":
        for r in lines:
            r["unit"] = f"{r['day']}|c{CONV_NOW.get(r['line_id'], 'x' + str(r['conv']))}"
    elif mode == "day":
        for r in lines:
            r["unit"] = f"{r['day']}|d"
    elif mode == "daydev":
        for r in lines:
            r["unit"] = f"{r['day']}|{r['dev']}"
    elif mode == "rec":
        for r in lines:
            r["unit"] = r["rec"]
    else:
        maps = {d: units_for_day(d, gap, need_dev, need_place) for d in convs}
        for r in lines:
            c = CONV_NOW.get(r["line_id"])
            u = maps[r["day"]].get(c) if c is not None else None
            r["unit"] = f"{r['day']}|u{u}" if u is not None else f"{r['day']}|x{r['conv']}"


def run_units(lines, book, **kw):
    groups = defaultdict(list)
    for r in lines:
        groups[r["unit"]].append(r)
    out = []
    for key, ls in groups.items():
        ls = sorted(ls, key=lambda r: r["T"])
        t0 = ls[0]["T"]
        items = [{"line_id": r["line_id"], "t": r["T"] - t0, "dur": r["dur"], "dev": r["dev"], "v": r["v"]} for r in ls]
        out.extend(s65voice.label_conversation(items, book, tag=key, **kw))
    return out


def loo(lines, names, **kw):
    tune = [r for r in lines if r["half"] == "tune"]
    labs = []
    for d in sorted({r["day"] for r in tune}):
        book = VS.book_from([r for r in tune if r["day"] != d], names)
        labs.extend(run_units([r for r in tune if r["day"] == d], book, **kw))
    return VS.measure(tune, labs, names)


def test(lines, names, **kw):
    tune = [r for r in lines if r["half"] == "tune"]
    tst = [r for r in lines if r["half"] == "test"]
    book = VS.book_from(tune, names)
    return VS.measure(tst, run_units(tst, book, **kw), names)


def short(res):
    a = res["all"]
    return (f"F1med {res['pair_median']['F1']:.3f} Pmed {res['pair_median']['P']:.3f} Rmed {res['pair_median']['R']:.3f} "
            f"Pall {res['pair_pooled']['P']:.3f} Rall {res['pair_pooled']['R']:.3f} Fall {res['pair_pooled']['F']:.3f} "
            f"wrong {a['wrong_same']:.3f} unk {a['unknown']:.2f} dec_acc {a['decided_acc']} selfP {a['self_P']} selfR {a['self_R']}")


def main():
    info, names, lines = VS.load_all()
    # 確かめ: 試験セットの会話の番号が今の記録と合っているか（行の音声が会話の機械の集計に入っているか）
    bad = sum(1 for r in lines if r["conv"] >= len(convs[r["day"]]))
    print("conv index out of range:", bad)
    which = sys.argv[1] if len(sys.argv) > 1 else "both"
    configs = [("conv", None, True, True), ("rec", None, True, True)]
    for g in (1, 3, 5, 10, 20):
        configs.append(("join", g, True, True))
    configs += [("join", 5, False, False), ("daydev", None, True, True), ("day", None, True, True)]
    for mode, g, nd, npl in configs:
        assign(lines, mode, g, nd, npl)
        nunits = len({r["unit"] for r in lines if r["half"] == "test"})
        name = f"{mode} gap{g} dev{int(nd)} place{int(npl)} units(test)={nunits}"
        if which in ("both", "tune"):
            print("TUNE", name, short(loo(lines, names)), flush=True)
        if which in ("both", "test"):
            print("TEST", name, short(test(lines, names)), flush=True)


if __name__ == "__main__":
    main()
