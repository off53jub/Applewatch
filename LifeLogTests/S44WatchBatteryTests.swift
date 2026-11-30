import XCTest
@testable import LifeLog

/// s44（2026-12-01）1 時間の電池の見本に「低電力モード」の印を足す。Shared/Audio/S44WatchBattery.swift
final class S44WatchBatteryTests: XCTestCase {
    func testMarkingLastAddsSixthAfterS39() {
        let added = HolidayRules.addingSample([], time: Date(timeIntervalSince1970: 1_000_000), level: 0.8,
                                              holding: false, charging: false)
        let s39 = S39WatchPower.markingLast(added, saving: true)
        let marked = S44WatchBattery.markingLast(s39, lowPower: true)
        XCTAssertEqual(marked.last?.count, 6)
        // 前の 5 つは変えない
        XCTAssertEqual(Array(marked.last!.prefix(5)), s39.last!)
        XCTAssertEqual(marked.last?[S44WatchBattery.lowPowerIndex], 1)
        // もう印がある見本・5 つ目まで無い見本には足さない
        XCTAssertEqual(S44WatchBattery.markingLast(marked, lowPower: false), marked)
        XCTAssertEqual(S44WatchBattery.markingLast(added, lowPower: false), added)
    }

    func testDrainPerHourSplitsByLowPower() {
        let h = 3600.0
        // [時刻, 残り, 溜めていた, 充電中, 外出の省電力, 低電力]
        let samples: [[Double]] = [
            [0, 1.00, 0, 0, 0, 0],
            [h, 0.94, 0, 0, 0, 0],      // ふだんの 1 時間: 6%
            [2 * h, 0.89, 0, 0, 0, 1],  // 印が変わる区間は数えない
            [3 * h, 0.85, 0, 0, 0, 1],  // 低電力の 1 時間: 4%
            [4 * h, 0.90, 0, 1, 0, 1],  // 充電中は数えない
            [5 * h, 0.85, 0, 0, 0, 1],
        ]
        XCTAssertEqual(S44WatchBattery.drainPerHour(samples, lowPower: false), 6)
        XCTAssertEqual(S44WatchBattery.drainPerHour(samples, lowPower: true), 4)
        // 印の無い古い見本（5 つまで）は数えない
        let old: [[Double]] = [[0, 1.0, 0, 0, 0], [h, 0.9, 0, 0, 0]]
        XCTAssertNil(S44WatchBattery.drainPerHour(old, lowPower: false))
    }
}
