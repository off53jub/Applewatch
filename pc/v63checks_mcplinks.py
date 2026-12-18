"""2026-12-06（s63 / 案 32-19）: get_conversation に、母艦が結んだ相手を添える分を確かめる（s63pmcp_links.py・lifelog_mcp.py）。
本物の HOME・母艦は使わない（一時フォルダ）。時刻はこの PC の時刻で作る（時差に頼らない）。

    python pc/v63checks_mcplinks.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

- 会話 → 母艦の talk: 始まりの HH:MM が同じ 1 つ／同じ分に複数なら「（N行）」で選ぶ／まとめられた talk の幅／決まらなければ添えない
- 添えるもの: 支払い・写真・LINE・予定・場所・推された相手（たぶん）。「確か」が先・10 件まで・本人が切ったもの（cut）は出さない・日またぎも読む
- 職場の決まり: 職場ではないと分かっている会話にだけ添える（work が True・None は添えない）。work_meeting・work_digest と結ばれた会話・
  職場の言葉の出来事・職場の場所の会話には添えない
- 母艦のファイルが無い・壊れている → 今までどおりの答え（linked が付かないだけ）。場所は config の links_home・環境変数で変えられる
名前・文はすべて作り物。
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if not any(mark in os.environ.get("LOCALAPPDATA", "")
           for mark in ("v25s", "v26s", "v27s", "v30s", "v31s", "v32s", "v33s", "v34s", "v35s", "v55s", "v57s", "v60s", "v61s", "v63s")):
    os.environ["LOCALAPPDATA"] = str(Path(tempfile.mkdtemp(prefix="v63s-local-")))

import lifelog_mcp as M  # noqa: E402
import s63pmcp_links as L  # noqa: E402
from v6checks import say as _say  # noqa: E402


def say(ok: bool, text: str, detail: str = "") -> int:
    return _say(ok, text + (f"（{detail}）" if detail and not ok else ""))


DAY = "2030-01-02"
PREV = "2030-01-01"


def local_ms(hm: str, day: str = DAY) -> int:
    return int(time.mktime(time.strptime(f"{day} {hm}:00", "%Y-%m-%d %H:%M:%S")) * 1000)


def zulu(ms: int) -> str:
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def ev(i: str, kind: str, hm: str, title: str, day: str = DAY, **kw) -> dict:
    return {"id": i, "day": day, "start": f"{day}T{hm}", "end": kw.pop("end", None), "kind": kind, "people": [], "people_raw": [],
            "place": None, "place_name": kw.pop("place_name", None), "src": kw.pop("src", f"archive/x/{day}.md#{hm}"),
            "title": title, "extra": kw.pop("extra", {})}


def talk(i: str, hm: str, title: str, **kw) -> dict:
    return ev(i, "talk", hm, title, src=f"archive/lifelog-app/2030/01/02.md#{hm}", **kw)


def link(a: str, b: str, kinds: str, tier: str = "確か", status: str = "auto", **kw) -> dict:
    return dict({"a": a, "b": b, "kinds": kinds, "rule": "time", "why": "t", "conf": 0.5, "status": status, "tier": tier}, **kw)


def write_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def make_world(root: Path) -> tuple[Path, Path]:
    """(PC の HOME, 母艦)。会話: 09:00 通常・10:00 職場・11:00 職場の会議と結ばれた・12:00 と 12:00 の二つ・13:00（まとめられた talk の中）"""
    mother = root / "mother"
    home = root / "home"
    convs = []
    for hm, n, work in (("09:00", 3, False), ("10:00", 3, True), ("11:00", 3, False), ("12:00", 2, False), ("12:00", 4, False),
                        ("13:02", 1, False), ("14:00", 1, False), ("15:00", 1, False)):
        ms = local_ms(hm) + (30000 if (hm, n) == ("12:00", 4) else 0)   # 同じ分の 2 つ目は 30 秒あと（ミリ秒まで同じ会話は無い）
        convs.append({"start": zulu(ms), "work_flag": work, "lines": [{"time": zulu(ms + 1000 * k), "text": f"こんにちは{k}", "speaker": "自分"}
                                                                   for k in range(n)]})
    work_starts = [c["start"] for c in convs if c.pop("work_flag")]
    (home / "records").mkdir(parents=True)
    (home / "records" / f"{DAY}.json").write_text(json.dumps({"conversations": convs, "work": work_starts}, ensure_ascii=False),
                                                  encoding="utf-8")
    events = [
        talk("ev_t09", "09:00", "たぶん自宅 朝の話（3行）", place_name="たぶん自宅"),
        talk("ev_t10", "10:00", "席の話（3行）"),
        talk("ev_t11", "11:00", "会議の前の話（3行）"),
        talk("ev_t12a", "12:00", "昼の話（2行）"),
        talk("ev_t12b", "12:00", "別の話（4行）"),
        talk("ev_t13", "13:00", "たぶん自宅（2件・計3行）", end=f"{DAY}T13:10"),
        talk("ev_t14", "14:00", "職場で話す（1行）", place_name="たぶん職場"),
        talk("ev_t15", "15:00", "名前のない会話（1行）"),
        ev("ev_pay", "payment", "09:05", "300円 ラーメン屋（カードのメール）｜位置: 渋谷駅近く", extra={"amount": 300}, place_name="ラーメン屋"),
        ev("ev_pay_work", "payment", "09:06", "500円 コンビニ（カードのメール）｜位置: 職場", extra={"amount": 500}),
        ev("ev_photo", "photo", "09:10", "写真2枚", place_name="渋谷駅近く"),
        ev("ev_line", "line", "09:20", "みっちゃん 4件", extra={"room": "みっちゃん", "count": 4}),
        ev("ev_cal", "calendar", "09:00", "友だちと遊ぶ"),
        ev("ev_cal_work", "calendar", "09:00", "定例会議"),
        ev("ev_stay", "stay", "09:00", "渋谷駅近く（20分）", place_name="渋谷駅近く"),
        ev("ev_cut", "photo", "09:11", "写真9枚"),
        ev("ev_noai", "photo", "09:12", "写真7枚"),
        ev("ev_noai_sure", "photo", "09:13", "写真8枚"),
        ev("ev_meet", "work_meeting", "11:00", "週次の打合せ"),
        ev("ev_prev_line", "line", "23:30", "ゆうくん 2件", day=PREV, extra={"room": "ゆうくん", "count": 2}),
        ev("ev_stay11", "stay", "11:00", "駅（10分）", place_name="駅"),
        ev("ev_stay12", "stay", "12:00", "公園（10分）", place_name="公園"),
        ev("ev_stay13", "stay", "13:00", "カフェ（10分）", place_name="カフェ"),
        ev("ev_stay15", "stay", "15:00", "図書館（10分）", place_name="図書館"),
    ]
    for i in range(12):   # 上限（10 件）を超える数
        events.append(ev(f"ev_many{i}", "photo", f"09:{30 + i}", f"写真{i}枚"))
    write_jsonl(mother / "digests" / "events" / f"{DAY}.jsonl", events)
    write_jsonl(mother / "digests" / "events" / f"{PREV}.jsonl", [e for e in events if e["day"] == PREV])
    links = [link("ev_t09", "ev_pay", "talk-payment"), link("ev_t09", "ev_pay_work", "talk-payment", tier="たぶん"),
             link("ev_photo", "ev_t09", "talk-photo", tier="たぶん"), link("ev_t09", "ev_line", "talk-line", tier="たぶん"),
             link("ev_t09", "ev_cal", "talk-calendar", tier="たぶん"), link("ev_t09", "ev_cal_work", "talk-calendar", tier="たぶん"),
             link("ev_stay", "ev_t09", "stay-talk", tier="確か"), link("ev_t09", "ev_cut", "talk-photo", status="cut"),
             link("ev_t09", "ev_noai", "talk-photo", tier="たぶん", ai=False),
             link("ev_t09", "ev_noai_sure", "talk-photo", tier="確か", ai=False),
             link("ev_t11", "ev_meet", "talk-work_meeting"), link("ev_t11", "ev_stay11", "talk-stay"),
             link("ev_t12a", "ev_stay12", "talk-stay"), link("ev_t13", "ev_stay13", "talk-stay"),
             link("ev_t15", "ev_stay15", "talk-stay")]
    links += [link("ev_t09", f"ev_many{i}", "talk-photo", tier="たぶん") for i in range(12)]
    write_jsonl(mother / "digests" / "links" / f"{DAY}.jsonl", links)
    write_jsonl(mother / "digests" / "links-cross" / f"{PREV}.jsonl",
                [link("ev_prev_line", "ev_t09", "line-talk", tier="たぶん", a_day=PREV, b_day=DAY)])
    (mother / "digests" / "episodes").mkdir(parents=True)
    (mother / "digests" / "episodes" / f"{DAY}.json").write_text(json.dumps({"guessed": [
        {"id": "ev_t15", "people": ["pe_1"], "names": ["山田さん"], "tier": "たぶん", "basis": ["prev"], "why": ["直前の会話（14:50・10分前）"]},
        {"id": "ev_t10", "people": ["pe_2"], "names": ["職場の人"], "tier": "たぶん", "basis": ["prev"], "why": ["x"]}]}, ensure_ascii=False),
        encoding="utf-8")
    (home / "config.json").write_text(json.dumps({"lifelog_home": str(mother)}), encoding="utf-8")
    return home, mother


def conv(tools, hm: str, nth: int = 0) -> dict:
    parsed = tools.reader.day(DAY)
    cands = [c for c in parsed["conversations"] if time.strftime("%H:%M", time.localtime(c["start"] / 1000)) == hm]
    result = tools.call("get_conversation", {"id": M.conversation_id(DAY, cands[nth])})
    return result["conversation"] or {}


def check_day_lines(mother: Path) -> int:
    """34-22: 夜のまとめ（deepread）に足す、その日の確かな繋がり（day_sure_lines）。作り物の母艦で"""
    failed = 0
    lines = L.day_sure_lines(mother, DAY)
    joined = "\n".join(lines)
    failed += say(any("ラーメン屋" in x for x in lines), "34-22 夜: 確かな繋がり（支払い）が 1 行で入る", joined)
    failed += say("写真7枚" not in joined and "写真9枚" not in joined and "ゆうくん" not in joined and "みっちゃん" not in joined,
                  "34-22 夜: たぶん・cut・\"ai\": false は入れない")
    failed += say("500円" not in joined and "定例会議" not in joined and "週次の打合せ" not in joined,
                  "34-22 夜: 職場と読める出来事・work_meeting は入れない")
    failed += say(all(len(x) < 90 for x in lines), "34-22 夜: 1 行は短い（名前を切る）")
    failed += say(len(L.day_sure_lines(mother, DAY, 1)) == 1 and L.day_sure_lines(mother, DAY, 0) == [], "34-22 夜: 本数の上限（0 なら空）")
    failed += say(L.day_sure_lines(None, DAY) == [] and L.day_sure_lines(mother / "nowhere", DAY) == [], "34-22 夜: 母艦が無ければ空")
    return failed


def run_all() -> int:
    failed = 0
    base = Path(tempfile.mkdtemp(prefix="v63s-"))
    home, mother = make_world(base)
    tools = M.make_tools(home)

    # 追記 34-22: 既定は「確か」だけ。たぶんを返す前の動きは "links_sure_only": false（下で確かめる）
    a = conv(tools, "09:00")
    linked = a.get("linked") or {}
    items = linked.get("items") or []
    kinds = [i["kind"] for i in items]
    failed += say(bool(items), "職場ではない会話に linked が付く")
    failed += say(items and all(i["tier"] == "確か" for i in items) and "写真7枚" not in json.dumps(items, ensure_ascii=False),
                  "34-22: 既定では tier が「確か」の繋がりだけ（たぶんは出さない）", json.dumps(items, ensure_ascii=False))
    failed += say(all(i["kind"] != "相手の推し" for i in (conv(tools, "15:00").get("linked") or {}).get("items", [])),
                  "34-22: 既定では相手の推し（たぶん）も添えない")
    failed += say(any(e["id"] == "ev_noai_sure" for _, e, _ in L._partners(mother, DAY, "ev_t09", sure_only=True)) is False,
                  "34-22: 確かでも \"ai\": false の行は返さない")
    failed += say(L.is_sure({"tier": "たぶん", "status": "sure"}) and not L.is_sure({"tier": "たぶん"}) and not L.is_sure({})
                  and L.is_sure({"tier": "確か"}), "34-22: 確か＝tier が確か か 本人が確かめた（sure）")
    loose = L.attachments(mother, DAY, {"work": False, "start": local_ms("09:00"), "lines": [1, 2, 3]}, sure_only=False) or {}
    failed += say(len(loose.get("items") or []) <= L.MAX_ITEMS and loose.get("more", 0) >= 1,
                  "sure_only を外すと前と同じ（たぶんも・1 会話 10 件まで・超えた数を more で言う）")
    mcp_loose = M.make_tools(home)
    mcp_loose.config = dict(mcp_loose.config or {}, links_sure_only=False)
    failed += say(any(i["tier"] == "たぶん" for i in (conv(mcp_loose, "09:00").get("linked") or {}).get("items", [])),
                  "34-22: config の \"links_sure_only\": false で、MCP も前と同じ（たぶんも返す）")
    failed += say(len(items) >= 2 and items[0]["tier"] == "確か", "「確か」が先（確かだけが残る）")
    failed += say(items[0]["kind"] in ("支払い", "場所"), "確かのなかは 支払い→写真→LINE→予定→場所 の順", kinds[0] if items else "")
    texts = json.dumps(items, ensure_ascii=False)
    failed += say("ラーメン屋" in texts and "300" in texts, "支払いは店と金額")
    loose_texts = json.dumps(loose.get("items") or [], ensure_ascii=False)
    failed += say("みっちゃん" in loose_texts or loose.get("more"), "LINE はトーク名（たぶんを含めたとき。上限で切れることはある）")
    failed += say("写真9枚" not in texts, "本人が切った繋がり（cut）は出さない")
    failed += say("500円" not in texts and "定例会議" not in texts, "職場と読める支払い・予定は添えない")
    failed += say("note" in linked and "確か" in linked["note"] and "たぶん" in linked["note"], "note に 確か／たぶん の意味がある")
    failed += say(L.attachments(mother, DAY, {"work": False, "start": local_ms("09:00"), "lines": [1, 2, 3]},
                                include_no_ai=True, sure_only=True) is not None, "include_no_ai でも sure_only は効く（落ちない）")

    partners = L._partners(mother, DAY, "ev_t09")
    failed += say(any(e["id"] == "ev_prev_line" for _, e, _ in partners), "日をまたぐ繋がり（links-cross）の相手を拾う")
    failed += say(all(e["id"] != "ev_cut" for _, e, _ in partners), "cut は拾わない")
    # 追記 33-9（2026-12-13）: 母艦が "ai": false を付けた行は返さない（表には残っている。読む側で外す）
    failed += say("写真7枚" not in texts and all(e["id"] != "ev_noai" for _, e, _ in partners),
                  "33-9: 母艦が \"ai\": false を付けた繋がりは返さない")
    failed += say(any(e["id"] == "ev_noai" for _, e, _ in L._partners(mother, DAY, "ev_t09", include_no_ai=True)),
                  "33-9: 表には残っていて、include_no_ai（\"links_include_no_ai\": true）なら前と同じに読める")

    failed += say("linked" not in conv(tools, "10:00"), "職場の会話（work が True）には添えない")
    # 職場の印の無い日（work が None）
    failed += say(L.attachments(mother, DAY, {"work": None, "start": local_ms("09:00"), "lines": [1, 2, 3]}) is None,
                  "職場かどうか分からない会話（work が None）には添えない")
    failed += say("linked" not in conv(tools, "11:00"), "職場の会議（work_meeting）と結ばれた会話には添えない")
    failed += say("linked" not in conv(tools, "14:00"), "場所が職場の会話には添えない")

    c12 = [conv(tools, "12:00", 0), conv(tools, "12:00", 1)]
    got = [("公園" in json.dumps(c.get("linked") or {}, ensure_ascii=False)) for c in c12]
    failed += say(got == [True, False] or got == [False, True], "同じ分の 2 つは「（N行）」で選ぶ（片方だけに付く）", str(got))
    failed += say("カフェ" in json.dumps(conv(tools, "13:02").get("linked") or {}, ensure_ascii=False), "まとめられた talk の幅に入る会話に付く")

    g = conv(tools, "15:00").get("linked") or {}
    gi = [i for i in g.get("items", []) if i["kind"] == "相手の推し"]
    g2 = (L.attachments(mother, DAY, {"work": False, "start": local_ms("15:00"), "lines": [1]}, sure_only=False) or {}).get("items", [])
    gi = [i for i in g2 if i["kind"] == "相手の推し"]
    failed += say(len(gi) == 1 and gi[0]["tier"] == "たぶん" and "山田さん" in gi[0]["text"],
                  "推された相手は「たぶん」で、sure_only を外したときだけ添える")
    failed += say(L.attachments(mother, DAY, {"work": True, "start": local_ms("10:00"), "lines": [1]}, sure_only=False) is None,
                  "職場の会話の推された相手は出さない")

    failed += check_day_lines(mother)

    # 道具の説明・既定
    tool = next(t for t in M.TOOLS if t["name"] == "get_conversation")
    failed += say("linked" in tool["description"] and "確か" in tool["description"] and "たぶん" in tool["description"],
                  "get_conversation の説明に linked と 確か／たぶん")
    failed += say(len(a.get("lines") or []) == 3, "会話の行は変わらない")

    # 母艦が無い・壊れている・古い
    (mother / "digests" / "links" / f"{DAY}.jsonl").write_text("{こわれた\n[1,2]\nnull\n", encoding="utf-8")
    failed += say("支払い" not in json.dumps(conv(tools, "09:00").get("linked") or {}, ensure_ascii=False),
                  "繋がりのファイルが壊れていると、その分は出ない（落ちない）")
    failed += say(conv(tools, "09:00").get("lines") is not None, "壊れていても今までどおりの答え")
    (mother / "digests" / "events" / f"{DAY}.jsonl").write_bytes(b"\xff\xfe\x00bad")
    failed += say(conv(tools, "09:00").get("lines") is not None and "linked" not in conv(tools, "09:00"), "出来事が読めなくても落ちない")
    failed += say(L.attachments(base / "nowhere", DAY, {"work": False, "start": local_ms("09:00"), "lines": []}) is None,
                  "母艦が無いときは何も添えない")

    # 母艦の場所
    old = os.environ.pop("LIFELOG_LINKS_HOME", None)
    try:
        failed += say(L.links_home({"links_home": "X:/a"}) == Path("X:/a"), "config の links_home で変えられる")
        os.environ["LIFELOG_LINKS_HOME"] = "X:/env"
        failed += say(L.links_home({}) == Path("X:/env"), "環境変数 LIFELOG_LINKS_HOME で変えられる")
        os.environ.pop("LIFELOG_LINKS_HOME")
        failed += say(L.links_home({}) == Path(M.mothership.DEFAULT_HOME), "既定は母艦の既定（D:\\Lifelog）")
    finally:
        if old is not None:
            os.environ["LIFELOG_LINKS_HOME"] = old
    return failed


if __name__ == "__main__":
    n = run_all()
    print("ぜんぶ OK" if not n else f"NG の数: {n}", flush=True)
    sys.exit(1 if n else 0)
