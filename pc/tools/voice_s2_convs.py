"""s65 第 2 段（2026-12-08）: 試験セット voice-v1 の日の会話の 始まり・終わり・場所・機械を記録から読み（読むだけ）、
testset/voice-v1/derived/ に置く。
- convs.json: 日 → [{conv, start, end, place, media, n, dev, devs, work}]（今の記録の会話の番号）
- conv_now.json: 行 → 今の記録での会話の番号（試験セットを作った後に記録が書き直され、4.5% の行で番号がずれていた）

使い方（Python 3.11）: python -X utf8 voice_s2_convs.py
"""
import json
import os
from collections import Counter
from pathlib import Path

HOME = Path(os.environ["LOCALAPPDATA"]) / "LifeLogPC"
TS = HOME / "testset" / "voice-v1"


def dev_of(a: str) -> str:
    return "watch" if a.endswith("-w.m4a") else "import" if a.endswith("-i.m4a") else "phone"


def main() -> int:
    info = json.loads((TS / "index.json").read_text(encoding="utf-8"))
    by = {}
    for r in info["lines"]:
        by.setdefault(r["day"], []).append(r)
    convs, now, miss = {}, {}, 0
    for day in sorted(by):  # 順に 1 日ずつ読む
        data = json.loads((HOME / "records" / f"{day}.json").read_text(encoding="utf-8"))
        cs, idx = [], {}
        for ci, c in enumerate(data.get("conversations") or []):
            ls = c.get("lines") or []
            devs = Counter(dev_of(str(l.get("audio") or "")) for l in ls if l.get("audio"))
            cs.append({"conv": ci, "start": c.get("start"), "end": c.get("end"), "place": c.get("place"),
                       "media": bool(c.get("media")), "n": len(ls), "dev": devs.most_common(1)[0][0] if devs else None,
                       "devs": dict(devs), "work": c.get("work")})
            for l in ls:
                if l.get("audio") and l.get("offset") is not None:
                    idx.setdefault((str(l["audio"]), round(float(l["offset"]), 2)), ci)
        convs[day] = cs
        for r in by[day]:
            ci = idx.get((r["audio"], round(r["s"], 2)))
            if ci is None:
                miss += 1
            else:
                now[r["line_id"]] = ci
    (TS / "derived").mkdir(exist_ok=True)
    (TS / "derived" / "convs.json").write_text(json.dumps(convs, ensure_ascii=False), encoding="utf-8")
    (TS / "derived" / "conv_now.json").write_text(json.dumps(now), encoding="utf-8")
    print("days", len(convs), "lines mapped", len(now), "missing", miss)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
