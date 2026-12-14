"""s80（2026-12-14。中身は jobqueue.py の next_job・today_first・note_pick。docs/s80-queue-order.md）: 遅れている昼の順。

    python pc/v80checks_s80q.py          （v37checks_s37v.py の最後にも呼ばれる。CI の手順を増やさないため）

本物の HOME・モデルは使わない（一時のフォルダ・作り物の runner）。確かめること:
- 待ちが少ないとき・夜（1〜6 時）・設定でオフのときは、今までの順（古い区切りも 3 時間待ったら先）。
- 待ちが多い昼は、3 時間待った古い区切りより新しい区切りを先に。新しい区切りが無ければ、古い区切りのうち録った時刻の新しいものから。
- その間も 5 回に 1 回は、いちばん前に受けた古い区切りを文字にする（いつまでも残らない）。
- 待ち合わせで待っている人がいる仕事は、どの順のときもいちばん先。
- 切り替わったときだけ記録に 1 行。
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jobqueue  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="v80checks-"))
DAY = (0, 0)      # 夜の時間が無い（いつでも昼）
NIGHT = (0, 24)   # いつでも夜


def say(ok: bool, what: str) -> int:
    print(("OK " if ok else "NG ") + what, flush=True)
    return 0 if ok else 1


def meta(name: str, seq: int, queued_at: float, recorded: float) -> dict:
    return {"id": name, "status": "queued", "seq": seq, "queued_at": queued_at, "params": {},
            "times": {"chunk_start": recorded}}


def make_queue(name: str, logs: list[str], order: list[str] | None = None) -> jobqueue.JobQueue:
    def runner(_audio, _params, job):
        if order is not None:
            order.append(job)
        return {"lines": []}, {}

    return jobqueue.JobQueue(TMP / name, runner, logs.append)


def backlog_jobs(now: float, old: int, fresh: int, old_wait: float = 4 * 3600) -> dict:
    """古い区切り old 個（録って 5〜8 時間・old_wait 秒待った）と、新しい区切り fresh 個（録って 10 分以内）"""
    jobs = {}
    seq = 0
    for i in range(old):
        seq += 1
        name = f"old{i:03d}"
        jobs[name] = meta(name, seq, now - old_wait + i, now - 8 * 3600 + i * 60)
    for i in range(fresh):
        seq += 1
        name = f"new{i:03d}"
        jobs[name] = meta(name, seq, now - 300 + i, now - 600 + i)
    return jobs


def pick(q: jobqueue.JobQueue) -> str:
    with q.lock:
        got = q.next_job()
        if got is not None:
            q.note_pick(q.pick_kind)
    return got[0] if got else ""


def check_order() -> int:
    failed = 0
    saved = (jobqueue.OLD_NIGHT, jobqueue.ORDER_CONFIG)
    try:
        now = time.time()
        jobqueue.ORDER_CONFIG = None
        # 待ちが少ない: 今までどおり（3 時間待った古い区切りが先）
        jobqueue.OLD_NIGHT = DAY
        logs: list[str] = []
        q = make_queue("few", logs)
        q.jobs = backlog_jobs(now, 2, 2)
        failed += say(pick(q) == "old000", "待ちが少ないときは今までの順（3 時間待った古い区切りが先）")
        failed += say(not logs, "待ちが少ないときは記録に何も書かない")

        # 待ちが多い昼: 新しい区切りが先（新しい区切りの中は今までどおり新しい順）
        logs = []
        q = make_queue("busy-day", logs)
        q.jobs = backlog_jobs(now, 70, 5)
        first = pick(q)
        failed += say(first == "new004", f"待ちが多い昼は、3 時間待った古い区切りより新しい区切りが先（{first}）")
        failed += say(len(logs) == 1 and "今日の分を先" in logs[0], "切り替わったときに記録に 1 行")
        # 5 回に 1 回は、いちばん前に受けた古い区切り
        q.jobs.pop(first, None)
        picks = [first]
        for _ in range(4):
            name = pick(q)
            q.jobs.pop(name, None)
            picks.append(name)
        failed += say(picks == ["new004", "new003", "new002", "new001", "old000"],
                      f"5 回に 1 回は、いちばん前に受けた古い区切り（{picks}）")
        failed += say(len(logs) == 1, "同じ順のあいだは記録に書き足さない")

        # 新しい区切りが無い昼: 古い区切りのうち録った時刻の新しいもの（今日の分）から。5 回に 1 回はいちばん前のもの
        logs = []
        q = make_queue("busy-old-only", logs)
        q.jobs = backlog_jobs(now, 70, 0)
        got = []
        for _ in range(5):
            name = pick(q)
            q.jobs.pop(name, None)
            got.append(name)
        failed += say(got[:4] == ["old069", "old068", "old067", "old066"] and got[4] == "old000",
                      f"新しい区切りが無い昼は、録った時刻の新しい古い区切りから・5 回に 1 回はいちばん前（{got}）")

        # 待ち合わせで待っている人がいる仕事は、どの順でもいちばん先
        q = make_queue("busy-wait", [])
        q.jobs = backlog_jobs(now, 70, 3)
        q.waiters["old010"] = 1
        failed += say(pick(q) == "old010", "待ち合わせで待っている人がいる仕事は、遅れている昼もいちばん先")

        # 夜（1〜6 時）: 今までどおり
        jobqueue.OLD_NIGHT = NIGHT
        q = make_queue("busy-night", [])
        q.jobs = backlog_jobs(now, 70, 5)
        failed += say(pick(q) == "old000", "夜は今までの順（3 時間待った古い区切りが先）")

        # 昼から夜に変わったら、いつもの順に戻して 1 行
        jobqueue.OLD_NIGHT = DAY
        logs = []
        q = make_queue("busy-switch", logs)
        q.jobs = backlog_jobs(now, 70, 5)
        pick(q)
        jobqueue.OLD_NIGHT = NIGHT
        back = pick(q)
        failed += say(back == "old000" and len(logs) == 2 and "いつもの順に戻します" in logs[1],
                      f"夜になったらいつもの順に戻し、記録に 1 行（{back}）")

        # 設定でオフ・数を変える
        jobqueue.OLD_NIGHT = DAY
        jobqueue.ORDER_CONFIG = lambda: {"queue_today_first": False}
        q = make_queue("busy-off", [])
        q.jobs = backlog_jobs(now, 70, 5)
        failed += say(pick(q) == "old000", "\"queue_today_first\": false なら今までの順")
        jobqueue.ORDER_CONFIG = lambda: {"queue_today_over": 200}
        q = make_queue("busy-over", [])
        q.jobs = backlog_jobs(now, 70, 5)
        failed += say(pick(q) == "old000", "\"queue_today_over\" を上げれば、その数までは今までの順")
        jobqueue.ORDER_CONFIG = lambda: {"queue_old_every": 0}
        q = make_queue("busy-nomix", [])
        q.jobs = backlog_jobs(now, 70, 6)
        got = []
        for _ in range(6):
            name = pick(q)
            q.jobs.pop(name, None)
            got.append(name)
        failed += say(all(n.startswith("new") for n in got), f"\"queue_old_every\": 0 なら新しい区切りを全部先に（{got}）")
        jobqueue.ORDER_CONFIG = lambda: (_ for _ in ()).throw(OSError("読めない"))
        q = make_queue("busy-broken", [])
        q.jobs = backlog_jobs(now, 70, 5)
        failed += say(pick(q) == "new004", "設定が読めなくても既定の数で動く")
    finally:
        jobqueue.OLD_NIGHT, jobqueue.ORDER_CONFIG = saved
    return failed


def check_step() -> int:
    """本物の step（裏の仕事の 1 回分）で、文字にした順を見る"""
    failed = 0
    saved = (jobqueue.OLD_NIGHT, jobqueue.ORDER_CONFIG)
    try:
        jobqueue.OLD_NIGHT = DAY
        jobqueue.ORDER_CONFIG = None
        order: list[str] = []
        q = make_queue("step", [], order)
        now = time.time()
        q.jobs = backlog_jobs(now, 60, 8)
        for _ in range(10):
            q.step()
        news = [n for n in order if n.startswith("new")]
        olds = [n for n in order if n.startswith("old")]
        failed += say(len(order) == 10 and len(news) == 8 and olds == ["old000", "old001"],
                      f"step: 新しい区切り 8 つを先に、その間に古い区切りを 5 回に 1 回（{order}）")
        failed += say(all(q.jobs[n]["status"] == "done" for n in order), "step: 文字にしたものはでき上がりになる")
    finally:
        jobqueue.OLD_NIGHT, jobqueue.ORDER_CONFIG = saved
    return failed


def run_all() -> int:
    return check_order() + check_step()


def main() -> int:
    failed = run_all()
    print("ぜんぶ OK" if not failed else f"NG の数: {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
