"""2026-12-05（s55）: 人物ノートを正本に一本化した分を確かめる（pages.py）。本物の HOME・母艦は使わない（一時フォルダ）。

    python pc/v55checks_personmemo.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

- GET /people-pages: 省ける "note"（節・自動の箱・行）を確かめて通す。無ければ行の形は前のまま。最近話していない人も残す・120 人まで
- POST /people-pages/memo: 母艦の inbox/person_memo/<UTC>-<16進 6 字>.json に {"id","name","text","at"(+09:00)}。
  空・501 字・改行のほかの制御文字・長すぎる id は 400。母艦のフォルダが無ければ書かずに 503。鍵が無い・違うと 401
- features の "personmemo"（母艦のフォルダがあるときだけ）
- 記録（log）に名前・メモの中身を書かない
名前・文はすべて作り物（見本花子）。
"""

from __future__ import annotations

import datetime
import io
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if not any(mark in os.environ.get("LOCALAPPDATA", "")
           for mark in ("v25s", "v26s", "v27s", "v30s", "v31s", "v32s", "v33s", "v34s", "v35s", "v55s")):
    os.environ["LOCALAPPDATA"] = str(Path(tempfile.mkdtemp(prefix="v55s-local-")))

import pages  # noqa: E402
from v6checks import say  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="v55s-"))
KEY = "check-key"
SECRET_NAME = "見本花子"
SECRET_TEXT = "見本の秘密のメモ"
FILE_NAME = re.compile(r"\d{8}T\d{6}-[0-9a-f]{6}\.json")


def mother(name: str) -> Path:
    base = TMP / name
    base.mkdir(parents=True, exist_ok=True)
    return base


def write_people(base: Path, items: list) -> None:
    path = base / pages.PEOPLE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "generated_at": "2026-12-05T03:00:00+09:00", "items": items},
                               ensure_ascii=False), encoding="utf-8")


def memos(base: Path) -> list[Path]:
    folder = base / pages.MEMO_INBOX
    return sorted(folder.iterdir()) if folder.is_dir() else []


class Fake:
    """受け口の作り物"""

    def __init__(self) -> None:
        self.sent: list = []
        self.client_address = ("127.0.0.1", 0)
        self.rfile = io.BytesIO(b"")

    def send_json(self, status: int, body) -> None:
        self.sent = [status, body]


# MARK: - GET /people-pages の note


def check_note() -> int:
    failed = 0
    base = mother("note")
    note = {"name": SECRET_NAME,
            "sections": [{"title": "いまの様子", "auto": True, "lines": ["- 見本の資料を送った", "  - 字下げの行", 5, "", "   "]},
                         {"title": "", "auto": False, "lines": ["題が無い節は落とす"]},
                         {"title": "メモ", "auto": "yes", "lines": ["### 小見出し", "| 日 | こと |", "改行\nとタブ\tは空白に"]},
                         "節ではない",
                         {"title": "題" * 100, "lines": ["行" * 500] * 60}]}
    quiet = {"id": "pe_quiet", "name": "見本太郎", "last_talk": None, "line_7d": 0, "line_30d": 0, "talks_30d": 0,
             "note": {"name": "見本太郎", "sections": [{"title": "", "lines": []}]}}
    write_people(base, [{"id": "pe_hanako", "name": SECRET_NAME, "note": note}, quiet,
                        {"id": "pe_old", "name": "見本次郎"}])
    got = pages.read_people_pages(base)
    items = got.get("items") or []
    failed += say([i["id"] for i in items] == ["pe_hanako", "pe_quiet", "pe_old"],
                  f"人のページ: 最近話していない人（数 0・last_talk null）も残す {[i['id'] for i in items]}")
    a = items[0].get("note") if items else None
    sections = (a or {}).get("sections") or []
    failed += say(a is not None and a.get("name") == SECRET_NAME and [s["title"] for s in sections] == ["いまの様子", "メモ", "題" * 60],
                  "note: 題の無い節・節でないものは落とし、題は 60 字まで")
    first = sections[0] if sections else {}
    failed += say(first.get("auto") is True and first.get("lines") == ["- 見本の資料を送った", "  - 字下げの行"],
                  f"note: 自動の箱の印・行頭の字下げは残し、文でない行・空の行は落とす {first.get('lines')}")
    second = sections[1] if len(sections) > 1 else {}
    failed += say(second.get("auto") is False and second.get("lines") == ["### 小見出し", "| 日 | こと |", "改行 とタブ は空白に"],
                  f"note: auto は true のときだけ・制御文字は空白に {second.get('lines')}")
    third = sections[2] if len(sections) > 2 else {}
    failed += say(len(third.get("lines") or []) == pages.NOTE_LINES == 40 and len(third["lines"][0]) == pages.NOTE_LINE == 300,
                  "note: 1 節 40 行まで・1 行 300 字まで")
    failed += say(len(items) > 1 and "note" not in items[1] and "note" not in items[2],
                  "note: 節が 1 つも無い・無いときは note を付けない（行の形は前のまま）")
    many = {"name": "x", "sections": [{"title": f"節{i}", "lines": ["- 行"]} for i in range(30)]}
    failed += say(len((pages.read_note(many) or {}).get("sections") or []) == pages.NOTE_SECTIONS == 20, "note: 20 節まで")
    failed += say(pages.read_note(None) is None and pages.read_note("文") is None and pages.read_note({"sections": {}}) is None,
                  "note: 形が違えば None")
    write_people(base, [{"id": f"pe_{i}", "name": f"見本{i}"} for i in range(150)])
    failed += say(len(pages.read_people_pages(base)["items"]) == pages.PEOPLE_LIMIT == 120, "人のページ: 120 人まで（前は 60）")
    return failed


