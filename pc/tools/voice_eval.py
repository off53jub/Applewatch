"""声 → 人の物差し（s65。2026-12-07）。試験セット voice-v1 と「行 → 札（と候補）」の表を受け取り、同じ数え方で数を出す。

札の表（JSON の並び）: [{line_id, cluster, decided, person, cands:[{person, score}...]}]
- cluster: 行の札（同じ値＝同じ人とした）。None/"" は札なし（だれとも組にしない）。録音をまたいで同じ値でもよい
- decided: 人まで決めたか。person: 決めたときの人（"me"＝本人、それ以外は名前）
- cands: 候補（上位から）
--app を付けると、試験セットに控えた「今のアプリの札」を表にする（前の数）。

正解: PLAUD の話し手（grp = 日|録音|話者）。人の名前は names.json の弱い正解（組の札の 6 割以上が同じ名前）。
本人の組は、録音ごとにアプリの me がいちばん多い組（弱い正解。アプリの札に寄りかかっている点に注意）。

数えるもの（試験用の半分・既定）:
- 録音ごとの組の 適合／再現／F1（中央値と全体）。札のある行どうしだけ
- 違う人を同じ札: 録音×札で、多数の話し手（me は本人の組）と違う行の割合
- 本人の 適合／再現、長さ別・機械別、札なし・分からない（人を決めない）の割合、決めた行の当たり、候補の上位 1／3 の当たり

使い方（Python 3.11）: python -X utf8 voice_eval.py (--app | --labels 表.json) [--half test|tune|all] [--subset campp] [--json 出力]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

TS = Path(os.environ["LOCALAPPDATA"]) / "LifeLogPC" / "testset" / "voice-v1"
MIN_REC = 5  # 録音の中で札のある行がこれ未満なら、組の数え方に入れない


def bucket(d: float) -> str:
    return "<1.5" if d < 1.5 else "1.5-3" if d < 3 else "3-6" if d < 6 else ">=6"


def load(ts: Path = TS):
    info = json.loads((ts / "index.json").read_text(encoding="utf-8"))
    names = json.loads((ts / "names.json").read_text(encoding="utf-8"))["groups"]
    return info, names


def app_labels(lines: list[dict]) -> list[dict]:
    out = []
    for r in lines:
        sid, nm = r["app"]["sid"], r["app"]["name"]
        named = bool(sid) and (sid == "me" or (nm and not str(nm).startswith("人物")))
        out.append({"line_id": r["line_id"], "cluster": sid, "decided": named,
                    "person": ("me" if sid == "me" else nm) if named else None, "cands": []})
    return out


def subset_ids(ts: Path, tag: str) -> set[str]:
    ids = set()
    for ln in open(ts / "emb" / tag / "meta.jsonl", encoding="utf-8"):
        for row in json.loads(ln)["rows"]:
            ids.add(row[0])
    return ids


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else float("nan")
    r = tp / (tp + fn) if tp + fn else float("nan")
    f = 2 * p * r / (p + r) if p + r and p == p and r == r else float("nan")
    return round(p, 3), round(r, 3), round(f, 3)


def evaluate(lines: list[dict], labels: dict[str, dict], names: dict[str, str]) -> dict:
    by_rec = defaultdict(list)
    for r in lines:
        by_rec[r["rec"]].append(r)
    # 本人の組（録音ごと・弱い正解）
    self_grp = {g.rsplit("|", 1)[0]: g for g, n in names.items() if n == "me"}

    def lab(r):
        x = labels.get(r["line_id"]) or {}
        c = x.get("cluster")
        return None if c in (None, "") else str(c)

    # 1) 組の適合・再現
    per = []
    pool = Counter()
    for rec, ls in by_rec.items():
        ls = [r for r in ls if lab(r) is not None]
        if len(ls) < MIN_REC or len({r["grp"] for r in ls}) < 2:
            continue
        tp = fp = fn = 0
        for i in range(len(ls)):
            a = ls[i]
            for b in ls[i + 1:]:
                st, sp = a["grp"] == b["grp"], lab(a) == lab(b)
                tp += st and sp
                fp += (not st) and sp
                fn += st and not sp
        per.append(prf(tp, fp, fn))
        pool.update(tp=tp, fp=fp, fn=fn)
    med = lambda k: round(statistics.median([x[k] for x in per if x[k] == x[k]]), 3) if per else None  # noqa: E731
    out = {"recordings": len(per), "pair_median": {"P": med(0), "R": med(1), "F1": med(2)},
           "pair_pooled": dict(zip("PRF", prf(pool["tp"], pool["fp"], pool["fn"])))}

    # 2) 違う人を同じ札（行ごとの印）
    wrong = {}
    for rec, ls in by_rec.items():
        g = defaultdict(list)
        for r in ls:
            if lab(r) is not None:
                g[lab(r)].append(r)
        for c, lr in g.items():
            maj = Counter(r["grp"] for r in lr).most_common(1)[0][0]
            x = labels.get(lr[0]["line_id"]) or {}
            if x.get("person") == "me" and rec in self_grp:
                maj = self_grp[rec]
            for r in lr:
                wrong[r["line_id"]] = r["grp"] != maj

    # 3) 行ごとの見方（長さ別・機械別をまとめて）
    def stats(sel: list[dict]) -> dict:
        n = len(sel)
        if not n:
            return {"n": 0}
        labd = [r for r in sel if lab(r) is not None]
        dec = [r for r in sel if (labels.get(r["line_id"]) or {}).get("decided")]
        dec_n = [r for r in dec if r["grp"] in names]
        hit = sum(1 for r in dec_n if labels[r["line_id"]].get("person") == names[r["grp"]])
        cand = [r for r in sel if r["grp"] in names and (labels.get(r["line_id"]) or {}).get("cands")]
        t1 = sum(1 for r in cand if [c["person"] for c in labels[r["line_id"]]["cands"][:1]] == [names[r["grp"]]])
        t3 = sum(1 for r in cand if names[r["grp"]] in [c["person"] for c in labels[r["line_id"]]["cands"][:3]])
        me_pred = [r for r in sel if (labels.get(r["line_id"]) or {}).get("person") == "me" and r["rec"] in self_grp]
        me_true = [r for r in sel if r["rec"] in self_grp and self_grp[r["rec"]] == r["grp"]]
        me_tp = sum(1 for r in me_pred if self_grp[r["rec"]] == r["grp"])
        return {
            "n": n,
            "labeled": round(len(labd) / n, 3),
            "wrong_same": round(sum(1 for r in labd if wrong.get(r["line_id"])) / len(labd), 3) if labd else None,
            "unknown": round(1 - len(dec) / n, 3),
            "decided_n": len(dec_n),
            "decided_acc": round(hit / len(dec_n), 3) if dec_n else None,
            "cand_n": len(cand),
            "cand_top1": round(t1 / len(cand), 3) if cand else None,
            "cand_top3": round(t3 / len(cand), 3) if cand else None,
            "self_P": round(me_tp / len(me_pred), 3) if me_pred else None,
            "self_R": round(me_tp / len(me_true), 3) if me_true else None,
            "self_n": len(me_true),
        }

    out["all"] = stats(lines)
    for b in ("<1.5", "1.5-3", "3-6", ">=6"):
        out["dur " + b] = stats([r for r in lines if bucket(r["dur"]) == b])
    for d in ("watch", "phone"):
        out["dev " + d] = stats([r for r in lines if r["dev"] == d])
    return out


def show(name: str, res: dict) -> None:
    print(f"== {name}: recordings {res['recordings']}  pair median P/R/F1 {res['pair_median']}  pooled {res['pair_pooled']}")
    keys = ["n", "labeled", "wrong_same", "unknown", "decided_n", "decided_acc", "cand_n", "cand_top1", "cand_top3",
            "self_P", "self_R", "self_n"]
    print("   " + " ".join(f"{k:>11}" for k in ["part"] + keys))
    for part in ["all", "dur <1.5", "dur 1.5-3", "dur 3-6", "dur >=6", "dev watch", "dev phone"]:
        s = res[part]
        print("   " + " ".join(f"{str(x):>11}" for x in [part] + [s.get(k, "") for k in keys]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", action="store_true")
    ap.add_argument("--labels")
    ap.add_argument("--half", default="test")
    ap.add_argument("--subset", help="特徴を取れた行だけにする（emb/<tag>）")
    ap.add_argument("--json")
    ap.add_argument("--name", default="")
    a = ap.parse_args()
    info, names = load()
    lines = [r for r in info["lines"] if a.half == "all" or r["half"] == a.half]
    if a.subset:
        ids = subset_ids(TS, a.subset)
        lines = [r for r in lines if r["line_id"] in ids]
    labs = app_labels(lines) if a.app else json.loads(Path(a.labels).read_text(encoding="utf-8"))
    res = evaluate(lines, {x["line_id"]: x for x in labs}, names)
    show(a.name or ("app" if a.app else a.labels), res)
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
