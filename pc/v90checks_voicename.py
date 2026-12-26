"""名前の無い声に、声の近さで「たぶん〇〇さん」を添えられるか（voicename.py・lifelog_mcp.py・askwide.py・knowme.py。2026-12-26）

    python pc/v90checks_voicename.py       （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の記録・本物の母艦・本物の声には触れない（一時フォルダ・作り物の声の特徴と文と名前）。
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import askwide  # noqa: E402
import forget  # noqa: E402
import knowme  # noqa: E402
import lifelog_mcp  # noqa: E402
import records  # noqa: E402
import voicename  # noqa: E402
import voices  # noqa: E402
from v6checks import say  # noqa: E402

TODAY = datetime.date(2026, 12, 26)
DAYS = [(TODAY - datetime.timedelta(days=i)).isoformat() for i in range(12)]
DIM = 24
RNG = np.random.default_rng(9)
WHO = {"own": 0, "sakura": 1, "umeda": 2, "kiku": 3, "other": 4}
NAMES = {"sakura": ("11", "見本さくら"), "umeda": ("12", "見本うめだ"), "kiku": ("13", "見本きく")}


def voice(who: str) -> np.ndarray:
    """作り物の声: 部屋の癖（どの声にも同じ向き）＋その人の向き＋少しの揺れ"""
    v = RNG.normal(0, 0.08, DIM)
    v[DIM - 1] += 1.5
    v[WHO[who]] += 1.0
    return v.astype(np.float32)


def at(day: str, second: float) -> int:
    return int((datetime.datetime.fromisoformat(f"{day}T10:00:00").timestamp() + second) * 1000)


class Store:
    def __init__(self, home: Path) -> None:
        self.home = home

    def day(self, day: str) -> dict | None:
        path = self.home / "records" / f"{day}.json"
        return records.parse_record(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else None


def write_day(home: Path, day: str, talks: list[dict], measured: Path | None = None, model: str | None = None) -> None:
    """talks: {"work": 職場か, "said": [(本当の声, 話し手の番号, 話し手の名前, 行の数)]}。measured を渡すと、声の特徴をそこ（母艦の控えの形）に置く"""
    conversations, work, vectors = [], [], voices.Vectors()
    for t, talk in enumerate(talks):
        lines, begin = [], t * 3000
        for who, ident, name, count in talk["said"]:
            for i in range(count):
                n = len(lines)
                line = {"time": records.iso_ms(at(day, begin + n * 10)), "text": f"見本の文{t}の{n}", "audio": f"{day}-{t}-{n}.m4a",
                        "offset": 1.0, "end": 4.0, "speaker": name, "speakerID": ident}
                lines.append(line)
                vectors[voices.seg_key(line["audio"], 1.0, 4.0)] = voice(who)
        start = records.iso_ms(at(day, begin))
        conversations.append({"start": start, "end": records.iso_ms(at(day, begin + 2900)), "title": f"見本{t}", "points": [],
                              "lines": lines})
        if talk["work"]:
            work.append(start)
    (home / "records").mkdir(parents=True, exist_ok=True)
    (home / "records" / f"{day}.json").write_text(json.dumps({"conversations": conversations, "work": work}, ensure_ascii=False),
                                                  encoding="utf-8")
    if measured is not None:
        measured.mkdir(parents=True, exist_ok=True)
        keys = sorted(vectors)
        np.savez(measured / f"{day}.npz", keys=np.array(keys), vecs=np.stack([vectors[k] for k in keys]).astype(np.float16),
                 model=np.array(model or voices.MODEL))
        return
    ds = voices.DayStore(home, day)
    ds.vectors = vectors
    ds.save()


def said(who: str, count: int = 12, number: str | None = None) -> tuple:
    """番号を渡すと名前の無い声・渡さなければ名前のある声"""
    if who == "own" and number is None:
        return ("own", "me", "自分", count)
    if number is not None:
        return (who, number, f"人物{number}", count)
    return (who, *NAMES[who], count)


def run_all() -> int:
    failed = 0
    logs: list[str] = []
    with tempfile.TemporaryDirectory() as folder:
        home, mother, spare = Path(folder) / "LifeLogPC", Path(folder) / "mother", Path(folder) / "spare"
        store, conf = Store(home), {"voice_names": {"spare": str(spare)}}
        find = lambda day, config=None: voicename.names(home, day, config or conf)  # noqa: E731
        go = lambda config=None: voicename.run(home, store, config or conf, logs.append, True, TODAY)  # noqa: E731

        # 見本の日: さくら・うめだは休みの日の人、きくは職場の人。きょう: 4 人とも番号だけ
        write_day(home, DAYS[8], [{"work": False, "said": [said("own"), said("sakura"), said("umeda")]}])
        write_day(home, DAYS[7], [{"work": True, "said": [said("own", 20), said("kiku", 20)]}])
        write_day(home, DAYS[0], [{"work": False, "said": [said("own"), said("sakura", 9, "501"), said("other", 9, "502"),
                                                          said("own", 9, "503"), said("kiku", 9, "504"), said("umeda", 4, "505")]},
                                  {"work": True, "said": [said("own"), said("kiku", 9, "506")]}])
        before = {p.name: p.read_bytes() for p in (home / "records").glob("*.json")}
        failed += say(voicename.run(home, store, conf, logs.append, False, TODAY) == {"skipped": "not heavy time"}, "重い所の時間でなければ何もしない")
        got = go()
        found = find(DAYS[0])
        failed += say((found.get("501") or {}).get("name") == "見本さくら" and found["501"]["near"] >= 0.55 and found["501"]["lines"] == 9,
                      "ほかの日の見本に近い声に「たぶん」の名前が付く")
        failed += say("502" not in found, "だれの見本にも近くない声には付けない")
        failed += say("503" not in found, "本人の声が番号だけになっていても、ほかの人の名前は付けない")
        failed += say("504" not in found and (found.get("506") or {}).get("name") == "見本きく", "職場でだけ会う人を、職場でない会話の声に当てない")
        failed += say("505" not in found, "行の少ない声（5 区間未満）には付けない")
        failed += say({p.name: p.read_bytes() for p in (home / "records").glob("*.json")} == before, "記録のファイルは 1 文字も変えない")
        failed += say(got["voices"] == 2 and go() == {"days": 0, "changed": 0, "voices": 0, "lines": 0}, "材料が同じなら作り直さない")
        failed += say(logs and all("見本" not in t for t in logs), "記録（log.txt）は数だけ（名前は書かない）")

        # 読む側
        tools = lifelog_mcp.Tools(home, None, {"lifelog_home": str(mother), **conf})
        hit = tools.conversations_with({"name": "見本さくら"})
        failed += say([(c["day"], c["their_lines"], c.get("maybe_lines"), c["matched"]) for c in hit["conversations"]]
                      == [(DAYS[0], 0, 9, ["見本さくら"]), (DAYS[8], 12, None, ["見本さくら"])],
                      "人で探すと「たぶん」の会話も出て、確かな行の数と分けて数える")
        failed += say(hit["conversations"][0]["maybe_people"] == ["見本さくら"] and "見本さくら" not in hit["conversations"][0]["people"]
                      and "maybe_people" not in hit["conversations"][1], "一覧では people と分けて maybe_people に出す")
        opened = tools.get_conversation({"id": hit["conversations"][0]["id"]})["conversation"]["lines"]
        line = next(x for x in opened if x["speaker"] == "人物501")
        failed += say(line["speaker_maybe"] == "見本さくら" and all("speaker_maybe" not in x for x in opened if x["speaker"] in ("自分", "人物502")),
                      "会話を開くと、番号はそのままで speaker_maybe が添う")
        failed += say([(x["day"], x.get("speaker_maybe")) for x in tools.search_text({"query": "見本さくら 見本の文0の15"})["hits"]]
                      == [(DAYS[0], "見本さくら"), (DAYS[8], None)], "言葉で探すときも、たぶんの名前で当たる")
        failed += say("speaker_maybe" in lifelog_mcp.INSTRUCTIONS and all(
            "maybe" in t["description"] for t in lifelog_mcp.TOOLS if t["name"] in ("conversations_with", "get_conversation")),
            "道具の説明に「たぶん」の読み方がある")
        stopped = {"lifelog_home": str(mother), "voice_names": {"enabled": False}}
        failed += say(lifelog_mcp.Tools(home, None, stopped).conversations_with({"name": "見本さくら"})["count"] == 1
                      and voicename.run(home, store, stopped, logs.append, True, TODAY) == {"skipped": "stopped"},
                      "\"voice_names\": {\"enabled\": false} で、一覧があっても添えない")

        # 声の特徴が 30 日で消えても、見本は残る。本人が直したら、残した見本も直る
        (voices.folder(home) / f"{DAYS[8]}.npz").unlink()
        (home / voicename.FOLDER / f"{DAYS[0]}.json").unlink()
        go({"voice_names": {"spare": str(spare), "min_ref_clips": 9}})
        failed += say((find(DAYS[0]).get("501") or {}).get("name") == "見本さくら", "声の特徴が消えた日の見本も、帳に残っていて使える")
        body = (home / "records" / f"{DAYS[8]}.json").read_text(encoding="utf-8")
        (home / "records" / f"{DAYS[8]}.json").write_text(body.replace("見本さくら", "見本さくらこ"), encoding="utf-8")
        go()
        failed += say(find(DAYS[0])["501"]["name"] == "見本さくらこ", "本人が名前を直すと、残した見本の名前も直る")
        (home / "records" / f"{DAYS[8]}.json").write_text(body.replace("見本さくら", "人物900").replace('"speakerID": "11"', '"speakerID": "900"'),
                                                          encoding="utf-8")
        go()
        failed += say("501" not in find(DAYS[0]), "本人がその名前を外したら、残した見本も使わない")
        (home / "records" / f"{DAYS[8]}.json").write_text(body, encoding="utf-8")
        write_day(home, DAYS[8], [{"work": False, "said": [said("own"), said("sakura"), said("umeda")]}])
        go()
        (voices.folder(home) / f"{DAYS[8]}.npz").unlink()
        some = json.loads(body)
        for line in [x for x in some["conversations"][0]["lines"] if x["speakerID"] == "11"][:3]:
            line.update(speaker="人物901", speakerID="901")
        (home / "records" / f"{DAYS[8]}.json").write_text(json.dumps(some, ensure_ascii=False), encoding="utf-8")
        go()
        failed += say("501" not in find(DAYS[0]) and "n:12" in voicename.read_book(home)[DAYS[8]]["rows"],
                      "声の特徴が消えた日で、その人の行の一部が別の人になったら、混ざった見本は使わない（ほかの人の見本は残る）")
        write_day(home, DAYS[8], [{"work": False, "said": [said("own"), said("sakura"), said("umeda")]}])
        go()

        # 声の型の名前が一時的に違っても・声の置き場が読めなくても、前の帳と一覧は消えない
        kept = {p.name: p.read_bytes() for p in (home / voicename.FOLDER).iterdir()}
        model, voices.MODEL = voices.MODEL, "別の型.onnx"
        try:
            other = go()
        finally:
            voices.MODEL = model
        failed += say(other == {"skipped": "no voices"} and {p.name: p.read_bytes() for p in (home / voicename.FOLDER).iterdir()} == kept
                      and "501" in find(DAYS[0]), "声の型の名前が違うあいだは何も書かない（前の帳と一覧はそのまま）")
        path = voices.folder(home) / f"{DAYS[8]}.npz"
        good = path.read_bytes()
        path.write_bytes(b"PK\x03\x04 broken")
        go()
        failed += say(voicename.read_book(home)[DAYS[8]]["rows"].keys() >= {"n:11", "n:12"}, "声の置き場が壊れて読めない日は、前の見本のまま")
        path.write_bytes(good)
        go()

        # 「時間を選んで消す」: 長く残す見本からも外れる
        real = records.RecordStore(home, logs.append)
        path.unlink()
        go()
        start = at(DAYS[8], 0)
        done = forget.forget(real, DAYS[8], start, start + 125 * 1000)       # 自分の 12 行と、さくらの 1 行目まで
        failed += say(done["removed_lines"] == 13 and DAYS[8] not in voicename.read_book(home)
                      and not (home / voicename.FOLDER / f"{DAYS[8]}.json").exists(), "時間を選んで消すと、その日の声の見本と一覧も消える")
        go()
        failed += say(DAYS[8] not in voicename.read_book(home) and "501" not in find(DAYS[0]), "声の特徴が無い日なら、そのあとも見本は戻らない")
        write_day(home, DAYS[8], [{"work": False, "said": [said("own"), said("sakura"), said("umeda")]}])
        go()
        failed += say("501" in find(DAYS[0]), "声の特徴がまた測られたら、見本に戻る")

        # 同じ日の見本だけでは付けない
        write_day(home, DAYS[8], [{"work": False, "said": [said("own"), said("umeda")]}])
        write_day(home, DAYS[1], [{"work": False, "said": [said("own"), said("sakura"), said("sakura", 9, "601")]}])
        write_day(home, DAYS[0], [{"work": False, "said": [said("own"), said("other", 12, "502")]}])
        go()
        failed += say("601" not in find(DAYS[1]), "その日にしか見本が無い人は、その日の声に当てない")

        # 母艦の控え: 型が同じなら使い、違えば使わない
        write_day(home, DAYS[10], [{"work": False, "said": [said("own"), said("sakura")]}], spare, "別の型")
        go()
        failed += say("601" not in find(DAYS[1]), "型の違う控えは使わない")
        write_day(home, DAYS[10], [{"work": False, "said": [said("own"), said("sakura")]}], spare)
        go()
        failed += say((find(DAYS[1]).get("601") or {}).get("name") == "見本さくら", "声の特徴が無い日は、母艦の控えから見本を作る")

        # 本人が名前を付けた行には添えない・テレビの声には添えない
        parsed = {"conversations": [{"lines": [{"speaker": "見本うめだ", "speakerID": "12"}, {"speaker": "人物601", "speakerID": "601"},
                                               {"speaker": "人物601", "speakerID": "601", "media": "tv"}]}]}
        failed += say(voicename.apply(parsed, find(DAYS[1])) == 1 and [x.get("speaker_maybe") for x in parsed["conversations"][0]["lines"]]
                      == [None, "見本さくら", None], "名前のある行・テレビの声には添えない")

        # 歯止め: 名前のある声を隠して当て直し、当たりが悪ければ、一覧を空にする
        for i in range(2, 7):     # 名前が日ごとに入れ替わっている（見本が信用できない）
            swap = ("umeda", *NAMES["sakura"], 12) if i % 2 else said("sakura")
            write_day(home, DAYS[i], [{"work": False, "said": [said("own"), swap]}])
        tight = {"voice_names": {"spare": str(spare), "proof_need": 3, "min_near": 0.1, "min_gap": 0.0, "proof_min": 1.01}}
        held = go(tight)
        failed += say(held["held"] is True and held["tested"] >= 3 and find(DAYS[1], tight) == {}, "隠して当て直した当たりが悪ければ、出さない（held）")
        failed += say(go()["held"] is False, "決めが戻れば、また出す")

    # 母艦の正本（PLAUD の文で見せるとき）の印も通す
    with tempfile.TemporaryDirectory() as folder:
        canonical = Path(folder) / "digests" / "canonical"
        canonical.mkdir(parents=True)
        rows = [{"time": f"10:00:{i:02d}", "source": "plaud", "rec": 0, "speaker": "人物501", "plaud_speaker": "話者2", "text": "見本の文",
                 **({"speaker_maybe": "見本さくら"} if i else {})} for i in range(6)]
        rows[5]["speaker"] = "自分"         # 母艦があとから話し手を直した行
        (canonical / f"{DAYS[0]}.json").write_text(json.dumps({"recordings": [{"clock": "aligned"}], "lines": rows}, ensure_ascii=False),
                                                   encoding="utf-8")
        plaud = lifelog_mcp.Tools(Path(folder), None, {"lifelog_home": folder}).plaud
        merged = plaud.merged(DAYS[0], 36000, 36010)
        failed += say(merged is not None and [x.get("speaker_maybe") for x in merged["lines"]] == [None] + ["見本さくら"] * 4 + [None],
                      "PLAUD の文で見せるときも、正本の「たぶん」を添える（話し手が「自分」に直った行には添えない）")
    failed += say(askwide.MERGE_MIN <= 6, "↑の見本の行の数は、PLAUD の文で見せる下限より多い")
    failed += say('("voicename", lambda: voicename.run(' in Path(knowme.__file__).read_text(encoding="utf-8"), "見回り（knowme）に乗っている")
    return failed


if __name__ == "__main__":
    n = run_all()
    print("すべて OK" if n == 0 else f"NG {n}")
    sys.exit(1 if n else 0)
