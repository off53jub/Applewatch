"""2026-12-05（s58）: 人ごとの声の見本・「たぶん ◯◯さん」・日をまたぐ組のしきい（s58voices.py）を確かめる。

    python pc/v58checks_voices.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさずに動かすため）

本物の HOME・母艦は使わない（一時フォルダに作りものの記録・声の特徴・帳）。名前は作りもの（見本花子・見本太郎）。
- 帳: 会った・確か・始まりと終わりあり・その日に会った人が 1 人だけ、の場面だけを使う
- 見本: 自分・短い行・音楽の近く・確かさの低い行・ほかの名前の人・自分の声に近い人物N・外れの声を落とす。少ない人は作らない
- 外して測る当たり・届かなければ出さない・「たぶん」は名前の無い人物N だけ（自分・名前のある人は触らない）
- GET /same-person: s52 の同行者を先に・重なる人物N を抜く・止める（false・guess false）と出さない
- しきい: 材料が足りなければ前の値・"thresholds": "old" と false で元の 0.65・夜の作り直しは 00:00〜05:00 に 1 日 1 回
- ログ・数に名前を出さない
"""

from __future__ import annotations

import datetime
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import s58voices as V  # noqa: E402
import voices  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text if ok or not detail else f"{text}（{detail[:300]}）")


JST = V.JST
DIM = 32
RNG = np.random.default_rng(58)
TABLE = """# 人の表

| 呼び名 | アプリ | LINE | 人物ノート | 別名 | 確度 |
|---|---|---|---|---|---|
| 見本花子 | 花子（見本） | はなこ | people/a.md | はな | 高 |
| 見本太郎 | — | たろう | people/b.md | — | 中 |
"""


def _u(v):
    return v / np.linalg.norm(v)


VOICE = {k: _u(RNG.normal(size=DIM)) for k in ("A", "B", "SELF", "TV", "X1", "X2", "X3", "X4")}


class Store:
    def __init__(self) -> None:
        self.days: dict[str, dict] = {}

    def day(self, day: str):
        return self.days.get(day)


