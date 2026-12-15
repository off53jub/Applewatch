"""LifeLog PC: 本人が直した行を正解集にして、PC の版が変わるたびに同じ音声で点数を出す（s21 精15。2026-11-22）。

正解集＝あなた向けのモデルの材料（HOME/personal/data の samples.jsonl と .wav）のうち、人が確かめたもの
（iPhone で直した文・PC の「聞いて直す」で答えたもの）。自動の材料（"origin": "pc-auto"。モデルが書いた文）は入れない。
新しく貯める置き場は作らない（同じ材料をそのまま使う。材料は勝手に消さない決まりなので、正解集も減らない）。

点数（HOME/goldset-scores.json。{"builds": {"<BUILD>": {"at", "items", "cer", "engines": {モデル: cer}, "seconds"}}}）:
- PC の版（BUILD.txt の番号）が前に点数を出した版と違えば、重い仕事の時間帯（00:00〜05:00・08:30〜18:00）で、
  新しい区切りの仕事が待っていないときに、正解集の音声を今のモデルで文字にして、文字の誤りの割合（CER。小さいほど良い）を出す。
  多数決の文の CER と、モデルごとの文の CER。1 回の上限は BUDGET 秒。途中で新しい区切りが来たら止めて、あとでやり直す。
- 同じ版でも、正解集が前より RESCORE_GROWTH 個以上増えたら出し直す（数が違う点数を比べないよう、items を残す）。
文の中身はどこにも出さない（数だけ）。
s79 33-34・33-36（2026-12-13）: 機械の正解（HOME/goldset-machine）でも同じように点数を出す（場面ごと・固有名詞・Whisper の票の効き目。
下の「機械の正解」の節。docs/s79-pc.md）。
"""

from __future__ import annotations

import datetime
import json
import os
import time
import unicodedata
import wave
from pathlib import Path
from typing import Callable

import numpy as np

FILE = "goldset-scores.json"
BUDGET = 900.0          # 1 回の上限（秒）
RESCORE_GROWTH = 20     # 正解集がこれだけ増えたら、同じ版でも出し直す
KEEP_BUILDS = 30
RATE = 16000


