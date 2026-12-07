"""試験セット voice-v1 の行ごとに声の特徴を取る（s65。2026-12-07）。本番と同じ型（sherpa-onnx の CPU・既定は CAM++ poolfix1）。

LifeLogPC.exe の部品（_internal の sherpa_onnx・av）を借りるので Python 3.12 で動かす。numpy は使わない。
モデルは引数 1 つで差し替えられる（--model ファイル名 --tag 名前）。途中で止めても続きから取れる（音声ファイル単位）。

書き出し: testset/voice-v1/emb/<tag>/lines.f32（float32・行ごと dim 個・正規化ずみ）と meta.jsonl（1 音声 = 1 行:
{"audio": "日/名前", "rows": [[line_id, rms, 秒], ...]}）。info.json に dim・モデル。

使い方: python3.12 voice_embed.py [--budget 840] [--model 3dspeaker_..._poolfix1.onnx] [--tag campp] [--internal <exe の _internal>]
"""
import argparse, array, json, math, os, sys, time
from collections import defaultdict

ap = argparse.ArgumentParser()
ap.add_argument("--budget", type=float, default=840.0, help="秒。1 回の上限（15 分以内）")
ap.add_argument("--model", default="3dspeaker_speech_campplus_sv_en_voxceleb_16k.poolfix1.onnx")
ap.add_argument("--tag", default="campp")
ap.add_argument("--internal", default=r"C:\Users\USER\Downloads\LifeLogPC (1)\_internal")
ap.add_argument("--threads", type=int, default=4)
a = ap.parse_args()

INT = a.internal
sys.path.insert(0, INT)
os.add_dll_directory(INT)
for sub in ("sherpa_onnx\\lib", "onnxruntime\\capi", "av.libs"):
    p = os.path.join(INT, sub)
    if os.path.isdir(p):
        os.add_dll_directory(p)
import av, sherpa_onnx  # noqa: E402

HOME = os.path.join(os.environ["LOCALAPPDATA"], "LifeLogPC")
TS = os.path.join(HOME, "testset", "voice-v1")
RATE = 16000
OUT = os.path.join(TS, "emb", a.tag)
os.makedirs(OUT, exist_ok=True)

model = a.model if os.path.isabs(a.model) else os.path.join(HOME, "speaker", a.model)
ex = sherpa_onnx.SpeakerEmbeddingExtractor(
    sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=model, num_threads=a.threads, provider="cpu"))
DIM = ex.dim
json.dump({"dim": DIM, "model": os.path.basename(model)}, open(os.path.join(OUT, "info.json"), "w"))


def load(path):
    out = array.array("f")
    with av.open(path) as c:
        rs = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        frames = []
        for fr in c.decode(c.streams.audio[0]):
            frames.extend(rs.resample(fr))
        frames.extend(rs.resample(None))
        for o in frames:
            x = array.array("f")
            x.frombytes(bytes(o.planes[0])[: o.samples * 4])
            out.extend(x)
    return out


def embed(x):
    if len(x) < int(0.5 * RATE):
        return None
    s = ex.create_stream()
    s.accept_waveform(RATE, x.tolist())
    s.input_finished()
    if not ex.is_ready(s):
        return None
    v = ex.compute(s)
    n = math.sqrt(sum(t * t for t in v))
    return [t / n for t in v] if n > 0 and math.isfinite(n) else None


def rms(x):
    if not len(x):
        return 0.0
    xs = x[:: max(1, len(x) // 4000)]
    return math.sqrt(sum(t * t for t in xs) / len(xs))


idx = json.load(open(os.path.join(TS, "index.json"), encoding="utf-8"))["lines"]
by_file = defaultdict(list)
for r in idx:
    if r.get("wav"):
        by_file[r["wav"]].append(r)

# 続きから: meta.jsonl の行数と f32 の大きさを合わせる（途中で切れた分は捨てる）
meta_p, vec_p = os.path.join(OUT, "meta.jsonl"), os.path.join(OUT, "lines.f32")
done, nvec, good = set(), 0, []
if os.path.isfile(meta_p):
    for ln in open(meta_p, encoding="utf-8"):
        try:
            m = json.loads(ln)
        except ValueError:
            break
        good.append(ln)
        done.add(m["audio"])
        nvec += len(m["rows"])
    open(meta_p, "w", encoding="utf-8").writelines(good)
    with open(vec_p, "ab") as f:
        f.truncate(nvec * DIM * 4)
meta_f = open(meta_p, "a", encoding="utf-8")
vec_f = open(vec_p, "ab")
t0 = time.time(); n_files = 0; n_lines = 0; bad = 0
for wav in sorted(by_file):
    if wav in done:
        continue
    if time.time() - t0 > a.budget:
        break
    try:
        x = load(os.path.join(TS, wav))
    except Exception:  # noqa: BLE001
        bad += 1
        meta_f.write(json.dumps({"audio": wav, "rows": [], "error": True}) + "\n")
        continue
    rows = []
    buf = array.array("f")
    for r in by_file[wav]:
        lo, hi = max(0, int(r["s"] * RATE)), min(len(x), int(r["e"] * RATE))
        seg = x[lo:hi] if hi > lo else array.array("f")
        v = embed(seg)
        if v is not None:
            buf.extend(v)
            rows.append([r["line_id"], round(rms(seg), 6), round(len(seg) / RATE, 3)])
    buf.tofile(vec_f); vec_f.flush()
    meta_f.write(json.dumps({"audio": wav, "rows": rows}, ensure_ascii=False) + "\n"); meta_f.flush()
    n_files += 1; n_lines += len(rows)
    if n_files % 200 == 0:
        print(n_files, n_lines, round(time.time() - t0), flush=True)
left = sum(1 for w in by_file if w not in done) - n_files - bad
print("files", n_files, "lines", n_lines, "bad", bad, "left", left, "sec", round(time.time() - t0), flush=True)