class World:
    """一時フォルダの HOME・母艦と、日ごとの記録・声の特徴"""

    def __init__(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="v58-"))
        self.home = self.tmp / "home"
        self.base = self.tmp / "mother"
        (self.base / "state").mkdir(parents=True)
        (self.base / "state" / "people-index.md").write_text(TABLE, encoding="utf-8")
        self.store = Store()
        self.ledger: dict[str, dict] = {}
        self.vecs: dict[str, dict] = {}
        self.n = 0
        (self.home / "self-lines").mkdir(parents=True)
        (self.home / "self-lines" / "center.json").write_text(
            json.dumps({"version": 1, "made_on": "2026-12-01", "vec": [float(x) for x in VOICE["SELF"]]}), encoding="utf-8")

    def ms(self, day: str, hh: int, mm: int, ss: int = 0) -> int:
        d = datetime.date.fromisoformat(day)
        return int(datetime.datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=JST).timestamp() * 1000)

    def line(self, day: str, conv: int, t: int, voice: str, speaker: str, sid, length: float = 4.0,
             noise: float = 0.12, **extra) -> dict:
        self.n += 1
        audio = f"{day.replace('-', '')}-c{conv}.m4a"
        start = float(self.n % 500)
        vec = VOICE[voice] + noise * RNG.normal(size=DIM) / np.sqrt(DIM) * 3
        self.vecs.setdefault(day, {})[voices.seg_key(audio, start, start + length)] = vec + self.offset(day)
        row = {"audio": audio, "offset": start, "end": start + length, "time": t, "speaker": speaker, "text": "…",
               "conf": 0.9}
        if sid is not None:
            row["speakerID"] = sid
        row.update(extra)
        return row

    def offset(self, day: str):
        return np.full(DIM, 0.05) * (int(day[-2:]) % 3)

    def put(self, day: str, convs: list[list[dict]]) -> None:
        self.store.days[day] = {"conversations": [{"lines": ls} for ls in convs]}
        ds = voices.DayStore(self.home, day)
        ds.vectors = {k: v.astype(np.float32) for k, v in self.vecs.get(day, {}).items()}
        ds.save()

    def meeting(self, day: str, voice: str, labels: range, conv: int, named: str | None = None) -> None:
        """19:00〜21:00 に voice の人と 2 人で。人物N に割れている・自分・音楽の近く・短い行・外れの声も混ぜる"""
        rows = []
        t = self.ms(day, 19, 5)
        for k in range(48):
            lab = labels[k % len(labels)]
            rows.append(self.line(day, conv + k // 12, t + k * 60000, voice, f"人物{lab}", str(lab)))
        for k in range(15):
            rows.append(self.line(day, conv, t + k * 61000 + 7000, "SELF", "自分", "me"))
        rows.append(self.line(day, conv, self.ms(day, 20, 30), "TV", "人物900", "900", sound="音楽"))
        rows.append(self.line(day, conv, self.ms(day, 20, 30, 5), "TV", "人物901", "901"))   # 音楽の 5 秒あと
        rows.append(self.line(day, conv, self.ms(day, 20, 31), voice, "人物902", "902", length=1.6))  # 短い
        rows.append(self.line(day, conv, self.ms(day, 20, 32), "X1", "人物903", "903", conf=0.05))  # 確かさが低い
        for k in range(3):  # 外れの声（店の人など）
            rows.append(self.line(day, conv, self.ms(day, 20, 40 + k), "X2", "人物904", "904"))
        rows.append(self.line(day, conv, self.ms(day, 20, 45), "SELF", "人物905", "905", noise=0.05))  # 自分の声の人物N
        if named:
            rows.append(self.line(day, conv, self.ms(day, 20, 50), voice, named, "77"))
        rows.append(self.line(day, conv, self.ms(day, 22, 0), "X3", "人物906", "906"))  # 場面の外
        self.put(day, [rows])

    def plain(self, day: str, voices_: list[tuple[str, str, str | None]], conv: int = 1, each: int = 8) -> None:
        rows = []
        t = self.ms(day, 12, 0)
        for j, (voice, speaker, sid) in enumerate(voices_):
            for k in range(each):
                rows.append(self.line(day, conv + j, t + (j * each + k) * 30000, voice, speaker, sid))
        for k in range(12):
            rows.append(self.line(day, conv, t + k * 31000 + 5000, "SELF", "自分", "me"))
        self.put(day, [rows])

    def write_ledger(self) -> None:
        (self.base / "state" / "met_ledger.json").write_text(json.dumps({"version": 1, "days": self.ledger}, ensure_ascii=False),
                                                              encoding="utf-8")


def _item(person: str, start: str = "19:00", end: str = "21:00", kind: str = "会った", sure: str = "確か") -> dict:
    return {"person": person, "kind": kind, "sure": sure, "start": start, "end": end, "what": "", "where": "",
            "evidence": ""}


def make_world() -> World:
    w = World()
    for i, day in enumerate(("2026-11-20", "2026-11-22", "2026-11-24", "2026-11-26")):
        w.meeting(day, "A", range(10 + i * 10, 18 + i * 10), conv=1, named="花子" if i == 0 else None)
        w.ledger[day] = {"items": [_item("見本花子")]}
    w.meeting("2026-11-27", "B", range(300, 306), conv=1)
    w.ledger["2026-11-27"] = {"items": [_item("見本太郎")]}
    w.plain("2026-11-28", [("B", "見本太郎", "88"), ("X4", "人物400", "400")])  # 名前のある太郎
    # 誰とも会っていない日（テレビ・知らない声）
    w.plain("2026-11-21", [("TV", "人物500", "500"), ("X3", "人物501", "501"), ("X4", "人物502", "502")])
    w.ledger["2026-11-21"] = {"items": []}
    w.plain("2026-11-23", [("X1", "人物503", "503"), ("TV", "人物504", "504")])
    w.ledger["2026-11-23"] = {"items": [_item("見本花子", kind="通話・オンライン")]}
    # 使わない場面: 2 人と会った日・たぶん・終わりが無い
    w.meeting("2026-11-25", "A", range(600, 604), conv=1)
    w.ledger["2026-11-25"] = {"items": [_item("見本花子"), _item("見本太郎", start="12:00", end="13:00")]}
    w.ledger["2026-11-19"] = {"items": [_item("見本花子", sure="たぶん")]}
    w.ledger["2026-11-18"] = {"items": [_item("見本花子", end="")]}
    # 当てる日: 人物700＝花子の声・人物701＝知らない声・人物702＝自分の声・人物703＝花子の声だが花子の行と同じ区切り
    rows = []
    t = w.ms("2026-12-01", 13, 0)
    for k in range(6):
        rows.append(w.line("2026-12-01", 1, t + k * 20000, "A", "人物700", "700"))
        rows.append(w.line("2026-12-01", 2, t + k * 20000 + 5000, "X2", "人物701", "701"))
        rows.append(w.line("2026-12-01", 3, t + k * 20000 + 9000, "SELF", "人物702", "702"))
        rows.append(w.line("2026-12-01", 4, t + k * 20000 + 12000, "A", "人物703", "703"))
    rows.append(w.line("2026-12-01", 4, t + 200000, "A", "花子", "77"))
    for k in range(10):
        rows.append(w.line("2026-12-01", 5, t + 300000 + k * 10000, "SELF", "自分", "me"))
    w.put("2026-12-01", [rows])
    w.write_ledger()
    return w


TODAY = datetime.date(2026, 12, 2)
CFG = {"s58_voices": {"min_lines": 20, "min_seconds": 40.0, "min_checks": 5}}


def check_ledger() -> int:
    failed = 0
    w = make_world()
    wins = V.windows_from(V.ledger(w.base), TODAY, 90)
    days = sorted({x["day"] for x in wins})
    failed += say(days == ["2026-11-20", "2026-11-22", "2026-11-24", "2026-11-26", "2026-11-27"],
                  "帳: 会った・確か・始まりと終わりあり・その日に会った人が 1 人だけの場面だけ", str(days))
    failed += say(V.no_meet_days(V.ledger(w.base)) >= {"2026-11-21", "2026-11-23"} and "2026-11-20" not in V.no_meet_days(V.ledger(w.base)),
                  "帳: 誰とも会っていない日（通話だけの日も）")
    keys = V.name_keys("見本花子", w.base)
    failed += say({"見本花子", "花子", "はな"} <= keys, "名前: 人物の対応表の呼び名・アプリ・別名", str(keys))
    over = V.windows_from({"2026-11-30": {"items": [_item("見本花子", start="23:00", end="01:30")]}}, TODAY, 90)
    failed += say(len(over) == 1 and over[0]["end"] > over[0]["start"], "0 時をまたぐ場面はその日の終わりまで")
    return failed


def check_prints_and_guess() -> int:
    failed = 0
    w = make_world()
    days = V.Days(w.home, w.store)
    cfg = V.settings(CFG)
    win = [x for x in V.windows_from(V.ledger(w.base), TODAY, 90) if x["day"] == "2026-11-22"][0]
    d = days.get("2026-11-22")
    selfvec = V.self_raw_center(w.home, w.base, CFG, TODAY)
    idx = V.window_rows(d, win, V.name_keys("見本花子", w.base), cfg, selfvec)
    labs = {d["rows"][i]["label"] for i in idx}
    failed += say("me" not in labs and not ({"u:900", "u:901", "u:902", "u:903", "u:905", "u:906"} & labs) and "u:904" in labs,
                  "見本の行: 自分・音楽とその近く・短い行・確かさの低い行・自分の声の人物N・場面の外を落とす", str(sorted(labs)))
    c, keep = V.main_cluster(d["U"][idx], cfg)
    kept = {d["rows"][idx[i]]["label"] for i in range(len(idx)) if keep[i]}
    failed += say("u:904" not in kept and len(kept) >= 6, "見本の行: 場面の主なかたまりから遠い声（店の人など）を落とす", str(sorted(kept)))
    win20 = [x for x in V.windows_from(V.ledger(w.base), TODAY, 90) if x["day"] == "2026-11-20"][0]
    d20 = days.get("2026-11-20")
    idx20 = V.window_rows(d20, win20, V.name_keys("見本花子", w.base), cfg, selfvec)
    failed += say(any(d20["rows"][i]["label"].startswith("n:") for i in idx20),
                  "見本の行: その人自身の名前の付いた行は使う")
    idx_b = V.window_rows(d20, win20, {"見本太郎"}, cfg, selfvec)
    failed += say(not any(d20["rows"][i]["label"].startswith("n:") for i in idx_b), "見本の行: ほかの名前の付いた人の行は使わない")

    built = V.build(w.home, w.base, w.store, CFG, TODAY)
    p = built["prints"]
    failed += say("見本花子" in p and p["見本花子"]["windows"] == 4 and p["見本花子"]["usable"] and p["見本花子"]["app"] == "花子",
                  "見本: 4 場面の花子は「たぶん」に使える（記録の名前は「花子」）", json.dumps({k: {x: v[x] for x in ("windows", "usable", "app")} for k, v in p.items()}, ensure_ascii=False))
    failed += say("見本太郎" in p and not p["見本太郎"]["usable"], "見本: 1 場面だけの人は「たぶん」に使わない（比べる相手には使う）")
    m = built["match"]
    failed += say(m["use"] and m["precision"] >= 0.9 and m["right"] >= 5, "外して測る: 当たりが目安に届けば使う", json.dumps({k: m.get(k) for k in ("use", "link", "margin", "right", "wrong", "precision", "why")}, ensure_ascii=False))
    g = built["guesses"].get("2026-12-01") or []
    labels = [x for grp in g for x, _ in grp["labels"]]
    failed += say("人物700" in labels and "人物701" not in labels and "人物702" not in labels,
                  "たぶん: 花子の声の人物N に当て、知らない声・自分の声には当てない", str(labels))
    failed += say("人物703" not in labels, "たぶん: その人の名前の行と同じ区切りに出た人物N には当てない")
    all_labels = [x for rows in built["guesses"].values() for grp in rows for x, _ in grp["labels"]]
    failed += say(all(re.fullmatch(r"人物\d+", x) for x in all_labels), "たぶん: 名前の無い人物N だけ（自分・名前のある人は触らない）")
    failed += say(all(grp["app"] == "花子" for rows in built["guesses"].values() for grp in rows), "たぶん: 名前は記録の書き方")

    # 届かないときは出さない
    strict = {"s58_voices": {**CFG["s58_voices"], "min_checks": 10000}}
    b2 = V.build(w.home, w.base, w.store, strict, TODAY)
    failed += say(not b2["match"]["use"] and b2["guesses"] == {}, "当たりの数が目安に届かない晩は「たぶん」を出さない")
    b3 = V.build(w.home, w.base, w.store, {"s58_voices": {**CFG["s58_voices"], "guess": False}}, TODAY)
    failed += say(b3["guesses"] == {}, "\"guess\": false で「たぶん」を出さない")
    few = V.build(w.home, w.base, w.store, {"s58_voices": {**CFG["s58_voices"], "min_lines": 100000}}, TODAY)
    failed += say(few["prints"] == {} and few["guesses"] == {}, "行が足りない人は見本にしない")

    # 置く・出す
    V.save(w.home, built, TODAY)
    body = json.loads((V.folder(w.home) / V.GUESS_FILE).read_text(encoding="utf-8"))
    ok_shape = all(grp["id"].startswith("s29g-v") and re.fullmatch(r"[0-9A-Za-z_.:-]{1,64}", grp["id"])
                   and 2 <= len(grp["labels"]) <= 12 and grp["labels"][-1] == "花子" for grp in body["groups"])
    failed += say(bool(body["groups"]) and ok_shape, "置く: アプリの s29_groups の形（id・名前は最後・12 まで）")
    prints = json.loads((V.folder(w.home) / V.PRINTS_FILE).read_text(encoding="utf-8"))
    failed += say(prints["model"] == voices.MODEL and "見本花子" in prints["persons"], "置く: 見本は型の名前つきで HOME/s58v に")
    V.save(w.home, built, TODAY)
    prints = json.loads((V.folder(w.home) / V.PRINTS_FILE).read_text(encoding="utf-8"))
    failed += say(len(prints["history"]) == 1, "置く: 前の見本は history に残す")
    served = V.read_groups(w.home, today=TODAY)
    failed += say(bool(served) and all(set(x) == {"id", "labels", "score", "seconds", "days"} for x in served),
                  "出す: 余計な欄（近さ・日）は出さない")
    (w.home / voices.FOLDER / "2026-11-20.npz").unlink()
    again = V.build(w.home, w.base, w.store, CFG, TODAY)
    failed += say(again["prints"]["見本花子"]["windows"] == 4,
                  "見本: 声の特徴の置き場所が消えた古い場面も、前の回に置いた足し算で使い続ける")
    counts = json.dumps(V.counts_of(built), ensure_ascii=False)
    failed += say("花子" not in counts and "太郎" not in counts, "数に名前を出さない")
    return failed


def check_serve() -> int:
    failed = 0
    mine = [{"id": "s29g-v1", "labels": ["人物1", "人物2", "花子"], "score": V.SCORE, "seconds": 9.0, "days": 1}]
    groups = [{"id": "s29g-c1", "labels": ["人物2", "人物3"], "score": 2.0, "seconds": 0.0, "days": 1, "guess": "太郎",
               "source": "day_companion"},
              {"id": "s29g-a", "labels": ["人物1", "人物9"], "score": 0.7, "seconds": 3.0, "days": 2},
              {"id": "s29g-b", "labels": ["人物7", "人物8"], "score": 0.6, "seconds": 3.0, "days": 2}]
    got = V.mix(mine, groups)
    ids = [g["id"] for g in got]
    failed += say(ids[0] == "s29g-c1" and ids[1].startswith("s29g-v1-") and got[1]["labels"] == ["人物1", "花子"]
                  and "s29g-a" not in ids and "s29g-b" in ids,
                  "出す: s52 の同行者を先に・同行者に入った人物N は抜く・重なる声のかたまりは外す", str(got))

    home = Path(tempfile.mkdtemp(prefix="v58s-"))
    V._write(V.folder(home) / V.GUESS_FILE, {"groups": [{"id": "s29g-vx", "day": datetime.date.today().isoformat(),
                                                         "labels": ["人物5", "花子"], "seconds": 4.0}]})
    calls = []

    def original(body, config=None):
        calls.append(config)
        return {"available": True, "s29_groups": [{"id": "s29g-b", "labels": ["人物7", "人物8"], "score": 0.6}]}

    hold = V.wrap_hold(original, lambda: home)
    on = hold({}, {})
    failed += say([g["id"] for g in on["s29_groups"]] == ["s29g-vx", "s29g-b"], "GET /same-person に「たぶん」を混ぜる")
    off = hold({}, {"s58_voices": False})
    failed += say([g["id"] for g in off["s29_groups"]] == ["s29g-b"], "\"s58_voices\": false で出さない")
    off2 = hold({}, {"s58_voices": {"guess": False}})
    failed += say([g["id"] for g in off2["s29_groups"]] == ["s29g-b"], "\"guess\": false で出さない")
    V._write(V.folder(home) / V.GUESS_FILE, {"groups": [{"id": "s29g-vy", "day": datetime.date.today().isoformat(),
                                                         "labels": ["人物5", "花子", "太郎"], "seconds": 4.0}]})
    failed += say(V.read_groups(home) == [], "出す: 名前が 1 つでない形は出さない")
    import s24rules

    before = s24rules.hold_same_person
    try:
        V.install(lambda: home)
        V.install(lambda: home)
        failed += say(getattr(s24rules.hold_same_person, "s58v_wrapped", False)
                      and getattr(s24rules.hold_same_person, "__wrapped_once__", True), "包みは何度呼んでも 1 回だけ")
    finally:
        s24rules.hold_same_person = before
    return failed


def check_links() -> int:
    failed = 0
    saved = voices.ACROSS_LINK
    try:
        cfg = V.settings({})
        same = np.clip(RNG.normal(0.62, 0.08, 400), -1, 1)
        diff = np.clip(RNG.normal(0.20, 0.12, 4000), -1, 1)
        pairs = {"named": (np.concatenate([same, diff]), np.concatenate([np.ones(400, bool), np.zeros(4000, bool)])),
                 "ledger": (np.zeros(0), np.zeros(0, bool))}
        got = V.pick_across(pairs, cfg, None)
        failed += say(got["moved"] and V.LINK_RANGE[0] <= got["link"] <= V.LINK_RANGE[1] and got["precision"] >= 0.9,
                      "しきい: 確かな組で当たりが目安以上の値（幅の中）", json.dumps({k: got.get(k) for k in ("link", "precision", "recall")}))
        few = {"named": (np.array([0.7, 0.2]), np.array([True, False])), "ledger": (np.zeros(0), np.zeros(0, bool))}
        got = V.pick_across(few, cfg, 0.6)
        failed += say(not got["moved"] and got["link"] == 0.6, "しきい: 材料が足りない晩は前の値")
        home = Path(tempfile.mkdtemp(prefix="v58l-"))
        V._write(V.folder(home) / V.LINKS_FILE, {"across_link": 0.55})
        failed += say(V.apply_links(home, {}) == 0.55 and voices.ACROSS_LINK == 0.55, "しきい: 測った値を voices.ACROSS_LINK に当てる")
        failed += say(V.apply_links(home, {"s58_voices": {"thresholds": "old"}}) == 0.65 and voices.ACROSS_LINK == 0.65,
                      "しきい: \"thresholds\": \"old\" で元の 0.65")
        V.apply_links(home, {})
        failed += say(V.apply_links(home, {"s58_voices": False}) == 0.65, "しきい: \"s58_voices\": false で元の 0.65")
        V._write(V.folder(home) / V.LINKS_FILE, {"across_link": 0.2})
        failed += say(V.apply_links(home, {}) == V.LINK_RANGE[0], "しきい: 幅の外の値は幅の端まで")
        empty = Path(tempfile.mkdtemp(prefix="v58e-"))
        failed += say(V.apply_links(empty, {}) == V.NEW_ACROSS_LINK, "しきい: まだ測っていなければ決めた値")
    finally:
        voices.ACROSS_LINK = saved
    return failed


def check_tick() -> int:
    failed = 0
    import s24rules

    before, saved = s24rules.hold_same_person, voices.ACROSS_LINK
    try:
        w = make_world()
        logs: list[str] = []
        daily: list = []
        V.S.built_day = None
        got = V.tick(w.home, w.base, w.store, CFG, TODAY, moment=datetime.datetime(2026, 12, 2, 10, 0), log=logs.append)
        failed += say(not (V.folder(w.home) / V.PRINTS_FILE).exists() and not logs, "夜の外（10 時）は作らない（しきいを当てるだけ）", str(got))
        got = V.tick(w.home, w.base, w.store, CFG, TODAY, moment=datetime.datetime(2026, 12, 2, 1, 0), log=logs.append,
                     update_day=lambda h, d, v: daily.append((d, v)))
        failed += say((V.folder(w.home) / V.PRINTS_FILE).exists() and len(logs) == 1 and daily and daily[0][0] == "2026-12-01",
                      "夜（1 時）に 1 回作る・数を quality の昨日に", str(got))
        failed += say("花子" not in logs[0] and "太郎" not in logs[0] and "花子" not in json.dumps(daily, ensure_ascii=False),
                      "ログと quality に名前を出さない")
        V.tick(w.home, w.base, w.store, CFG, TODAY, moment=datetime.datetime(2026, 12, 2, 1, 30), log=logs.append)
        failed += say(len(logs) == 1, "同じ日に 2 回は作らない")
        V.S.built_day = None
        V.tick(w.home, w.base, w.store, CFG, TODAY, moment=datetime.datetime(2026, 12, 2, 2, 0), log=logs.append)
        failed += say(len(logs) == 1, "作り直したあと PC が起き直しても、その日の分があれば作らない")
        V.S.built_day = None
        got = V.tick(w.home, w.base, w.store, {"s58_voices": False}, datetime.date(2026, 12, 3),
                     moment=datetime.datetime(2026, 12, 3, 1, 0), log=logs.append)
        failed += say(got == "止めてある" and len(logs) == 1 and voices.ACROSS_LINK == 0.65,
                      "\"s58_voices\": false で作らない・しきいは元の 0.65")
    finally:
        s24rules.hold_same_person, voices.ACROSS_LINK = before, saved
        V.S.built_day = None
    return failed


def run_all() -> int:
    failed = 0
    for check in (check_ledger, check_prints_and_guess, check_serve, check_links, check_tick):
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が落ちた", repr(error))
    print(f"v58checks_voices: {'OK' if not failed else f'{failed} 件だめ'}")
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
