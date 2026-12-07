"""s65voice（新しい決め方）を試験セット voice-v1 の上で影として動かし、voice_eval と同じ物差しで測る（s65。2026-12-07）。

- 登録の声は「調整用（tune）」の日の行だけから作る（弱い正解の名前・本人の組・3 秒以上）。測るのは「試験用（test）」
- しきい値は調整用の中で「1 日抜き」（その日を除いた調整用の日で登録 → その日で測る）で決める
- 会話の単位: rec＝PLAUD の録音（物差しと同じ切れ目。本番には無い）／conv＝アプリの会話（日|会話の番号。本番にある）

使い方（Python 3.11）:
  python -X utf8 voice_shadow.py sweep            # 調整用で選び方を比べる
  python -X utf8 voice_shadow.py run --out 表.json [--method avg --th 0.55 --accept 0.55 --margin 0.08 ...]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import s65voice  # noqa: E402
import voice_eval  # noqa: E402

TS = voice_eval.TS


def chunk_t(audio: str) -> float:
    b = audio.split("-")
    try:
        return datetime.datetime.strptime(b[0] + b[1][:6], "%Y%m%d%H%M%S").timestamp()
    except (ValueError, IndexError):
        return 0.0


def load_all(tag: str = "campp", sub_day: bool = False):
    info, names = voice_eval.load()
    dim = json.load(open(TS / "emb" / tag / "info.json"))["dim"]
    V = np.fromfile(TS / "emb" / tag / "lines.f32", dtype=np.float32).reshape(-1, dim)
    vec, k = {}, 0
    for ln in open(TS / "emb" / tag / "meta.jsonl", encoding="utf-8"):
        for row in json.loads(ln)["rows"]:
            vec[row[0]] = V[k]
            k += 1
    lines = [r for r in info["lines"] if r["line_id"] in vec]
    for r in lines:
        r["v"] = vec[r["line_id"]]
        r["T"] = chunk_t(r["audio"]) + r["s"]
    if sub_day:  # 日の平均を引く（家の PC の voices.gather と同じ考え）
        by = defaultdict(list)
        for r in lines:
            by[r["day"]].append(r["v"])
        mu = {d: np.mean(v, 0) for d, v in by.items()}
        for r in lines:
            x = r["v"] - mu[r["day"]]
            r["v"] = x / max(np.linalg.norm(x), 1e-9)
    return info, names, lines


SELF_PROTOS = 2


def book_from(lines: list[dict], names: dict, long_s: float = 3.0, per_dev: bool = True, min_n: int = 3,
              self_protos: int | None = None) -> dict:
    sel = [r for r in lines if r["grp"] in names and r["dur"] >= long_s]
    devs = [r["dev"] if per_dev else "any" for r in sel]
    return s65voice.enroll(np.stack([r["v"] for r in sel]) if sel else np.zeros((0, 1)),
                           [names[r["grp"]] for r in sel], devs, min_n,
                           {"me": SELF_PROTOS if self_protos is None else self_protos}) if sel else {}


def run_lines(lines: list[dict], book: dict, unit: str = "conv", **kw) -> list[dict]:
    groups = defaultdict(list)
    for r in lines:
        key = r["rec"] if unit == "rec" else f"{r['day']}|{r['conv']}"
        groups[key].append(r)
    out = []
    for key, ls in groups.items():
        ls = sorted(ls, key=lambda r: r["T"])
        t0 = ls[0]["T"]
        items = [{"line_id": r["line_id"], "t": r["T"] - t0, "dur": r["dur"], "dev": r["dev"], "v": r["v"]} for r in ls]
        out.extend(s65voice.label_conversation(items, book, tag=key, **kw))
    return out


def measure(lines, labels, names):
    return voice_eval.evaluate(lines, {x["line_id"]: x for x in labels}, names)


def loo_tune(lines, names, unit, per_dev=True, **kw):
    """調整用の中で 1 日抜き: 登録はほかの調整用の日、測るのはその日。行の札をつないで 1 つにして測る"""
    tune = [r for r in lines if r["half"] == "tune"]
    labs = []
    for d in sorted({r["day"] for r in tune}):
        book = book_from([r for r in tune if r["day"] != d], names, per_dev=per_dev)
        labs.extend(run_lines([r for r in tune if r["day"] == d], book, unit, **kw))
    return measure(tune, labs, names), labs


def row(name, res):
    a = res["all"]
    return (f"{name:<44} F1med {res['pair_median']['F1']:.3f} Pmed {res['pair_median']['P']:.3f} "
            f"Pall {res['pair_pooled']['P']:.3f} Rall {res['pair_pooled']['R']:.3f} | lab {a['labeled']:.2f} "
            f"wrong {a['wrong_same']:.3f} unk {a['unknown']:.2f} dec_acc {a['decided_acc']} "
            f"top1 {a['cand_top1']} top3 {a['cand_top3']} selfP {a['self_P']} selfR {a['self_R']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sweep", "run", "grid"])
    ap.add_argument("--tag", default="campp")
    ap.add_argument("--unit", default="conv")
    ap.add_argument("--method", default="avg")
    ap.add_argument("--th", type=float, default=s65voice.TH_AVG)
    ap.add_argument("--long", type=float, default=s65voice.LONG)
    ap.add_argument("--accept", type=float, default=s65voice.ACCEPT)
    ap.add_argument("--margin", type=float, default=s65voice.MARGIN)
    ap.add_argument("--self-accept", type=float, default=s65voice.SELF_ACCEPT)
    ap.add_argument("--gap", type=float, default=0.0)
    ap.add_argument("--no-unique", action="store_true")
    ap.add_argument("--no-dev", action="store_true", help="登録を機械別にしない")
    ap.add_argument("--sub-day", action="store_true")
    ap.add_argument("--half", default="test")
    ap.add_argument("--self-protos", type=int, default=SELF_PROTOS)
    ap.add_argument("--out")
    a = ap.parse_args()
    info, names, lines = load_all(a.tag, a.sub_day)
    globals()["SELF_PROTOS"] = a.self_protos
    kw = dict(method=a.method, th=a.th, long_s=a.long, accept=a.accept, margin=a.margin, neighbor_gap=a.gap,
              unique=not a.no_unique, self_accept=a.self_accept)
    if a.cmd == "run":
        tune = [r for r in lines if r["half"] == "tune"]
        test = [r for r in lines if r["half"] == a.half]
        book = book_from(tune, names, long_s=3.0, per_dev=not a.no_dev)
        print("book:", {d: len(m) for d, m in book.items()}, flush=True)
        labs = run_lines(test, book, a.unit, **kw)
        voice_eval.show(f"s65 {a.unit} {kw}", measure(test, labs, names))
        if a.out:
            Path(a.out).write_text(json.dumps(labs, ensure_ascii=False), encoding="utf-8")
        return 0
    if a.cmd == "sweep":  # まとめ方としきい値（人は決めない＝入口だけ）。調整用の半分
        tune = [r for r in lines if r["half"] == "tune"]
        for unit in ("rec", "conv"):
            for method, ths in (("avg", (0.45, 0.5, 0.55, 0.6, 0.65, 0.7)), ("seq", (0.4, 0.5, 0.6)),
                                ("two", (0.5, 0.55, 0.6, 0.65)), ("spec", (0.6,))):
                for th in ths:
                    labs = run_lines(tune, {}, unit, method=method, th=th, long_s=a.long)
                    print(row(f"{unit} {method} th{th} long{a.long}", measure(tune, labs, names)), flush=True)
        return 0
    if a.cmd == "grid":  # 人を決めるしきい値（1 日抜き）
        for acc in (0.45, 0.5, 0.55, 0.6, 0.65):
            for mg in (0.0, 0.05, 0.1, 0.15):
                kw2 = dict(kw, accept=acc, margin=mg)
                res, _ = loo_tune(lines, names, a.unit, per_dev=not a.no_dev, **kw2)
                print(row(f"loo {a.unit} acc{acc} mg{mg}", res), flush=True)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