# MARK: - POST /people-pages/memo の中身


def body(**over) -> bytes:
    value = {"id": "pe_hanako", "name": SECRET_NAME, "text": SECRET_TEXT}
    value.update(over)
    return json.dumps({k: v for k, v in value.items() if v is not ...}, ensure_ascii=False).encode("utf-8")


def check_parse() -> int:
    failed = 0
    got = pages.parse_person_memo(body(text="  1 行目\r\n2 行目  "))
    failed += say(got == {"id": "pe_hanako", "name": SECRET_NAME, "text": "1 行目\n2 行目"}, f"memo: 前後の空白を除き、改行は残す {got}")
    failed += say(len(pages.parse_person_memo(body(text="字" * 500))["text"]) == 500, "memo: 500 字までは受ける")
    bad = {"501 字": body(text="字" * 501), "空": body(text="   \n "), "文でない": body(text=5), "無い": body(text=...),
           "制御文字": body(text="ベル\x07"), "タブ": body(text="タブ\tも"), "id が長い": body(id="i" * 81),
           "id が空": body(id=""), "id に改行": body(id="pe\n1"), "名前が無い": body(name=...), "名前が数": body(name=3),
           "JSON でない": b"not json", "並び": b"[1, 2]"}
    refused = []
    for label, data in bad.items():
        try:
            pages.parse_person_memo(data)
        except ValueError:
            refused.append(label)
    failed += say(refused == list(bad), f"memo: おかしな中身は断る（断らなかったもの: {[k for k in bad if k not in refused]}）")
    failed += say(pages.parse_person_memo(body(id="i" * 80, name="n" * 80))["id"] == "i" * 80, "memo: id・名前は 80 字まで受ける")
    return failed


def check_write() -> int:
    failed = 0
    base = mother("write")
    now = datetime.datetime(2026, 12, 5, 1, 2, 3, tzinfo=datetime.timezone.utc)
    memo = pages.parse_person_memo(body(text="1 行目\n2 行目"))
    path = pages.write_person_memo(base, memo, now=now)
    files = memos(base)
    failed += say(files == [path] and path.parent == base / "inbox" / "person_memo" and FILE_NAME.fullmatch(path.name) is not None
                  and path.name.startswith("20261205T010203-"),
                  f"memo: inbox/person_memo/<UTC>-<16進 6 字>.json に 1 つ（一時ファイルは残さない） {[f.name for f in files]}")
    row = json.loads(path.read_text(encoding="utf-8"))
    failed += say(row == {"id": "pe_hanako", "name": SECRET_NAME, "text": "1 行目\n2 行目", "at": "2026-12-05T10:02:03+09:00"},
                  f"memo: 中身は id・name・text・at（+09:00） {row}")
    second = pages.write_person_memo(base, memo, now=now)
    failed += say(second != path and len(memos(base)) == 2, "memo: 同じ秒でも上書きしない（別の名前）")
    missing = TMP / "no-mother"
    try:
        pages.write_person_memo(missing, memo, now=now)
        wrote = True
    except OSError:
        wrote = False
    failed += say(not wrote and not missing.exists(), "memo: 母艦のフォルダが無ければ書かない（ほかの所にも作らない）")
    failed += say(pages.memo_features(base) == ["personmemo"] and pages.memo_features(missing) == []
                  and pages.memo_features(None) == [], "features: 母艦のフォルダがあるときだけ personmemo")
    fake = Fake()
    logs: list[str] = []
    pages.http_post_person_memo(fake, missing, body(), logs.append)
    failed += say(fake.sent and fake.sent[0] == 503 and "error" in fake.sent[1] and not missing.exists(),
                  f"POST: 母艦のフォルダが無ければ 503 で書かない {fake.sent}")
    fake = Fake()
    pages.http_post_person_memo(fake, base, body(text="字" * 501), logs.append)
    failed += say(fake.sent and fake.sent[0] == 400 and len(memos(base)) == 2, "POST: 長すぎれば 400 で書かない")
    fake = Fake()
    pages.http_post_person_memo(fake, base, body(), logs.append)
    failed += say(fake.sent == [200, {"ok": True}] and len(memos(base)) == 3, f"POST: 受けたら {{\"ok\": true}} {fake.sent}")
    text = "\n".join(logs)
    failed += say(SECRET_NAME not in text and SECRET_TEXT not in text, "記録に名前・メモの中身を書かない")
    return failed


