"""声 → 人の試験セット（voice-v1）を固定する（s65。2026-12-07）。本番の記録・設定は変えない。読むだけ。

物差しは PLAUD の話し手分け（録音ごとの 話者1・2…）。記録の行を PLAUD の発話と結ぶ決まりは s52speakers と同じ。
音声は 31 日で消えるので、使える録音（結べた行が 20 行以上・PLAUD の話し手が 2 人以上）の元の音声ファイル（m4a）を
そのまま写して、行の時刻と一緒に残す（切り出し・特徴取りは voice_embed.py）。

書き出し（%LOCALAPPDATA%/LifeLogPC/testset/voice-v1/）:
- index.json: 行ごと {line_id, day, plaud, rec, spk, grp, s, e, dur, est, dev, app:{sid,name,doubt,heard}, wav, half}
  ＋ 分け方（half: "tune"＝調整用 / "test"＝試験用。日を単位に、日付順で交互＝登録の声に試験の日が混ざらない）
- names.json: 弱い正解。PLAUD の組（録音×話し手）の札の 6 割以上が同じ名前（人物N でない・me でない）→ その名前。
  自分（me）は、録音ごとに me の札がいちばん多い組。
- audio/<日>/<元の名前>.m4a: 元の音声の写し

使い方（Python 3.11）: python -X utf8 voice_testset.py [--start 2026-11-07] [--end 2026-12-07] [--no-copy]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import judgecheck  # noqa: E402
import s52speakers  # noqa: E402

HOME = Path(os.environ["LOCALAPPDATA"]) / "LifeLogPC"
BASE = Path(r"D:\Lifelog")
OUT = HOME / "testset" / "voice-v1"
MIN_REC_LINES = 20   # 録音に結べた行がこれ未満なら使わない（組の数え方が不安定）
NAME_SHARE = 0.6     # 弱い正解: 組の札のうち同じ名前の割合の下限
NAME_MIN = 5


def dev_of(audio: str) -> str:
    return "watch" if audio.endswith("-w.m4a") else "import" if audio.endswith("-i.m4a") else "phone"


def plaud_names(day: str) -> list[str]:
    """timed_recordings と同じ順・同じ絞り込みで、録音の番号 → PLAUD のファイル名"""
    folder = BASE / "archive" / "plaud" / day[:4] / day[5:7]
    lines = judgecheck.record_lines(HOME, day)
    out = []
    for path in sorted(folder.glob(f"{day[8:10]}*.md")):
        rec = judgecheck.parse_official(path)
        if not rec or rec["day"] != day:
            continue
        if judgecheck.estimate_t0(rec["blocks"], lines, rec["hint"]) is not None:
            out.append(path.name)
    return out


def build_rows(start: datetime.date, end: datetime.date) -> list[dict]:
    rows = []
    d = start
    while d <= end:
        day = d.isoformat()
        d += datetime.timedelta(days=1)
        if not (HOME / "audio" / day).is_dir():
            continue
        recs = s52speakers.timed_recordings(HOME, BASE, day)
        if not recs:
            continue
        names = plaud_names(day)
        lines = s52speakers.record_lines(HOME, day)
        pairs = s52speakers.pair(lines, recs)
        data = json.loads((HOME / "records" / f"{day}.json").read_text(encoding="utf-8"))
        full = {}
        for ci, conv in enumerate(data.get("conversations") or []):
            ls = conv.get("lines") or []
            for li, l in enumerate(ls):
                key = (str(l.get("audio") or ""), l.get("offset"))
                nxt = None
                if li + 1 < len(ls) and ls[li + 1].get("audio") == l.get("audio"):
                    nxt = ls[li + 1].get("offset")
                full.setdefault(key, (l, nxt, ci))
        seen = set()
        for line, (ri, spk) in pairs:
            key = (line["key"]["audio"], line["key"]["offset"])
            l, nxt, ci = full.get(key, (None, None, None))
            if l is None or not key[0] or key[1] is None or key in seen:
                continue
            seen.add(key)
            off = float(key[1])
            endt = l.get("end")
            est = False
            if endt is None:  # 終わりの無い行は次の行の始めか、文字数（7 文字/秒）から見積もる
                guess = off + max(0.8, len(str(l.get("text") or "")) / 7.0)
                endt = min(guess, float(nxt)) if nxt is not None and float(nxt) > off else guess
                est = True
            a = key[0]
            sid = l.get("speakerID")
            rows.append({
                "line_id": f"{day}|{a}|{off:.2f}", "day": day, "audio": a, "conv": ci,
                "plaud": names[ri] if ri < len(names) else None, "rec": f"{day}|{ri}", "spk": spk,
                "grp": f"{day}|{ri}|{spk}", "s": round(off, 3), "e": round(float(endt), 3),
                "dur": round(float(endt) - off, 3), "est": est, "dev": dev_of(a),
                "app": {"sid": str(sid) if sid else None, "name": l.get("speaker"), "doubt": l.get("speakerDoubt"),
                        "heard": l.get("heardSpeakerID"), "media": bool(l.get("media"))},
            })
    return rows


def weak_names(rows: list[dict]) -> dict[str, str]:
    by_rec = defaultdict(list)
    for r in rows:
        by_rec[r["rec"]].append(r)
    out = {}
    for rec, ls in by_rec.items():
        me = Counter(r["grp"] for r in ls if r["app"]["sid"] == "me")
        self_grp = me.most_common(1)[0][0] if me else None
        for g in {r["grp"] for r in ls}:
            gl = [r for r in ls if r["grp"] == g and r["app"]["sid"]]
            if len(gl) < NAME_MIN:
                continue
            if g == self_grp:
                out[g] = "me"
                continue
            c = Counter(r["app"]["name"] for r in gl if r["app"]["sid"] != "me" and r["app"]["name"]
                        and not str(r["app"]["name"]).startswith("人物"))
            if c:
                nm, k = c.most_common(1)[0]
                if k / len(gl) >= NAME_SHARE:
                    out[g] = nm
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-11-07")
    ap.add_argument("--end", default=datetime.date.today().isoformat())
    ap.add_argument("--no-copy", action="store_true")
    a = ap.parse_args()
    rows = build_rows(datetime.date.fromisoformat(a.start), datetime.date.fromisoformat(a.end))
    print("paired lines", len(rows), flush=True)
    rows = [r for r in rows if not r["app"]["media"]]
    by_rec = defaultdict(list)
    for r in rows:
        by_rec[r["rec"]].append(r)
    ok = {k for k, ls in by_rec.items() if len(ls) >= MIN_REC_LINES and len({r["grp"] for r in ls}) >= 2}
    days = sorted({r["day"] for r in rows if r["rec"] in ok})
    half = {d: ("tune" if i % 2 == 0 else "test") for i, d in enumerate(days)}
    OUT.mkdir(parents=True, exist_ok=True)
    kept, copied, missing, size = [], 0, 0, 0
    for r in sorted((r for r in rows if r["rec"] in ok), key=lambda r: (r["day"], r["audio"], r["s"])):
        src = HOME / "audio" / r["day"] / r["audio"]
        dst = OUT / "audio" / r["day"] / r["audio"]
        r["wav"] = f"audio/{r['day']}/{r['audio']}"
        r["half"] = half[r["day"]]
        if not dst.is_file():
            if not src.is_file():
                r["wav"] = None
                missing += 1
            elif not a.no_copy:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)  # 順に 1 つずつ（並列にしない）
                copied += 1
        kept.append(r)
    files = {r["wav"] for r in kept if r["wav"]}
    size = sum((OUT / f).stat().st_size for f in files if (OUT / f).is_file())
    names = weak_names(kept)
    info = {
        "version": "voice-v1", "made": datetime.datetime.now().isoformat(timespec="seconds"),
        "truth": "PLAUD の話し手（録音ごと）。grp = 日|録音の番号|話者。行の結び方は s52speakers.pair と同じ",
        "split": "日を単位に日付順で交互。最初の日が tune（調整用・登録の声もここからだけ）、次が test（試験用）",
        "halves": half, "min_rec_lines": MIN_REC_LINES,
        "audio": "元の m4a の写し。行は s〜e 秒（est=True は終わりを見積もった行）",
        "counts": {"lines": len(kept), "lines_with_audio": sum(1 for r in kept if r["wav"]), "recordings": len(ok),
                   "files": len(files), "bytes": size, "missing_lines": missing},
        "lines": kept,
    }
    (OUT / "index.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    (OUT / "names.json").write_text(json.dumps({"rule": "組の札の 6 割以上（5 行以上）が同じ名前。me は録音ごとに me の札がいちばん多い組",
                                                "groups": names}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(json.dumps(info["counts"], ensure_ascii=False), "copied", copied, "named groups", len(names),
          Counter(names.values()).most_common(12))
    return 0


if __name__ == "__main__":
    sys.exit(main())
