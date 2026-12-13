import XCTest
@testable import LifeLog

/// s77（2026-12-13）時計の録音を「始める」ところの立ち直りと記録。Shared/Audio/S77WatchStart.swift
final class S77Tests: XCTestCase {
    private func at(_ seconds: Double) -> Date { Date(timeIntervalSince1970: 1_000_000 + seconds) }

    // MARK: 「始めている途中」の印

    /// 始めている途中に重なった頼みは、前と同じく 1 回だけ通す（起動したときの再開と、開いたときの再開が重なる）
    func testSecondRequestWaitsWhileStarting() {
        var flow = S77WatchStart.Flow()
        let first = flow.begin(way: "launch", recording: false, now: at(0))
        XCTAssertEqual(first.ticket, 1)
        XCTAssertNil(first.stuck)
        XCTAssertTrue(flow.isStarting)
        let second = flow.begin(way: "open", recording: false, now: at(5))
        XCTAssertNil(second.ticket)
        XCTAssertNil(second.stuck)
        // 通らなかった頼みは、前の試みを邪魔しない
        XCTAssertTrue(flow.isCurrent(1))
        XCTAssertTrue(flow.advance(1, to: .session))
        flow.finish(1)
        XCTAssertFalse(flow.isStarting)
    }

    /// 録音中なら通さない（印も立てない）
    func testNoTicketWhileRecording() {
        var flow = S77WatchStart.Flow()
        let got = flow.begin(way: "button", recording: true, now: at(0))
        XCTAssertNil(got.ticket)
        XCTAssertNil(got.stuck)
        XCTAssertFalse(flow.isStarting)
    }

    /// 食い違い: 「始めている途中」の印が立ったまま戻らない（裏で起こされたときの待ちが終わらない）。
    /// 前はここで、開いても・押しても黙って何もしなかった。時間がたてば次の頼みが取って代わり、古い試みは何も触れない
    func testStuckStartIsTakenOver() {
        var flow = S77WatchStart.Flow()
        let old = flow.begin(way: "launch", recording: false, now: at(0)).ticket ?? -1
        XCTAssertTrue(flow.advance(old, to: .notice))
        XCTAssertTrue(flow.advance(old, to: .session))
        // 16 分後に本人が開いた（12/12 は起こされた 18:09 の 16 分後に開いていた）
        let next = flow.begin(way: "open", recording: false, now: at(16 * 60))
        XCTAssertEqual(next.ticket, 2)
        XCTAssertEqual(next.stuck, S77WatchStart.Stuck(way: "launch", step: .session, seconds: 16 * 60))
        // 古い試みがあとで戻ってきても、先へ進めない・印も消せない
        XCTAssertFalse(flow.isCurrent(old))
        XCTAssertFalse(flow.advance(old, to: .engine))
        flow.finish(old)
        XCTAssertTrue(flow.isStarting)
        XCTAssertTrue(flow.isCurrent(2))
        // 新しい試みは最初の段からやり直し、終われば印が戻る
        XCTAssertEqual(flow.step, .permission)
        XCTAssertTrue(flow.advance(2, to: .engine))
        flow.finish(2)
        XCTAssertFalse(flow.isStarting)
        // 終わったあとは、すぐ次の頼みが通る（印が残らない）
        XCTAssertEqual(flow.begin(way: "button", recording: false, now: at(16 * 60 + 1)).ticket, 3)
    }

    /// 取って代わるまでの待ち: 自動の頼みは 20 秒、本人がボタンを押したときは 6 秒（どちらも仮）
    func testTakeOverWaits() {
        XCTAssertEqual(S77WatchStart.stuckAfter(way: "open"), 20)
        XCTAssertEqual(S77WatchStart.stuckAfter(way: "button"), 6)
        var flow = S77WatchStart.Flow()
        _ = flow.begin(way: "launch", recording: false, now: at(0))
        XCTAssertNil(flow.begin(way: "open", recording: false, now: at(19)).ticket)
        XCTAssertNil(flow.begin(way: "button", recording: false, now: at(5)).ticket)
        let pressed = flow.begin(way: "button", recording: false, now: at(7))
        XCTAssertEqual(pressed.ticket, 2)
        XCTAssertEqual(pressed.stuck?.way, "launch")
        XCTAssertEqual(pressed.stuck?.step, .permission)
        // 取って代わった試みの待ちは、そこから数え直す
        XCTAssertNil(flow.begin(way: "open", recording: false, now: at(20)).ticket)
        XCTAssertEqual(flow.begin(way: "open", recording: false, now: at(27)).ticket, 3)
    }

