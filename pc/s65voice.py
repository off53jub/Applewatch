"""声 → 人の新しい決め方（s65。2026-12-07。影＝本番の記録を変えない・オフラインで試すだけ）。

numpy だけで動く純粋な関数。サーバ（lifelog_pc.py）からは直に import しない。
第 2 段（2026-12-08）から、夜の影（s65night.py。quality.py の夜の流れの 1 段）がこれを使い、HOME/s65voice/ にだけ書く。
本人の望み: 最初から人が分かれる／違う声を同じ人にしない（適合が先）／決めきれない声には「この人かも」の候補。

流れ（単位＝となり合うアプリの会話を JOIN_GAP_MIN 分以内・同じ機械・同じ場所でまとめたもの。まとめるのは s65night）:
1. 固まり: 長い行（既定 3 秒以上）の特徴だけでまとめる（cluster_vectors。平均つなぎ・逐次・2 段・スペクトル）
2. 短い行: 固まりを作らせない。近い固まりと近さを「候補」として付けるだけ（attach_short）。
   前後の長い行が同じ固まりで、間が短いときだけ同じ固まりに入れてよい（neighbor_gap。既定は切る＝0）
3. 固まり → 人: 登録の声（人ごとの平均・機械別）と比べ、1 位が十分近く（accept）・2 位と差がある（margin）ときだけ決める。
   1 つの会話で 1 人は 1 つの固まりまで（近い順に）。決めない固まりは「この会話の人 A・B…」のまま上位 3 人と近さを付ける
4. 本人も同じ扱い（声の大きさは使わない）。本人の登録も機械別
5. 日の中で、人を決めない固まりどうしを厳しめに結ぶ（link_day。同じ単位の 2 つは結ばない）。札は "<日>~A" のように日の札になる

書き出し（行ごと）: {line_id, cluster, decided, person, cands:[{person, score}×3まで], near?:{cluster, score}}
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

LONG = 3.0          # 固まりを作ってよい行の長さ（秒）
TH_AVG = 0.45       # 平均つなぎの切り（cos 距離。調整用の半分で決めた。0.5 だと再現が上がり、違う人の混ざりも増える）
ACCEPT = 0.6        # 固まり → 人: 1 位の近さ（cos）の下限（調整用の 1 日抜きで決めた）
SELF_ACCEPT = 0.7   # 本人のときの下限（本人は声の出方の幅が広く、ほかの人と混ざりやすいので高め）
MARGIN = 0.05       # 1 位と 2 位の差の下限
NEIGHBOR_GAP = 0.0  # 短い行を前後の固まりに入れてよい間（秒）。0 は入れない
PROTO_MAX = 300     # 小分け（prototypes）に使う行の上限
MIN_ENROLL = 3      # 人の登録に要る行の数（機械ごと。足りなければ機械をまたいだ平均）
# s65 第 2 段（2026-12-08）。値は調整用の 1 日抜きで選んだ（docs/s65-voice.md の 5 節）
JOIN_GAP_MIN = 5.0                 # となり合うアプリの会話を 1 つの単位にまとめる間（分）。同じ機械・同じ場所のときだけ
SHORT_ACCEPT: float | None = None  # 短い行を固まりに入れる 1 位の近さの下限（None＝入れない。入れた行の 12〜15% が外れで採らなかった）
SHORT_MARGIN = 0.15                # そのときの 1 位と 2 位の差の下限
SHORT_MIN = 0.0                    # そのときの行の長さの下限（秒）
DAY_LINK: float | None = 0.4       # 日の中で、決めない固まりどうしを結ぶ cos 距離の切り（None＝結ばない）


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, 1e-9)


# ---------- 1. まとめ方 ----------

def average_linkage(X: np.ndarray, th: float) -> np.ndarray:
    """平均つなぎ（cos 距離が th 未満の間つなぐ）。X は正規化ずみ。返り値は 0.. の番号"""
    n = len(X)
    if n == 0:
        return np.zeros(0, int)
    if n == 1:
        return np.zeros(1, int)
    D = 1.0 - X @ X.T
    np.fill_diagonal(D, np.inf)
    size = np.ones(n)
    alive = np.ones(n, bool)
    member = list(range(n))
    owner = np.arange(n)
    while True:
        sub = np.where(alive[:, None] & alive[None, :], D, np.inf)
        k = int(np.argmin(sub))
        i, j = divmod(k, n)
        if not np.isfinite(sub[i, j]) or sub[i, j] >= th:
            break
        # j を i へ（Lance–Williams の平均）
        D[i, :] = (size[i] * D[i, :] + size[j] * D[j, :]) / (size[i] + size[j])
        D[:, i] = D[i, :]
        D[i, i] = np.inf
        size[i] += size[j]
        alive[j] = False
        D[j, :] = np.inf
        D[:, j] = np.inf
        owner[owner == j] = i
    _, lab = np.unique(owner, return_inverse=True)
    del member
    return lab


def sequential(X: np.ndarray, th: float) -> np.ndarray:
    """しきい値つき逐次: 時間順に、いちばん近い固まりの平均が 1-th より近ければ入れる、でなければ新しく"""
    cents, cnt, lab = [], [], []
    for x in X:
        if cents:
            s = np.array([c @ x for c in _unit(np.array(cents))])
            j = int(np.argmax(s))
            if s[j] >= 1.0 - th:
                cents[j] = cents[j] + x
                cnt[j] += 1
                lab.append(j)
                continue
        cents.append(x.copy())
        cnt.append(1)
        lab.append(len(cents) - 1)
    return np.array(lab, int)


def two_stage(X: np.ndarray, th: float, th2: float | None = None) -> np.ndarray:
    """2 段: きびしい平均つなぎ（th×0.8）で小さく作り、固まりの平均どうしが th2 より近ければまとめる"""
    lab = average_linkage(X, th * 0.8)
    th2 = th if th2 is None else th2
    while True:
        ids = np.unique(lab)
        if len(ids) < 2:
            return lab
        C = _unit(np.stack([X[lab == k].mean(0) for k in ids]))
        S = C @ C.T
        np.fill_diagonal(S, -1)
        i, j = divmod(int(np.argmax(S)), len(ids))
        if 1.0 - S[i, j] >= th2:
            return np.unique(lab, return_inverse=True)[1]
        lab[lab == ids[j]] = ids[i]


def spectral(X: np.ndarray, th: float, max_k: int = 8, seed: int = 0) -> np.ndarray:
    """スペクトル: 近さの行列（上位 p 割だけ残す）→ 固有値の差で人数 → k-means。th は使わず、人数の上限だけ"""
    n = len(X)
    if n < 3:
        return average_linkage(X, th)
    A = np.clip(X @ X.T, 0, 1)
    keep = max(2, int(0.3 * n))
    for i in range(n):  # 行ごとに上位だけ残す
        cut = np.sort(A[i])[-keep]
        A[i, A[i] < cut] = 0
    A = (A + A.T) / 2
    d = A.sum(1)
    L = np.diag(d) - A
    w, v = np.linalg.eigh(L)
    gaps = np.diff(w[: min(max_k, n - 1) + 1])
    k = int(np.argmax(gaps)) + 1
    if k <= 1:
        return np.zeros(n, int)
    E = _unit(v[:, :k])
    rng = np.random.default_rng(seed)
    C = E[rng.choice(n, k, replace=False)]
    for _ in range(30):
        lab = np.argmax(E @ C.T, 1)
        C = _unit(np.stack([E[lab == j].mean(0) if (lab == j).any() else C[j] for j in range(k)]))
    return np.unique(lab, return_inverse=True)[1]


METHODS = {"avg": average_linkage, "seq": sequential, "two": two_stage, "spec": spectral}


def cluster_vectors(X: np.ndarray, method: str = "avg", th: float = TH_AVG) -> np.ndarray:
    return METHODS[method](_unit(np.asarray(X, np.float32)), th)


# ---------- 2. 短い行 ----------

def attach_short(t: np.ndarray, dur: np.ndarray, lab: np.ndarray, X: np.ndarray, long_mask: np.ndarray,
                 neighbor_gap: float = NEIGHBOR_GAP, has: np.ndarray | None = None,
                 short_accept: float | None = SHORT_ACCEPT, short_margin: float = SHORT_MARGIN,
                 short_min: float = SHORT_MIN) -> tuple[np.ndarray, list[dict | None]]:
    """短い行: 近い固まり（平均との cos）を near に。前後の長い行が同じ固まりで、どちらの間も neighbor_gap 秒以下なら
    その固まりに入れる（0 なら入れない）。
    s65 第 2 段: short_accept があれば、固まりが 2 つ以上あり、1 位の近さが short_accept 以上・2 位との差が short_margin 以上の
    短い行（short_min 秒以上）だけ、その固まりに入れる（near に "short": True）。
    返り値: 行ごとの固まり（-1＝札なし）と near"""
    n = len(t)
    full = np.full(n, -1)
    full[long_mask] = lab
    ids = np.unique(lab) if len(lab) else np.zeros(0, int)
    C = _unit(np.stack([X[long_mask][lab == k].mean(0) for k in ids])) if len(ids) else None
    order = np.argsort(t)
    pos = {int(i): p for p, i in enumerate(order)}
    near: list[dict | None] = [None] * n
    out = full.copy()
    for i in np.where(~long_mask)[0]:
        if C is not None and (has is None or has[i]):
            s = C @ X[i]
            j = int(np.argmax(s))
            near[i] = {"cluster": int(ids[j]), "score": round(float(s[j]), 3)}
            if short_accept is not None and len(ids) >= 2 and dur[i] >= short_min:
                s2 = float(np.partition(s, -2)[-2])
                if s[j] >= short_accept and s[j] - s2 >= short_margin:
                    out[i] = int(ids[j])
                    near[i]["short"] = True
                    continue
        if neighbor_gap <= 0:
            continue
        p = pos[int(i)]
        prev = next((int(order[q]) for q in range(p - 1, -1, -1) if long_mask[order[q]]), None)
        nxt = next((int(order[q]) for q in range(p + 1, n) if long_mask[order[q]]), None)
        if prev is None or nxt is None or full[prev] != full[nxt]:
            continue
        if t[i] - (t[prev] + dur[prev]) <= neighbor_gap and t[nxt] - (t[i] + dur[i]) <= neighbor_gap:
            out[i] = full[prev]
    return out, near


# ---------- 3. 登録の声と、固まり → 人 ----------

def prototypes(vs: np.ndarray, k: int, th: float = 0.5, min_size: int = 5) -> np.ndarray:
    """1 人の行を平均つなぎで小分けにし、大きい k 個の平均（声の出方が場面で違う人向け。本人に使う）。(k, dim)"""
    vs = _unit(np.asarray(vs, np.float32))
    if k <= 1 or len(vs) < 2 * min_size:
        return _unit(vs.mean(0))[None]
    if len(vs) > PROTO_MAX:  # 平均つなぎは行の数の 3 乗で重いので、等間隔に間引いてから小分けにする（夜の 14 日ぶんの本人など）
        vs = vs[np.linspace(0, len(vs) - 1, PROTO_MAX).astype(int)]
    lab = average_linkage(vs, th)
    ids, cnt = np.unique(lab, return_counts=True)
    big = [ids[j] for j in np.argsort(-cnt)[:k] if cnt[j] >= min_size]
    return _unit(np.stack([vs[lab == j].mean(0) for j in big])) if big else _unit(vs.mean(0))[None]


def enroll(vecs: np.ndarray, persons: list[str], devs: list[str], min_n: int = MIN_ENROLL,
           protos: dict[str, int] | None = None) -> dict:
    """人ごとの登録（機械別と全体）。{"any": {人: (k, dim)}, "watch": {...}, "phone": {...}}。
    protos: 人 → 小分けの数（既定 1＝平均ひとつ）。本人は 2 にすると調整用で少し良かった（AUC 0.74→0.78）"""
    acc: dict = defaultdict(lambda: defaultdict(list))
    for v, p, d in zip(vecs, persons, devs):
        acc["any"][p].append(v)
        acc[d][p].append(v)
    protos = protos or {}
    out = {}
    for d, m in acc.items():
        out[d] = {p: prototypes(np.stack(vs), protos.get(p, 1)) for p, vs in m.items() if len(vs) >= min_n}
    return out


def core_index(V: np.ndarray, keep: float, min_n: int = 5) -> np.ndarray:
    """1 人の行のうち「互いに近い芯」の番号: 平均に近い順に keep の割合だけ残す（残した分で平均を取り直して 2 回）。
    アプリの札から登録を作るとき、札の混ざりを減らすため（s65 第 2 段）"""
    V = _unit(np.asarray(V, np.float32))
    idx = np.arange(len(V))
    if keep >= 1.0 or len(V) < min_n:
        return idx
    for _ in range(2):
        c = _unit(V[idx].mean(0))
        k = max(3, int(round(len(V) * keep)))
        idx = np.argsort(-(V @ c))[:k]
    return np.sort(idx)


def score_people(c: np.ndarray, book: dict, dev: str | None) -> list[tuple[str, float]]:
    """固まりの平均 c と各人の近さ（機械の登録があればそれ、無ければ全体。小分けがあればいちばん近いもの）。近い順"""
    people = set(book.get("any", {}))
    res = []
    for p in people:
        ref = (book.get(dev) or {}).get(p) if dev else None
        if ref is None:
            ref = book["any"][p]
        res.append((p, float(np.max(np.atleast_2d(ref) @ c))))
    return sorted(res, key=lambda x: -x[1])


def name_clusters(cents: dict[int, np.ndarray], devs: dict[int, str | None], book: dict,
                  accept: float = ACCEPT, margin: float = MARGIN, unique: bool = True,
                  self_accept: float | None = None) -> dict[int, dict]:
    """固まり → {person|None, cands}。1 位が accept 以上・2 位との差が margin 以上のときだけ決める。
    unique: 1 つの会話で 1 人は 1 つの固まりまで（近い固まりから）"""
    scored = {k: score_people(c, book, devs.get(k)) for k, c in cents.items()}
    out = {k: {"person": None, "cands": [{"person": p, "score": round(s, 3)} for p, s in sc[:3]]}
           for k, sc in scored.items()}
    want = []
    for k, sc in scored.items():
        if not sc:
            continue
        p, s1 = sc[0]
        s2 = sc[1][1] if len(sc) > 1 else -1.0
        need = self_accept if (p == "me" and self_accept is not None) else accept
        if s1 >= need and s1 - s2 >= margin:
            want.append((s1, k, p))
    taken = set()
    for s1, k, p in sorted(want, reverse=True):
        if unique and p in taken:
            continue
        taken.add(p)
        out[k]["person"] = p
    return out


# ---------- 4. 会話 1 つをまるごと ----------

def label_conversation(items: list[dict], book: dict, method: str = "avg", th: float = TH_AVG,
                       long_s: float = LONG, accept: float = ACCEPT, margin: float = MARGIN,
                       neighbor_gap: float = NEIGHBOR_GAP, unique: bool = True, self_accept: float | None = SELF_ACCEPT,
                       tag: str = "", short_accept: float | None = None, short_margin: float | None = None,
                       short_min: float | None = None, cents_out: dict | None = None) -> list[dict]:
    """items: [{line_id, t(会話の中の秒), dur, dev, v(正規化ずみ or None)}] → 行ごとの札。
    short_*: None なら既定（SHORT_ACCEPT・SHORT_MARGIN・SHORT_MIN）。cents_out があれば、札 → {v, n, dev, person} を入れる
    （日の中で結ぶ link_day に渡す）"""
    if not items:
        return []
    short_accept = SHORT_ACCEPT if short_accept is None else (None if short_accept < 0 else short_accept)
    short_margin = SHORT_MARGIN if short_margin is None else short_margin
    short_min = SHORT_MIN if short_min is None else short_min
    has = np.array([it["v"] is not None for it in items])
    X = np.stack([it["v"] if it["v"] is not None else np.zeros_like(next(i["v"] for i in items if i["v"] is not None))
                  for it in items]) if has.any() else None
    t = np.array([it["t"] for it in items], float)
    dur = np.array([it["dur"] for it in items], float)
    long_mask = has & (dur >= long_s)
    lab = cluster_vectors(X[long_mask], method, th) if long_mask.any() else np.zeros(0, int)
    full, near = attach_short(t, dur, lab, X, long_mask, neighbor_gap, has, short_accept, short_margin, short_min) \
        if X is not None else (np.full(len(items), -1), [None] * len(items))
    cents, devs, sizes = {}, {}, {}
    for k in np.unique(lab):
        m = long_mask.copy()
        m[long_mask] = lab == k
        cents[int(k)] = _unit(X[m].mean(0))
        sizes[int(k)] = int(m.sum())
        ds = [items[i]["dev"] for i in np.where(m)[0]]
        devs[int(k)] = max(set(ds), key=ds.count)
    named = name_clusters(cents, devs, book, accept, margin, unique, self_accept) if book.get("any") else \
        {k: {"person": None, "cands": []} for k in cents}

    def name_of(k: int) -> str:
        return named[k]["person"] or f"{tag}#{chr(65 + k) if k < 26 else k}"

    if cents_out is not None:
        for k, c in cents.items():
            cents_out[name_of(k)] = {"v": c, "n": sizes[k], "dev": devs[k], "person": named[k]["person"], "unit": tag}
    out = []
    for i, it in enumerate(items):
        k = int(full[i])
        row = {"line_id": it["line_id"], "cluster": None, "decided": False, "person": None, "cands": []}
        if k >= 0:
            nk = named[k]
            row["cluster"] = name_of(k)
            row["decided"] = nk["person"] is not None
            row["person"] = nk["person"]
            row["cands"] = nk["cands"]
            if near[i] is not None and near[i].get("short"):
                row["short"] = True
        else:
            if near[i] is not None:
                row["near"] = {"cluster": name_of(near[i]["cluster"]), "score": near[i]["score"]}
            if it["v"] is not None and book.get("any"):
                row["cands"] = [{"person": p, "score": round(s, 3)} for p, s in score_people(it["v"], book, it["dev"])[:3]]
        out.append(row)
    return out


# ---------- 5. 日の中で、決めない固まりどうしを結ぶ（s65 第 2 段） ----------

def link_day(cents: dict[str, dict], th: float | None = DAY_LINK, prefix: str = "") -> dict[str, str]:
    """cents: 札 → {v, unit, person}（同じ日の、いくつもの単位の固まり）。人を決めていない固まりどうしを、
    平均つなぎ（cos 距離 th 未満）で結ぶ。同じ単位の 2 つは結ばない（単位の中でもう別と分けたので）。
    返り値: 結んだ札 → 日の札（"<prefix>~A" など。2 つ以上の固まりが入った組だけ）"""
    if th is None:
        return {}
    keys = [k for k, c in cents.items() if c.get("person") is None]
    n = len(keys)
    if n < 2:
        return {}
    V = _unit(np.stack([np.asarray(cents[k]["v"], np.float32) for k in keys]))
    S = V @ V.T
    sums = S.astype(np.float64).copy()
    cnt = np.ones(n)
    alive = np.ones(n, bool)
    unit = np.array([str(cents[k].get("unit")) for k in keys])
    blocked = unit[:, None] == unit[None, :]  # 同じ単位をふくむ組どうしは結ばない
    members = [[i] for i in range(n)]
    upper = np.triu(np.ones((n, n), bool), 1)
    while True:
        avg = sums / np.outer(cnt, cnt)
        bad = ~upper | ~alive[:, None] | ~alive[None, :] | blocked
        avg = np.where(bad, -np.inf, avg)
        k = int(np.argmax(avg))
        i, j = divmod(k, n)
        if not np.isfinite(avg[i, j]) or 1.0 - avg[i, j] >= th:
            break
        sums[i, :] += sums[j, :]
        sums[:, i] += sums[:, j]
        cnt[i] += cnt[j]
        alive[j] = False
        blocked[i, :] |= blocked[j, :]
        blocked[:, i] |= blocked[:, j]
        members[i] += members[j]
        members[j] = []
    out, g = {}, 0
    for grp in members:
        if len(grp) < 2:
            continue
        name = f"{prefix}~{chr(65 + g) if g < 26 else g}"
        g += 1
        for m in grp:
            out[keys[m]] = name
    return out
