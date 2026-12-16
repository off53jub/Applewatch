"""LifeLog PC: 時計の袖のこすれを見分けて、こすれた行の確からしさを下げる（2026-12-16 本人の相談「冬は袖の音で時計がやられる」）。

なぜ PC で見るか
----------------
時計の区切りは届いたらすぐ PC に預けられ（POST /jobs）、iPhone の音の調べ（CaptureSafety.swift の AudioCheck）より先に
PC が文字にする。しかも iPhone のこすれの決まり（60Hz より下が 6 割）は、時計の音（16kHz の AAC）では 11 月〜12 月の
約 11 万行で 1 度も当たっていなかった（低い音がそもそも入っていない）。そこで PC が預かった音で見る。

決まり（0.5 秒ごと。声や物音のある -45dBFS より大きい所だけ）
  300〜4000Hz の強さが平ら（スペクトルの平らさ ≥ FLAT）で、かつ 2kHz より上が HIGH 以上 → こすれ（「シャッシャッ」）
  行の区間のうち、こすれの 0.5 秒が LINE_SHARE 以上 → その行は「こすれた行」: rubbed を付け、confidence に CONF_SCALE を掛ける
  （iPhone のこすれた行と同じ 0.85。確からしさが下がった行は、確かめたほうがよい行・弱い行に入りやすくなる）

測った数（2026-12-16・11/16〜12/15 の時計の行のうち PLAUD と時刻の合った 14,174 行。母艦
reports/asr-ab-2026-12-14/sleeve-watch-2026-12-16.json）:
  こすれた行（298 行・2.1%）の PLAUD との合い方 0.51、こすれの無い行 0.69。
  雑音を除いて（GTCRN）聞き直しても、こすれた行は良くならなかった（0.53 → 0.51）。だから enhance は足さない。
  こすれた 0.5 秒を弱める・3.5kHz より上を切る・こすれた 0.5 秒だけ 3kHz より上を切る、も Haas で 0.53〜0.52（150 行）。
  音を直して取り戻すのは難しいので、ここでは「こすれた行を確かな行として扱わない」だけにする。

config.json の "rub_check": false で止める（既定は使う）。文の中身はどこにも書かない（数だけ）。
"""

from __future__ import annotations

import numpy as np

BLOCK = 0.5          # 秒
LOUD_DB = -45.0      # これより大きい 0.5 秒だけを見る（iPhone の AudioCheck と同じ）
FLAT = 0.25          # 300〜4000Hz の平らさ（仮・12/16 の測りで選んだ）
HIGH = 0.15          # 2kHz より上の割合（仮）
LINE_SHARE = 0.4     # 行のうちこすれた 0.5 秒の割合（iPhone の AudioCheck.rubbed と同じ）
CONF_SCALE = 0.85    # こすれた行の確からしさに掛ける（iPhone と同じ）
CONF_DEFAULT = 0.8   # 確からしさの無い行は、これに掛ける（iPhone と同じ）


def on(config: dict | None) -> bool:
    return (config or {}).get("rub_check") is not False


def is_watch(name: str | None) -> bool:
    """時計で録った区切りか（名前の終わりが -w.m4a。測ったのは時計の音だけ）"""
    return bool(name) and str(name).endswith("-w.m4a")


def flags(audio: np.ndarray, rate: int) -> tuple[np.ndarray, np.ndarray]:
    """0.5 秒ごとの (音がある, こすれ)。音が短すぎれば空"""
    size = int(rate * BLOCK)
    count = len(audio) // size if size > 0 else 0
    if count == 0:
        empty = np.zeros(0, dtype=bool)
        return empty, empty
    blocks = np.asarray(audio[: count * size], dtype=np.float64).reshape(count, size)
    level = 10 * np.log10(np.maximum((blocks ** 2).mean(axis=1), 1e-12))
    power = np.abs(np.fft.rfft(blocks * np.hanning(size), axis=1)) ** 2
    freqs = np.fft.rfftfreq(size, 1 / rate)
    total = power.sum(axis=1) + 1e-20
    high = power[:, freqs > 2000].sum(axis=1) / total
    mid = power[:, (freqs > 300) & (freqs < 4000)] + 1e-20
    flat = np.exp(np.log(mid).mean(axis=1)) / mid.mean(axis=1)
    loud = level > LOUD_DB
    return loud, loud & (flat >= FLAT) & (high >= HIGH)


def share(loud: np.ndarray, rub: np.ndarray, start: float, end: float) -> float:
    """行の区間（秒）のうち、音のある 0.5 秒の中でこすれた割合"""
    first = max(0, int(start / BLOCK))
    last = max(first + 1, int(np.ceil(end / BLOCK)))
    voiced = loud[first:last]
    if not voiced.any():
        return 0.0
    return float(rub[first:last][voiced].mean())


def mark(lines: list[dict], audio: np.ndarray, rate: int) -> dict:
    """こすれた行に rubbed を付け、確からしさを下げる。{"lines": 行の数, "rubbed": 付けた数, "blocks": こすれた 0.5 秒の数}"""
    loud, rub = flags(audio, rate)
    out = {"lines": len(lines), "rubbed": 0, "blocks": int(rub.sum())}
    if not rub.any():
        return out
    for line in lines:
        if not isinstance(line, dict):
            continue
        start = line.get("start")
        if isinstance(start, bool) or not isinstance(start, (int, float)):
            continue
        end = line.get("end")
        end = float(end) if isinstance(end, (int, float)) and not isinstance(end, bool) and end > start else float(start) + 1.0
        if share(loud, rub, float(start), end) < LINE_SHARE:
            continue
        line["rubbed"] = True
        conf = line.get("confidence")
        base = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) else CONF_DEFAULT
        line["confidence"] = round(base * CONF_SCALE, 2)
        out["rubbed"] += 1
    return out