    // MARK: 試みの記録

    func testEntryShape() {
        let entry = S77WatchStart.entry(time: at(0.4), way: "open", result: .engine, code: 1, domain: "WatchRecorder",
                                        front: 2, uptime: 956.6, seconds: 0.2)
        XCTAssertEqual(entry["t"] as? Int, 1_000_000)
        XCTAssertEqual(entry["w"] as? String, "open")
        XCTAssertEqual(entry["r"] as? String, "engine")
        XCTAssertEqual(entry["c"] as? Int, 1)
        XCTAssertEqual(entry["d"] as? String, "WatchRecorder")
        XCTAssertEqual(entry["fg"] as? Int, 2)
        XCTAssertEqual(entry["up"] as? Int, 957)
        XCTAssertEqual(entry["s"] as? Int, 0)
        XCTAssertNil(entry["k"])
        // 固まっていた試みには、止まっていた段が付く
        let stuck = S77WatchStart.entry(time: at(0), way: "launch", result: .stuck, step: .session, front: 0, uptime: 960, seconds: 958)
        XCTAssertEqual(stuck["r"] as? String, "stuck")
        XCTAssertEqual(stuck["k"] as? String, "session")
        XCTAssertNil(stuck["c"])
    }

    /// 同じ失敗の繰り返しは 1 つにまとめ、違う失敗・始められた回は並べる
    func testAddingMergesRepeatedFailures() {
        func failure(_ seconds: Double, way: String = "open", code: Int = 1) -> [String: Any] {
            S77WatchStart.entry(time: at(seconds), way: way, result: .engine, code: code, domain: "WatchRecorder",
                                front: 2, uptime: seconds, seconds: 0)
        }
        var list: [[String: Any]] = []
        list = S77WatchStart.adding(list, failure(0))
        list = S77WatchStart.adding(list, failure(10))
        list = S77WatchStart.adding(list, failure(20))
        XCTAssertEqual(list.count, 1)
        XCTAssertEqual(list[0]["t"] as? Int, 1_000_000)
        XCTAssertEqual(list[0]["x"] as? Int, 3)
        XCTAssertEqual(list[0]["e"] as? Int, 1_000_020)
        // 道が違う・番号が違うものは別に残す
        list = S77WatchStart.adding(list, failure(30, way: "button"))
        list = S77WatchStart.adding(list, failure(40, way: "button", code: 561_145_187))
        XCTAssertEqual(list.count, 3)
        XCTAssertNil(list[1]["x"])
        // 始められた回はまとめない
        let ok = S77WatchStart.entry(time: at(50), way: "launch", result: .ok, front: 1, uptime: 3, seconds: 3)
        list = S77WatchStart.adding(list, ok)
        list = S77WatchStart.adding(list, ok)
        XCTAssertEqual(list.count, 5)
        XCTAssertNil(list[4]["x"])
        // 12 個まで（古いものから捨てる）。形のこわれたものは捨てる
        var many: [[String: Any]] = [["w": "open"]]
        for i in 0..<20 { many = S77WatchStart.adding(many, failure(Double(i), code: i)) }
        XCTAssertEqual(many.count, S77WatchStart.limit)
        XCTAssertEqual(many.first?["c"] as? Int, 8)
        XCTAssertEqual(many.last?["c"] as? Int, 19)
    }

    /// 時計の様子から、家の PC への様子へ写す
    func testPhoneDetail() {
        let tries: [[String: Any]] = [
            S77WatchStart.entry(time: at(0), way: "launch", result: .session, code: 561_145_187, domain: "NSOSStatusErrorDomain",
                                front: 0, uptime: 0, seconds: 0),
        ]
        let detail = S77WatchStart.phoneDetail([S77WatchStart.stateKey: tries])
        let passed = detail[S77WatchStart.detailKey] as? [[String: Any]]
        XCTAssertEqual(passed?.count, 1)
        XCTAssertEqual(passed?.first?["r"] as? String, "session")
        XCTAssertEqual(passed?.first?["fg"] as? Int, 0)
        // 無ければ足さない（古い時計のアプリ）
        XCTAssertTrue(S77WatchStart.phoneDetail([:]).isEmpty)
        XCTAssertTrue(S77WatchStart.phoneDetail([S77WatchStart.stateKey: [[String: Any]]()]).isEmpty)
    }
}
