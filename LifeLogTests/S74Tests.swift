import XCTest
@testable import LifeLog

/// s74（2026-12-12）録音していない時の電池の点。Shared/Audio/S74WatchBattery.swift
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
        let detail = S74WatchBattery.phoneDetail([S74WatchBattery.eventsKey: events])
        XCTAssertEqual(detail[S74WatchBattery.detailKey] as? [[Double]], events)
        // WatchConnectivity が NSNumber で渡してきても読める
        let numbers: [[NSNumber]] = [[1_000_000, 0.8, 2, 0, 0]]
        XCTAssertEqual(S74WatchBattery.phoneDetail([S74WatchBattery.eventsKey: numbers])[S74WatchBattery.detailKey] as? [[Double]], events)
        XCTAssertTrue(S74WatchBattery.phoneDetail([:]).isEmpty)
        XCTAssertTrue(S74WatchBattery.phoneDetail([S74WatchBattery.eventsKey: [[Double]]()]).isEmpty)
    }
}
