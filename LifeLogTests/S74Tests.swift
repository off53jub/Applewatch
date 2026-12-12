import XCTest
@testable import LifeLog

/// s74（2026-12-12）録音していない時の電池の点と、朝に戻す道の試しの記録。Shared/Audio/S74WatchBattery.swift
final class S74Tests: XCTestCase {
    private let h = 3600.0

    private func at(_ seconds: Double) -> Date { Date(timeIntervalSince1970: seconds) }

    func testAddingKeepsShapeAndLimit() {
        var events: [[Double]] = []
        events = S74WatchBattery.adding(events, time: at(1_000_000.4), level: 0.853, kind: .stopped, charging: false, lowPower: true)
        // [時刻, 0〜1, 種類, 充電中, 低電力]
        XCTAssertEqual(events, [[1_000_000, 0.85, 2, 0, 1]])
        for i in 1...60 {
            events = S74WatchBattery.adding(events, time: at(1_000_000 + Double(i) * h), level: 0.5, kind: .idle, charging: true, lowPower: false)
        }
        XCTAssertEqual(events.count, S74WatchBattery.limit)
        XCTAssertEqual(events.last, [1_000_000 + 60 * h, 0.5, 3, 1, 0])
        // 形のこわれた点は捨てる
        XCTAssertEqual(S74WatchBattery.adding([[1, 2]], time: at(10), level: 1, kind: .started, charging: false, lowPower: false),
                       [[10, 1, 1, 0, 0]])
    }

    func testIdleDue() {
        XCTAssertTrue(S74WatchBattery.idleDue([], now: at(100)))
        let events: [[Double]] = [[1_000_000, 0.8, 2, 0, 0]]
        XCTAssertFalse(S74WatchBattery.idleDue(events, now: at(1_000_000 + 1800)))
        // 裏の更新は少し早く来ることがあるので、2 分早くても足す
        XCTAssertTrue(S74WatchBattery.idleDue(events, now: at(1_000_000 + h - 60)))
        XCTAssertTrue(S74WatchBattery.idleDue(events, now: at(1_000_000 + 2 * h)))
    }

    func testIdleDrainCountsOnlyNotRecordingSpans() {
        let events: [[Double]] = [
            [0, 1.00, 1, 0, 0],          // 始めた
            [2 * h, 0.88, 2, 0, 0],      // 止めた（録音中の 2 時間は数えない）
            [3 * h, 0.87, 3, 0, 0],      // 録音していない 1 時間: 1%
            [4 * h, 0.85, 3, 0, 0],      // 録音していない 1 時間: 2%
            [5 * h, 0.84, 1, 0, 0],      // 始めるまでの 1 時間: 1%
            [6 * h, 0.78, 2, 0, 0],      // 録音中は数えない
            [7 * h, 0.90, 3, 1, 0],      // 充電中は数えない
            [8 * h, 0.95, 3, 1, 0],
            [14 * h, 0.90, 3, 0, 0],     // 3 時間より離れた区間は数えない
        ]
        XCTAssertEqual(S74WatchBattery.idleDrainPerHour(events), 1.3)
        // 合わせて 1 時間に満たなければ nil
        XCTAssertNil(S74WatchBattery.idleDrainPerHour([[0, 1, 2, 0, 0], [1800, 0.99, 1, 0, 0]]))
        XCTAssertNil(S74WatchBattery.idleDrainPerHour([]))
    }

    func testPhoneDetail() {
        let events: [[Double]] = [[1_000_000, 0.8, 2, 0, 0]]
        let trial = ["1000000|woke|background"]
        let detail = S74WatchBattery.phoneDetail([S74WatchBattery.eventsKey: events, S74Wake.trialKey: trial])
        XCTAssertEqual(detail[S74WatchBattery.detailKey] as? [[Double]], events)
        XCTAssertEqual(detail[S74Wake.trialDetailKey] as? [String], trial)
        // WatchConnectivity が NSNumber で渡してきても読める
        let numbers: [[NSNumber]] = [[1_000_000, 0.8, 2, 0, 0]]
        XCTAssertEqual(S74WatchBattery.phoneDetail([S74WatchBattery.eventsKey: numbers])[S74WatchBattery.detailKey] as? [[Double]], events)
        XCTAssertTrue(S74WatchBattery.phoneDetail([:]).isEmpty)
        XCTAssertTrue(S74WatchBattery.phoneDetail([S74WatchBattery.eventsKey: [[Double]]()]).isEmpty)
    }

    func testTrialLogParseAndLimit() {
        let entry = S74Wake.entry("bg", "ng:a|b", now: at(1_000_000))
        XCTAssertEqual(entry, "1000000|bg|ng:a|b")
        let parsed = S74Wake.parse(entry)
        XCTAssertEqual(parsed?.at, 1_000_000)
        XCTAssertEqual(parsed?.code, "bg")
        XCTAssertEqual(parsed?.detail, "ng:a|b")
        XCTAssertNil(S74Wake.parse("こわれた行"))
        var log: [String] = []
        for i in 0..<40 { log = S74Wake.adding(log, S74Wake.entry("woke", "background", now: at(Double(i)))) }
        XCTAssertEqual(log.count, S74Wake.logLimit)
        XCTAssertEqual(S74Wake.lastTrialAt(log), 39)
    }

    func testTrialOutcomeAndSummary() {
        XCTAssertNil(S74Wake.outcome([]))
        XCTAssertNil(S74Wake.summary([]))
        // 道 1: その場で始められた
        let direct = ["100|woke|background", "100|auth|ok", "101|bridge|ok", "102|bg|ok", "102|end|2"]
        XCTAssertEqual(S74Wake.outcome(direct), "bg")
        XCTAssertEqual(S74Wake.summary(direct), "起きた（裏） → 橋 ○ → その場で録音 ○ → 橋は 2 秒")
        // 道 2: 手首を上げて始まった（前の試しの行は見ない）
        let wrist = direct + ["200|woke|background", "200|auth|ok", "201|bridge|ok", "202|bg|ng:だめ", "230|fg|ok:28", "230|end|30"]
        XCTAssertEqual(S74Wake.outcome(wrist), "fg")
        XCTAssertEqual(S74Wake.summary(wrist), "起きた（裏） → 橋 ○ → その場で録音 × → 手首を上げて録音 ○（28 秒後） → 橋は 30 秒")
        XCTAssertEqual(S74Wake.lastTrialAt(wrist), 200)
        // 道 3: どちらもだめ
        let none = ["300|woke|background", "300|auth|none", "301|bg|ng:だめ", "301|giveup|nobridge"]
        XCTAssertEqual(S74Wake.outcome(none), "none")
        XCTAssertEqual(S74Wake.summary(none), "起きた（裏） → ヘルスケアの許可がない → その場で録音 × → 橋が無いので知らせを出した")
        // 途中・何もしなかった
        XCTAssertEqual(S74Wake.outcome(["400|woke|active", "400|auth|ok", "401|bridge|ok", "402|bg|ng:だめ"]), "running")
        XCTAssertEqual(S74Wake.outcome(["500|woke|active", "500|skip|recording"]), "skip")
        XCTAssertEqual(S74Wake.summary(["500|woke|active", "500|skip|recording"]), "起きた（前に出ていた） → もう録音中だったので何もしない")
    }
}
