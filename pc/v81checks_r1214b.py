"""2026-12-14 外部レビュー 2 回目（中身は jobqueue.py の front・delete_if_queued・http_front・http_delete）: 20 分待った仕事。

    python pc/v81checks_r1214b.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・モデルは使わない（一時のフォルダ・作り物の runner と handler）。確かめること:
- POST /jobs/<名前>/first: 待っている仕事に「先に回す」印。次に文字にするのは、待ち合わせの人がいる仕事 → 印の付いた仕事（印の古い順）
  → 今までの順。文字にしている最中・でき上がりには印を付けない。知らない名前は 404。起動し直しても印は残る。
- DELETE /jobs/<名前>?if=queued: 待っている仕事だけ消す。文字にしている最中・でき上がりは 409 で消さない
  （iPhone が 20 分待った区切りを頼み直す直前に、PC で仕上がっていた答えを捨てない）。if の無い DELETE は今までどおり。
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jobqueue  # noqa: E402


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


class FakeHandler:
    """http_front・http_delete が使う分だけ"""

    def __init__(self) -> None:
        self.status = 0
        self.json: dict | None = None

    def send_json(self, status: int, body: dict) -> None:
        self.status, self.json = status, body


def make_queue(folder: Path) -> jobqueue.JobQueue:
    q = jobqueue.JobQueue(folder, lambda _a, _p, _n: ({"lines": []}, {}), lambda _m: None)
    q.load()
    return q


def put(q: jobqueue.JobQueue, name: str) -> None:
    """作り物の音声で 1 つ預ける"""
    state, _ = q.begin(name)
    assert state == "ok", state
    q.part_path(name).write_bytes(b"\0" * 16)
    q.commit(name, {}, 16)


def pick(q: jobqueue.JobQueue) -> str:
    with q.lock:
        got = q.next_job()
    return got[0] if got else ""


def check_front() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "jobs"
        q = make_queue(root)
        for name in ("a.m4a", "b.m4a", "c.m4a"):
            put(q, name)
            time.sleep(0.002)
        failed += say(pick(q) == "c.m4a", f"印が無ければ今までどおり新しいものから（{pick(q)}）")
        h = FakeHandler()
        jobqueue.http_front(h, q, "/jobs/a.m4a/first")
        failed += say(h.status == 200 and h.json.get("first") is True and h.json.get("status") == "queued",
                      f"POST /jobs/<名前>/first: 待っている仕事に印（{h.status} {h.json}）")
        failed += say(pick(q) == "a.m4a", f"印の付いた仕事を先に（{pick(q)}）")
        first_at = q.jobs["a.m4a"].get("first_at")
        time.sleep(0.01)
        jobqueue.http_front(FakeHandler(), q, "/jobs/b.m4a/first")
        jobqueue.http_front(FakeHandler(), q, "/jobs/a.m4a/first")
        failed += say(q.jobs["a.m4a"].get("first_at") == first_at and pick(q) == "a.m4a",
                      "2 回頼まれても印の時刻は最初のまま・印の古い順")
        q.enter_wait("c.m4a")
        failed += say(pick(q) == "c.m4a", "待ち合わせで待っている人がいる仕事は、印の付いた仕事より先")
        q.leave_wait("c.m4a", False)
        # 起動し直しても印は残る
        q2 = make_queue(root)
        failed += say(bool(q2.jobs["a.m4a"].get("first_at")) and pick(q2) == "a.m4a", "起動し直しても印は残る")
        # 文字にしている最中・でき上がりには付けない
        q2.jobs["b.m4a"]["status"] = "working"
        q2.jobs["b.m4a"].pop("first_at", None)
        got = q2.front("b.m4a")
        failed += say(got is not None and got["first"] is False and not q2.jobs["b.m4a"].get("first_at"),
                      "文字にしている最中の仕事には印を付けない（first: false）")
        h = FakeHandler()
        jobqueue.http_front(h, q2, "/jobs/zz.m4a/first")
        h2 = FakeHandler()
        jobqueue.http_front(h2, q2, "/jobs/a%2F..%2Fx/first")
        failed += say(h.status == 404 and h2.status == 404, "知らない名前・名前の決まりに合わない名前は 404")
        failed += say(jobqueue.first_name_from("/jobs/a.m4a/first") == "a.m4a"
                      and jobqueue.first_name_from("/jobs/a.m4a") is None
                      and jobqueue.first_name_from("/jobs/a.m4a/audio") is None, "POST /jobs/<名前>/first の名前の読み取り")
    return failed


def check_delete() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        q = make_queue(Path(folder) / "jobs")
        for name in ("q.m4a", "w.m4a", "d.m4a", "o.m4a"):
            put(q, name)
        q.jobs["w.m4a"]["status"] = "working"
        q.jobs["d.m4a"]["status"] = "done"
        q.result_path("d.m4a").write_text('{"lines": []}', encoding="utf-8")
        h = FakeHandler()
        jobqueue.http_delete(h, q, "/jobs/w.m4a", "if=queued")
        failed += say(h.status == 409 and h.json == {"id": "w.m4a", "status": "working", "deleted": False}
                      and "w.m4a" in q.jobs, f"処理中の仕事は if=queued では消さない（409。{h.json}）")
        h = FakeHandler()
        jobqueue.http_delete(h, q, "/jobs/d.m4a", "if=queued")
        failed += say(h.status == 409 and h.json.get("status") == "done" and "d.m4a" in q.jobs
                      and q.result_path("d.m4a").exists(),
                      "頼み直す直前に仕上がっていた答えは消さない（409 status done・答えのファイルも残る）")
        h = FakeHandler()
        jobqueue.http_delete(h, q, "/jobs/q.m4a", "if=queued")
        failed += say(h.status == 200 and h.json.get("deleted") is True and "q.m4a" not in q.jobs
                      and not q.meta_path("q.m4a").exists(), "待っている仕事は if=queued で消える（200）")
        h = FakeHandler()
        jobqueue.http_delete(h, q, "/jobs/q.m4a", "if=queued")
        failed += say(h.status == 404, "もう無い仕事は 404（iPhone は「消えた」とみなす）")
        h = FakeHandler()
        jobqueue.http_delete(h, q, "/jobs/d.m4a", "")
        failed += say(h.status == 200 and "d.m4a" not in q.jobs, "if の無い DELETE は今までどおり（受け取り後の片付け）")
    return failed


def run_all() -> int:
    return check_front() + check_delete()


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