def norm(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", text or "") if ch.isalnum())


def edit_distance(a: str, b: str) -> int:
    """文字の置き換え・足し・抜けの数（Levenshtein）"""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def cer(pairs: list[tuple[str, str]]) -> float | None:
    """(正解, 書いた文) の並びの CER（誤りの数の合計 ÷ 正解の文字の合計）"""
    total = sum(len(norm(ref)) for ref, _ in pairs)
    if not total:
        return None
    return round(sum(edit_distance(norm(ref), norm(hyp)) for ref, hyp in pairs) / total, 4)


def items(folder: Path) -> list[dict]:
    """正解集（人が確かめた材料で、音声のファイルがあるもの）"""
    out = []
    try:
        lines = (Path(folder) / "samples.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        source = row.get("source") if isinstance(row, dict) else None
        # s22 確16: PLAUD と合う行の材料（"pc-plaud"）も、モデルが書いた文なので正解集に入れない
        if not isinstance(row, dict) or (isinstance(source, dict) and (source.get("origin") in ("pc-auto", "pc-plaud")
                                                                       or source.get("auto") is True)):
            continue
        audio = Path(folder) / str(row.get("audio") or "")
        if row.get("audio") and audio.is_file() and norm(str(row.get("text") or "")):
            out.append({"audio": audio, "text": str(row["text"])})
    return out


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


def read_scores(home: Path) -> dict:
    try:
        data = json.loads((Path(home) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"builds": {}}
    return data if isinstance(data, dict) and isinstance(data.get("builds"), dict) else {"builds": {}}


def due(home: Path, build: int, count: int) -> bool:
    """この版の点数を出す（出し直す）時か"""
    if count == 0:
        return False
    done = read_scores(home)["builds"].get(str(build))
    return not isinstance(done, dict) or count - int(done.get("items") or 0) >= RESCORE_GROWTH


def score(home: Path, folder: Path, build: int, transcribe: Callable[[np.ndarray], list[dict]],
          should_stop: Callable[[], bool], log: Callable[[str], None], budget: float = BUDGET) -> dict | None:
    """正解集を文字にして点数を出し、HOME/goldset-scores.json に書く。途中で止めたら None（書かない）。
    transcribe(音声) は多数決の行（"text"・"votes"）を返す"""
    found = items(folder)
    if not found:
        return None
    entry = _run_items(found, transcribe, should_stop, log, budget)
    if entry is None:
        return None
    data = read_scores(home)
    data["builds"][str(build)] = entry
    for old in sorted(data["builds"], key=lambda b: str(data["builds"][b].get("at") or ""))[:-KEEP_BUILDS]:
        data["builds"].pop(old, None)
    path = Path(home) / FILE
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)
    log(f"正解集の点数: 版 {build} で {entry['items']} 個、誤りの割合 {entry['cer']:.1%}（{entry['seconds']:.0f} 秒）"
        if entry["cer"] is not None else f"正解集の点数: 版 {build} で {entry['items']} 個")
    return entry


def _run_items(found: list[dict], transcribe: Callable[[np.ndarray], list[dict]], should_stop: Callable[[], bool],
               log: Callable[[str], None], budget: float, label: str = "正解集の点数") -> dict | None:
    """正解集を文字にして {"at","items","cer","engines","seconds"} を返す。途中で止めたら None"""
    started = time.time()
    voted: list[tuple[str, str]] = []
    by_engine: dict[str, list[tuple[str, str]]] = {}
    for item in found:
        if should_stop() or time.time() - started > budget:
            log(f"{label}: 途中でやめました（{len(voted)}/{len(found)} 個。あとでやり直します）")
            return None
        try:
            lines = transcribe(read_wav(item["audio"]))
        except Exception as error:  # noqa: BLE001 — 1 つ読めなくても、ほかは続ける
            log(f"{label}: 1 つ文字にできませんでした（{type(error).__name__}）")
            continue
        voted.append((item["text"], "".join(str(line.get("text") or "") for line in lines)))
        engines = {name for line in lines for name in (line.get("votes") or {})}
        for name in engines:
            text = "".join(str((line.get("votes") or {}).get(name) or "") for line in lines)
            by_engine.setdefault(name, []).append((item["text"], text))
    if not voted:
        return None
    return {"at": datetime.datetime.now().isoformat(timespec="seconds"), "items": len(voted), "cer": cer(voted),
            "engines": {name: cer(pairs) for name, pairs in sorted(by_engine.items()) if len(pairs) == len(voted)},
            "seconds": round(time.time() - started, 1)}


# MARK: - 2026-12-16 本人の頼み: 同じ版を、音の整えの形だけ変えてもう一度測る（"variants"）
# 例: 小さい声を持ち上げている版（既定）では "gain_off"（持ち上げなし）を、外した版では "gain_on" を測って並べる。
# いつもの点数（その版の entry）が出たあと、別の回に 1 回だけ（正解集の数が変わったら出し直す）。文は置かない。
VARIANT_LABELS = {"gain_off": "小さい声の持ち上げなし", "gain_on": "小さい声の持ち上げあり"}


def due_variant(home: Path, build: int, name: str, count: int) -> bool:
    """その版のいつもの点数があり、name の点数がまだ無い（か、いつもの点数と数が違う）。
    比べる数は、いつもの点数を出したときの数にそろえる（正解集が少し増えても、同じ個数どうしで比べる）"""
    entry = read_scores(home)["builds"].get(str(build))
    if not isinstance(entry, dict) or not count or not entry.get("items"):
        return False
    old = (entry.get("variants") or {}).get(name)
    return not isinstance(old, dict) or old.get("items") != min(count, int(entry["items"]))


def score_variant(home: Path, folder: Path, build: int, name: str, transcribe: Callable[[np.ndarray], list[dict]],
                  should_stop: Callable[[], bool], log: Callable[[str], None], budget: float = BUDGET) -> dict | None:
    """いつもの点数と同じ正解集を、transcribe（形を変えたもの）で測り、その版の entry["variants"][name] に書く"""
    found = items(folder)
    base = read_scores(home)["builds"].get(str(build))
    if not found or not isinstance(base, dict) or not base.get("items"):
        return None
    found = found[:int(base["items"])]  # 正解集は足すだけ（前から順）なので、いつもの点数と同じ個数どうしで比べる
    label = VARIANT_LABELS.get(name, name)
    result = _run_items(found, transcribe, should_stop, log, budget, label=f"正解集の点数（{label}）")
    if result is None:
        return None
    data = read_scores(home)
    entry = data["builds"].get(str(build))
    if not isinstance(entry, dict):
        return None
    entry.setdefault("variants", {})[name] = result
    path = Path(home) / FILE
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)
    if result["cer"] is not None:
        log(f"正解集の点数（{label}）: 版 {build} で {result['items']} 個、誤りの割合 {result['cer']:.1%}"
            f"（いつもの形 {entry['cer']:.1%}）" if isinstance(entry.get("cer"), (int, float))
            else f"正解集の点数（{label}）: 版 {build} で {result['items']} 個、誤りの割合 {result['cer']:.1%}")
    return result


def lines_for_summary(home: Path, limit: int = 5) -> list[str]:
    """summary.md の行（新しい版から）"""
    builds = read_scores(home)["builds"]
    if not builds:
        return []
    out = []
    for build in sorted(builds, key=lambda b: str(builds[b].get("at") or ""), reverse=True)[:limit]:
        entry = builds[build]
        engines = "・".join(f"{k} {v:.1%}" for k, v in (entry.get("engines") or {}).items() if isinstance(v, (int, float)))
        total = entry.get("cer")
        out.append(f"版 {build}（{str(entry.get('at') or '')[:16].replace('T', ' ')}・{entry.get('items')} 個）: "
                   f"多数決 {total:.1%}" if isinstance(total, (int, float)) else f"版 {build}: —")
        if engines:
            out[-1] += f"（{engines}）"
        for name, other in sorted((entry.get("variants") or {}).items()):
            if isinstance(other, dict) and isinstance(other.get("cer"), (int, float)):
                parts = "・".join(f"{k} {v:.1%}" for k, v in (other.get("engines") or {}).items()
                                 if isinstance(v, (int, float)))
                out.append(f"  └ {VARIANT_LABELS.get(name, name)}: 多数決 {other['cer']:.1%}" + (f"（{parts}）" if parts else ""))
    return out


# MARK: - s79 33-34・33-36（2026-12-13。docs/s79-pc.md）: 機械の正解（HOME/goldset-machine）でも、版ごとの点数を出す
# 人が直した正解集（46 個）は 5 版つづけて 38.6〜39.1% で動かず、版を上げた効き目が見えなかった。機械の正解（PLAUD と
# 合った行の音声。s26pnight.machine_gold。12/13 に 154 個）は場面の印があるので、場面ごとに分けて出す（PLAUD 由来で片寄るため）。
# - 置き場所: goldset-scores.json の "machine": {"<BUILD>": {"at","items","cer","engines","by_scene","names","seconds"}}
#   （"builds" とは別の入れ物。人の正解集の点数を書き直しても消えない）
# - 1 回の上限は BUDGET 秒。終わらなければ、済んだ分の数（文は置かない）を MACHINE_RUN に置いて、次の回に続きから。
# - 固有名詞（33-36）: 登録した言葉（words）が正解の文にあるとき、書いた文にも出たかを、多数決とモデルごとに数える。
# - Whisper の票の効き目（33-36）: 多数決の誤りの割合と、軽いモデルだけ（haas）の誤りの割合の差。決めるのは本人
#   （切り替えは config.json の "whisper_daytime": false。既定は今までどおり）。
# 止める: config.json の "goldset_machine": false

MACHINE_DIR = "goldset-machine"
MACHINE_RUN = "goldset-machine-run.json"
MACHINE_KEY = "machine"
LIGHT_ENGINES = ("haas", "reazon")
SMALL_DIFF_POINTS = 1.0     # 仮: 多数決と軽いモデルだけの差がこれより小さければ「差は小さい」と書く


def machine_items(home: Path) -> list[dict]:
    """機械の正解（index.jsonl の行のうち、音声のファイルがあるもの）。{"id","scene","audio","text"}"""
    folder = Path(home) / MACHINE_DIR
    out, seen = [], set()
    try:
        lines = (folder / "index.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(row, dict) or not row.get("id") or row["id"] in seen or not norm(str(row.get("text") or "")):
            continue
        scene = str(row.get("scene") or "other")
        candidates = [folder / str(row["file"])] if isinstance(row.get("file"), str) and row["file"] else []
        candidates.append(folder / scene / f"{row['id']}.wav")
        audio = next((p for p in candidates if p.is_file()), None)
        if audio is None:
            continue
        seen.add(row["id"])
        out.append({"id": str(row["id"]), "scene": scene, "audio": audio, "text": str(row["text"])})
    return out


def read_machine(home: Path) -> dict:
    data = read_scores(home).get(MACHINE_KEY)
    return data if isinstance(data, dict) else {}


def due_machine(home: Path, build: int, count: int) -> bool:
    if count == 0:
        return False
    entry = read_machine(home).get(str(build))
    if not isinstance(entry, dict):
        return True
    return count - int(entry.get("items") or 0) >= RESCORE_GROWTH


def due_machine_variant(home: Path, build: int, name: str, count: int) -> bool:
    """2026-12-16: その版の機械の正解の点数が出ていて、name（音の整えを変えた形）の点数がまだ無い（か、数が違う）"""
    entry = read_machine(home).get(str(build))
    if not isinstance(entry, dict) or not count or not entry.get("items"):
        return False
    old = (entry.get("variants") or {}).get(name)
    return not isinstance(old, dict) or old.get("items") != min(count, int(entry["items"]))


def machine_run_path(home: Path, variant: str | None = None) -> Path:
    return Path(home) / (MACHINE_RUN if not variant else MACHINE_RUN.replace(".json", f"-{variant}.json"))


def name_hits(reference: str, words: list[str] | None) -> list[str]:
    """正解の文に出てくる登録した言葉（2 文字以上。そろえた形で）"""
    ref = norm(reference)
    out = []
    for word in words or []:
        key = norm(str(word))
        if len(key) >= 2 and key in ref and key not in out:
            out.append(key)
    return out


def machine_row(reference: str, lines: list[dict], scene: str, words: list[str] | None = None) -> dict:
    """1 個分の数（文は残さない）: 正解の文字数・多数決の誤りの数・モデルごとの誤りの数・固有名詞の数"""
    ref = norm(reference)
    voted = norm("".join(str(line.get("text") or "") for line in lines))
    engines = sorted({name for line in lines for name in (line.get("votes") or {})})
    texts = {name: norm("".join(str((line.get("votes") or {}).get(name) or "") for line in lines)) for name in engines}
    hits = name_hits(reference, words)
    return {"scene": scene, "ref": len(ref), "vote": edit_distance(ref, voted),
            "engines": {name: edit_distance(ref, text) for name, text in texts.items()},
            "names": {"ref": len(hits), "vote": sum(1 for h in hits if h in voted),
                      "engines": {name: sum(1 for h in hits if h in text) for name, text in texts.items()}}}


def machine_entry(rows: list[dict], seconds: float = 0.0) -> dict | None:
    """済んだ分の数から、版の点数（全体・場面ごと・固有名詞）"""
    rows = [r for r in rows if isinstance(r, dict) and isinstance(r.get("ref"), int) and r["ref"] > 0]
    if not rows:
        return None

    def part(group: list[dict]) -> dict:
        total = sum(r["ref"] for r in group)
        names = sorted(set.intersection(*[set(r.get("engines") or {}) for r in group])) if group else []
        return {"items": len(group), "cer": round(sum(r["vote"] for r in group) / total, 4),
                "engines": {n: round(sum(r["engines"][n] for r in group) / total, 4) for n in names}}

    entry = part(rows)
    scenes: dict[str, list[dict]] = {}
    for row in rows:
        scenes.setdefault(str(row.get("scene") or "other"), []).append(row)
    entry["by_scene"] = {scene: part(group) for scene, group in sorted(scenes.items())}
    wanted = sum((r.get("names") or {}).get("ref") or 0 for r in rows)
    if wanted:
        common = sorted(set.intersection(*[set((r.get("names") or {}).get("engines") or {}) for r in rows]))
        entry["names"] = {"ref": wanted, "vote": round(sum((r["names"].get("vote") or 0) for r in rows) / wanted, 4),
                          "engines": {n: round(sum(r["names"]["engines"][n] for r in rows) / wanted, 4) for n in common}}
    entry["at"] = datetime.datetime.now().isoformat(timespec="seconds")
    entry["seconds"] = round(seconds, 1)
    return entry


def score_machine(home: Path, build: int, transcribe: Callable[[np.ndarray], list[dict]],
                  should_stop: Callable[[], bool], log: Callable[[str], None], words: list[str] | None = None,
                  budget: float = BUDGET, found: list[dict] | None = None, variant: str | None = None) -> dict | None:
    """機械の正解を文字にして点数を出す。終わったら goldset-scores.json の "machine" に書いて返す。
    途中で止めたら（新しい仕事・時間切れ）、済んだ分を MACHINE_RUN に置いて None（次の回に続きから）。
    2026-12-16: variant（"gain_off" など）を渡すと、その版の点数の "variants" に書く（その版の点数が無ければ測らない）。
    比べる個数は、その版の点数と同じ個数（前から順）にそろえる。続きの置き場は MACHINE_RUN とは別"""
    found = machine_items(home) if found is None else found
    label = "機械の正解の点数" + (f"（{VARIANT_LABELS.get(variant, variant)}）" if variant else "")
    if variant:
        base = read_machine(home).get(str(build))
        if not isinstance(base, dict) or not base.get("items"):
            return None
        found = found[:int(base["items"])]
    if not found:
        return None
    run_path = machine_run_path(home, variant)
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        run = {}
    if not isinstance(run, dict) or run.get("build") != build or not isinstance(run.get("rows"), dict):
        run = {"build": build, "rows": {}, "seconds": 0.0}
    rows: dict = run["rows"]
    started = time.time()

    def save() -> None:
        run["seconds"] = round(float(run.get("seconds") or 0) + time.time() - started, 1)
        part = run_path.with_name(run_path.name + ".part")
        part.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
        os.replace(part, run_path)

    for item in found:
        if item["id"] in rows:
            continue
        if should_stop() or time.time() - started > budget:
            save()
            log(f"{label}: 途中でやめました（{len(rows)}/{len(found)} 個。次の回に続きから）")
            return None
        try:
            lines = transcribe(read_wav(item["audio"]))
        except Exception as error:  # noqa: BLE001 — 1 つ読めなくても、ほかは続ける
            log(f"{label}: 1 つ文字にできませんでした（{type(error).__name__}）")
            rows[item["id"]] = {"skip": True}
            continue
        rows[item["id"]] = machine_row(item["text"], lines, item["scene"], words)
    total = float(run.get("seconds") or 0) + time.time() - started
    entry = machine_entry([rows[i["id"]] for i in found if i["id"] in rows], total)
    if entry is None:
        return None
    data = read_scores(home)
    machine = data.get(MACHINE_KEY) if isinstance(data.get(MACHINE_KEY), dict) else {}
    if variant:
        base = machine.get(str(build))
        if not isinstance(base, dict):
            return None
        entry.pop("variants", None)
        base.setdefault("variants", {})[variant] = entry
    else:
        machine[str(build)] = entry
    for old in sorted(machine, key=lambda b: str(machine[b].get("at") or ""))[:-KEEP_BUILDS]:
        machine.pop(old, None)
    data[MACHINE_KEY] = machine
    path = Path(home) / FILE
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)
    try:
        run_path.unlink()
    except OSError:
        pass
    log(f"{label}: 版 {build} で {entry['items']} 個、誤りの割合 {entry['cer']:.1%}（{entry['seconds']:.0f} 秒）")
    return entry


def vote_effect(entry: dict | None) -> dict | None:
    """33-36: Whisper の票の効き目。{"vote","light","engine","diff_points","small","names"}（測れなければ None）。
    light は軽いモデルだけ（haas、無ければ reazon）の誤りの割合。diff_points は light − vote（ポイント。大きいほど多数決が効いている）"""
    if not isinstance(entry, dict) or not isinstance(entry.get("cer"), (int, float)):
        return None
    engines = entry.get("engines") or {}
    name = next((n for n in LIGHT_ENGINES if isinstance(engines.get(n), (int, float))), None)
    if name is None:
        return None
    diff = round((engines[name] - entry["cer"]) * 100, 2)
    return {"vote": entry["cer"], "light": engines[name], "engine": name, "diff_points": diff,
            "small": abs(diff) < SMALL_DIFF_POINTS, "names": entry.get("names")}


def machine_lines_for_summary(home: Path, limit: int = 3) -> list[str]:
    """summary.md の行（新しい版から。場面ごと・固有名詞・Whisper の票の効き目）"""
    machine = read_machine(home)
    out = []
    for build in sorted(machine, key=lambda b: str(machine[b].get("at") or ""), reverse=True)[:limit]:
        entry = machine[build]
        if not isinstance(entry.get("cer"), (int, float)):
            continue
        scenes = "・".join(f"{scene} {part['items']} 個 {part['cer']:.1%}" for scene, part in (entry.get("by_scene") or {}).items()
                          if isinstance(part, dict) and isinstance(part.get("cer"), (int, float)))
        engines = "・".join(f"{k} {v:.1%}" for k, v in (entry.get("engines") or {}).items() if isinstance(v, (int, float)))
        out.append(f"機械の正解: 版 {build}（{str(entry.get('at') or '')[:16].replace('T', ' ')}・{entry.get('items')} 個）: "
                   f"多数決 {entry['cer']:.1%}" + (f"（{engines}）" if engines else "") + (f"／場面ごと: {scenes}" if scenes else ""))
        for name, other in sorted((entry.get("variants") or {}).items()):
            if isinstance(other, dict) and isinstance(other.get("cer"), (int, float)):
                parts = "・".join(f"{k} {v:.1%}" for k, v in (other.get("engines") or {}).items()
                                 if isinstance(v, (int, float)))
                sc = "・".join(f"{scene} {part['cer']:.1%}" for scene, part in (other.get("by_scene") or {}).items()
                              if isinstance(part, dict) and isinstance(part.get("cer"), (int, float)))
                out.append(f"  └ {VARIANT_LABELS.get(name, name)}（{other.get('items')} 個）: 多数決 {other['cer']:.1%}"
                           + (f"（{parts}）" if parts else "") + (f"／場面ごと: {sc}" if sc else ""))
    newest = next(iter(sorted(machine, key=lambda b: str(machine[b].get("at") or ""), reverse=True)), None)
    effect = vote_effect(machine.get(newest)) if newest is not None else None
    if effect:
        line = (f"Whisper の票の効き目（版 {newest}）: 多数決 {effect['vote']:.1%}・{effect['engine']} だけ {effect['light']:.1%}"
                f"（差 {effect['diff_points']:+.1f} ポイント" + ("・差は小さい（しきい値は仮）" if effect["small"] else "") + "）")
        names = effect.get("names")
        if isinstance(names, dict) and names.get("ref"):
            line += (f"／固有名詞 {names['ref']} 個: 多数決 {names['vote']:.0%}"
                     + "".join(f"・{k} {v:.0%}" for k, v in (names.get("engines") or {}).items()))
        out.append(line + "。昼を軽いモデルだけにするかは本人が決める（config.json の \"whisper_daytime\": false）")
    return out
