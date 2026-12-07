"""s65 第 2 段（2026-12-08）の測り。試験セットの派生物 derived/convs.json・conv_now.json は voice_s2_convs.py で作る。
A3b: PLAUD が本人の名前を付けた話者（16 録音）を本人の正解にして、本人の適合・再現を測り直す"""
from pathlib import Path
import re, sys
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice_eval  # noqa
import voice_shadow as VS  # noqa

GEN = re.compile(r"(話者|Speaker )\d+$")


def self_pr(lines, labs, truth_grp):
    sel = [r for r in lines if r["rec"] in truth_grp]
    pred = [r for r in sel if (labs.get(r["line_id"]) or {}).get("person") == "me"]
    true = [r for r in sel if r["grp"] == truth_grp[r["rec"]]]
    tp = sum(1 for r in pred if r["grp"] == truth_grp[r["rec"]])
    p = tp / len(pred) if pred else float("nan")
    rr = tp / len(true) if true else float("nan")
    return f"録音 {len({r['rec'] for r in sel})}・本人の行 {len(true)}・本人と決めた {len(pred)}・適合 {p:.3f}・再現 {rr:.3f}"


def main():
    info, names, lines = VS.load_all()
    allrows = info["lines"]
    plaud_self = {}
    for r in allrows:
        if not GEN.match(r["spk"]):
            plaud_self[r["rec"]] = r["grp"]
    print("PLAUD が本人の名前を付けた録音", len(plaud_self))
    lab_cnt = defaultdict(Counter)
    for r in allrows:
        if r["app"]["sid"]:
            lab_cnt[r["grp"]]["all"] += 1
            lab_cnt[r["grp"]]["me"] += r["app"]["sid"] == "me"
    strict = {g for g, c in lab_cnt.items() if c["all"] >= 5 and c["me"] / c["all"] >= 0.8}
    names_strict = {g: n for g, n in names.items() if n != "me" or g in strict}
    # 弱い正解（me 最多）と PLAUD の本人の一致
    me_grp = {g.rsplit("|", 1)[0]: g for g, n in names.items() if n == "me"}
    both = [k for k in plaud_self if k in me_grp]
    print("弱い正解の本人の組と PLAUD の本人: 両方ある", len(both), "一致", sum(1 for k in both if me_grp[k] == plaud_self[k]))
    strict_grp = {g.rsplit("|", 1)[0]: g for g, n in names_strict.items() if n == "me"}
    both = [k for k in plaud_self if k in strict_grp]
    print("8 割以上の本人の組と PLAUD の本人: 両方ある", len(both), "一致", sum(1 for k in both if strict_grp[k] == plaud_self[k]))
    for half in ("test", "tune"):
        part = [r for r in lines if r["half"] == half]
        app = {x["line_id"]: x for x in voice_eval.app_labels(part)}
        print(f"[{half}] アプリ（今）", self_pr(part, app, plaud_self))
    tune = [r for r in lines if r["half"] == "tune"]
    test = [r for r in lines if r["half"] == "test"]
    for nm, nms in (("s65 いまの登録", names), ("s65 登録 8 割以上", names_strict)):
        book = VS.book_from(tune, nms)
        labs = {x["line_id"]: x for x in VS.run_lines(test, book, "conv")}
        print(f"[test] {nm}", self_pr(test, labs, plaud_self))
        labs2 = []
        for d in sorted({r["day"] for r in tune}):
            bk = VS.book_from([r for r in tune if r["day"] != d], nms)
            labs2.extend(VS.run_lines([r for r in tune if r["day"] == d], bk, "conv"))
        print(f"[tune-loo] {nm}", self_pr(tune, {x['line_id']: x for x in labs2}, plaud_self))


if __name__ == "__main__":
    main()
