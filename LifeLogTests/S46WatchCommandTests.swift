import XCTest
@testable import LifeLog

/// s46（2026-12-01）iPhone のショートカットから時計の録音をオン・オフする頼み。Shared/Audio/S46WatchCommand.swift
final class S46WatchCommandTests: XCTestCase {
    func testDecideReadsFreshCommand() {
        let now = Date(timeIntervalSince1970: 2_000_000)
        XCTAssertEqual(S46WatchCommand.decide(S46WatchCommand.message(on: true, now: now), now: now), true)
        XCTAssertEqual(S46WatchCommand.decide(S46WatchCommand.message(on: false, now: now), now: now.addingTimeInterval(599)), false)
    }

    func testDecideDropsOldOrBrokenCommand() {
        let now = Date(timeIntervalSince1970: 2_000_000)
        // 10 分より前の頼みは、遅れて届いても捨てる
        XCTAssertNil(S46WatchCommand.decide(S46WatchCommand.message(on: true, now: now), now: now.addingTimeInterval(601)))
        // 未来すぎる（時計のずれが 1 分より大きい）
        XCTAssertNil(S46WatchCommand.decide(S46WatchCommand.message(on: true, now: now.addingTimeInterval(120)), now: now))
        // 時刻が無い・頼みが無い・ほかの頼み
        XCTAssertNil(S46WatchCommand.decide([S46WatchCommand.recordKey: true], now: now))
        XCTAssertNil(S46WatchCommand.decide([:], now: now))
        XCTAssertNil(S46WatchCommand.decide(["alert": "x"], now: now))
    }
}
