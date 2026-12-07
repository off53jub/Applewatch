"""s65 第 2 段（2026-12-08）の測り。試験セットの派生物 derived/convs.json・conv_now.json は voice_s2_convs.py で作る。
A3: 本人の物差しを確かめる。録音ごとに
  (a) PLAUD でいちばん長く話している話者（PLAUD の文字数・区間の長さ）
  (b) 時計にいちばん近い話者（時計の行の音の大きさ rms の中央値がいちばん大きい組）
  (c) アプリの me がいちばん多い組（今の弱い正解）
が食い違う録音を数え、例を出す。さらに本人の登録を「me が 8 割以上の組だけ」にすると数字が動くか。"""
import json, statistics, sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import judgecheck  # noqa
import s65voice  # noqa
import voice_eval  # noqa
import voice_shadow as VS  # noqa

TS = voice_eval.TS
BASE = Path(r"D:\Lifelog")


def main():
    info, names, lines = VS.load_all()
    allrows = info["lines"]
    rms = {}
    for ln in open(TS / "emb" / "campp" / "meta.jsonl", encoding="utf-8"):
        for row in json.loads(ln)["rows"]:
            rms[row[0]] = row[1]
    by_rec = defaultdict(list)
    for r in allrows:
        by_rec[r["rec"]].append(r)
    res = []
    for rec, ls in sorted(by_rec.items()):
        plaud = ls[0]["plaud"]
        day = ls[0]["day"]
        spk_chars, spk_secs = Counter(), Counter()
        if plaud:
            off = judgecheck.parse_official(BASE / "archive" / "plaud" / day[:4] / day[5:7] / plaud)
            if off:
                for b in off["blocks"]:
                    spk_chars[b["spk"]] += len(b["n"])
                    spk_secs[b["spk"]] += b["end"] - b["t"]
        grp_of = lambda s: f"{rec.rsplit('|', 1)[0]}|{rec.rsplit('|', 1)[1]}|{s}"  # noqa
        me_cnt = Counter(r["grp"] for r in ls if r["app"]["sid"] == "me")
        lab_cnt = Counter(r["grp"] for r in ls if r["app"]["sid"])
        line_secs = Counter()
        for r in ls:
            line_secs[r["grp"]] += r["dur"]
        loud = {}
        for g in {r["grp"] for r in ls}:
            w = [rms[r["line_id"]] for r in ls if r["grp"] == g and r["dev"] == "watch" and r["line_id"] in rms and r["dur"] >= 1.5]
            if len(w) >= 3:
                loud[g] = statistics.median(w)
        a_plaud = grp_of(spk_chars.most_common(1)[0][0]) if spk_chars else None
        a_lines = line_secs.most_common(1)[0][0]
        b = max(loud, key=loud.get) if loud else None
        c = me_cnt.most_common(1)[0][0] if me_cnt else None
        share = {g: me_cnt[g] / lab_cnt[g] for g in lab_cnt}
        devs = Counter(r["dev"] for r in ls)
        res.append(dict(rec=rec, half=ls[0]["half"], n=len(ls), devs=dict(devs), a=a_plaud, a2=a_lines, b=b, c=c,
                        chars={grp_of(k): v for k, v in spk_chars.items()}, loud={k: round(v, 4) for k, v in loud.items()},
                        me=dict(me_cnt), lab=dict(lab_cnt), secs={k: round(v) for k, v in line_secs.items()},
                        share={k: round(v, 2) for k, v in share.items()}))
    n = len(res)
    withc = [x for x in res if x["c"]]
    print("録音", n, "me のある録音", len(withc))
    for key, nm in (("a", "PLAUD の文字がいちばん多い"), ("a2", "結べた行の秒がいちばん長い"), ("b", "時計で音がいちばん大きい")):
        have = [x for x in withc if x[key]]
        agree = sum(1 for x in have if x[key] == x["c"])
        print(f"{nm} vs アプリの me 最多: 比べられた {len(have)}・一致 {agree}・食い違い {len(have) - agree}")
    have = [x for x in withc if x["a"] and x["b"]]
    print("3 つそろう録音", len(have), "a=b", sum(1 for x in have if x["a"] == x["b"]),
          "a=b=c", sum(1 for x in have if x["a"] == x["b"] == x["c"]),
          "a=b!=c", sum(1 for x in have if x["a"] == x["b"] != x["c"]))
    # 本人の組の me の割合
    sh = [x["share"][x["c"]] for x in withc]
    print("本人の組（me 最多）の me の割合: 中央値", statistics.median(sh), "8 割以上", sum(1 for s in sh if s >= 0.8), "/", len(sh))
    # 食い違いの例
    print("\n== 食い違いの例")
    ex = [x for x in withc if (x["a"] and x["a"] != x["c"]) or (x["b"] and x["b"] != x["c"])]
    for x in ex:
        print(json.dumps({k: x[k] for k in ("rec", "half", "n", "devs", "a", "b", "c", "chars", "loud", "me", "lab", "secs", "share")},
                         ensure_ascii=False))
    (TS / "derived" / "self_recs.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

    # 本人の登録を作り直す
    print("\n== 本人の登録の作り直し（試験用・会話単位・おすすめ C）")
    lab_cnt = defaultdict(Counter)
    for r in allrows:
        if r["app"]["sid"]:
            lab_cnt[r["grp"]]["all"] += 1
            if r["app"]["sid"] == "me":
                lab_cnt[r["grp"]]["me"] += 1
    strict = {g for g, c in lab_cnt.items() if c["all"] >= 5 and c["me"] / c["all"] >= 0.8}
    tune = [r for r in lines if r["half"] == "tune"]
    test = [r for r in lines if r["half"] == "test"]
    names_strict_enroll = {g: n for g, n in names.items() if n != "me" or g in strict}
    names_strict_truth = names_strict_enroll
    print("本人の組: いまの数", sum(1 for v in names.values() if v == "me"), "→ 8 割以上", sum(1 for v in names_strict_enroll.values() if v == "me"))
    for nm, book_names, truth in (("いま（登録・正解とも me 最多）", names, names),
                                  ("登録だけ 8 割以上", names_strict_enroll, names),
                                  ("登録も正解も 8 割以上", names_strict_enroll, names_strict_truth),
                                  ("登録いまのまま・正解だけ 8 割以上", names, names_strict_truth)):
        book = VS.book_from(tune, book_names)
        labs = VS.run_lines(test, book, "conv")
        r = VS.measure(test, labs, truth)
        print(nm, VS.row("", r))
        # 調整用の 1 日抜き
        labs2 = []
        for d in sorted({r["day"] for r in tune}):
            bk = VS.book_from([r for r in tune if r["day"] != d], book_names)
            labs2.extend(VS.run_lines([r for r in tune if r["day"] == d], bk, "conv"))
        print("   tune-loo", VS.row("", VS.measure(tune, labs2, truth)))


if __name__ == "__main__":
    main()