# MARK: - 本物の受け口（lifelog_pc.Handler）


def check_http() -> int:
    failed = 0
    try:
        import lifelog_pc as main
    except Exception as error:  # noqa: BLE001
        print(f"SKIP  lifelog_pc を読み込めないので HTTP の確かめを飛ばす: {type(error).__name__}: {error}", flush=True)
        return failed
    base = mother("http")
    logged: list[str] = []
    saved = (getattr(main.Handler, "key", None), main.log, main.load_config)
    had_engine = hasattr(main.Handler, "engine")
    server = None
    home = {"lifelog_home": str(base)}
    try:
        main.Handler.key = KEY
        if not had_engine:
            main.Handler.engine = type("FakeEngine", (), {"label": "check", "provider": "check", "engines": []})()
        main.log = logged.append
        main.load_config = lambda: dict(home)
        server = main.Server(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]

        def call(method: str, path: str, data: bytes | None = None, key: str | None = KEY) -> tuple[int, dict]:
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
            if data is not None:
                req.add_header("Content-Type", "application/json")
            if key is not None:
                req.add_header("Authorization", f"Bearer {key}")
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read().decode("utf-8") or "{}")

        for key in (None, "wrong"):
            st, _ = call("POST", "/people-pages/memo", body(), key)
            failed += say(st == 401, f"POST /people-pages/memo: 鍵が{'無い' if key is None else '違う'}と 401（{st}）")
        failed += say(memos(base) == [], "401 のときは書かない")
        st, reply = call("POST", "/people-pages/memo", body())
        files = memos(base)
        row = json.loads(files[0].read_text(encoding="utf-8")) if files else {}
        failed += say(st == 200 and reply == {"ok": True} and len(files) == 1 and row.get("text") == SECRET_TEXT
                      and str(row.get("at", "")).endswith("+09:00"), f"POST /people-pages/memo: 鍵が合えば母艦の inbox に置く（{st} {reply}）")
        statuses = [call("POST", "/people-pages/memo", data)[0] for data in (body(text="字" * 501), body(text=""), b"not json")]
        failed += say(statuses == [400, 400, 400] and len(memos(base)) == 1, f"POST /people-pages/memo: 長すぎ・空・JSON でなければ 400（{statuses}）")
        st, hello = call("GET", "/hello")
        failed += say(st == 200 and "personmemo" in (hello.get("features") or []) and "peoplepages" in (hello.get("features") or []),
                      "features に personmemo（peoplepages と並んで）")
        home["lifelog_home"] = str(TMP / "http-no-mother")
        st, reply = call("POST", "/people-pages/memo", body())
        failed += say(st == 503 and not (TMP / "http-no-mother").exists(), f"母艦のフォルダが無ければ 503 で書かない（{st} {reply}）")
        st, hello = call("GET", "/hello")
        failed += say(st == 200 and "personmemo" not in (hello.get("features") or []), "母艦のフォルダが無ければ features に personmemo を出さない")
        text = "\n".join(str(x) for x in logged)
        failed += say(SECRET_NAME not in text and SECRET_TEXT not in text, "受け口の記録に名前・メモの中身を書かない")
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        main.Handler.key, main.log, main.load_config = saved
        if not had_engine and hasattr(main.Handler, "engine"):
            del main.Handler.engine
    return failed


def check_hub() -> int:
    failed = 0
    hub = (Path(__file__).resolve().parent / "lifelog_pc.py").read_text(encoding="utf-8")
    failed += say("mothership.pages.memo_features(mothership.home(load_config()))" in hub, "lifelog_pc.py: features につないである")
    import mothership

    failed += say("/people-pages/memo" in mothership.POSTS and "/people-pages/memo" in pages.POSTS,
                  "POST /people-pages/memo は母艦の口（オーナーの鍵の後ろ・16KB まで）")
    return failed


CHECKS = [check_note, check_parse, check_write, check_http, check_hub]


def run_all() -> int:
    failed = 0
    for check in CHECKS:
        try:
            failed += check()
        except Exception as error:  # noqa: BLE001 — 1 つが落ちても、ほかは確かめる
            import traceback

            traceback.print_exc()
            failed += say(False, f"{check.__name__} が途中で落ちました: {error!r}")
    return failed


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return failed


if __name__ == "__main__":
    sys.exit(main())
