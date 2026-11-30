import XCTest
@testable import LifeLog

/// s44（2026-12-01）時計のマイクを最初から 16kHz で受ける・1 時間の電池の見本に印を 2 つ足す。Shared/Audio/S44WatchMic.swift
final class S44WatchMicTests: XCTestCase {
    func testPreferredRateOnlyWhenOn() {
        XCTAssertEqual(S44WatchMic.preferredRate(on: true), 16_000)
        XCTAssertNil(S44WatchMic.preferredRate(on: false))
    }

    func testIs16k() {
        XCTAssertTrue(S44WatchMic.is16k(16_000))
        XCTAssertFalse(S44WatchMic.is16k(48_000))
        // まだ届いていない（0）・分からないときは 16kHz と言わない
        XCTAssertFalse(S44WatchMic.is16k(0))
        XCTAssertFalse(S44WatchMic.is16k(nil))
    }

    func testDefaultIsOnAndTravelsWithS39Settings() {
        let defaults = UserDefaults(suiteName: "S44WatchMicTests.phone")!
        defaults.removePersistentDomain(forName: "S44WatchMicTests.phone")
        XCTAssertTrue(S44WatchMic.isOn(defaults: defaults))
        defaults.set(false, forKey: S44WatchMic.onKey)
        var context: [String: Any] = [:]
        S39WatchPower.addSettings(to: &context, defaults: defaults)
        XCTAssertEqual(context[S44WatchMic.onKey] as? Bool, false)
        let watch = UserDefaults(suiteName: "S44WatchMicTests.watch")!
        watch.removePersistentDomain(forName: "S44WatchMicTests.watch")
        S39WatchPower.readSettings(context, defaults: watch)
        XCTAssertFalse(S44WatchMic.isOn(defaults: watch))
    }

    func testMarkingLastAddsTwoAfterS39() {
        let added = HolidayRules.addingSample([], time: Date(timeIntervalSince1970: 1_000_000), level: 0.8,
                                              holding: false, charging: false)
        let s39 = S39WatchPower.markingLast(added, saving: true)
        let marked = S44WatchMic.markingLast(s39, lowPower: true, mic16k: false)
        XCTAssertEqual(marked.last?.count, 7)
        // 前の 5 つは変えない
        XCTAssertEqual(Array(marked.last!.prefix(5)), s39.last!)
        XCTAssertEqual(marked.last?[S44WatchMic.lowPowerIndex], 1)
        XCTAssertEqual(marked.last?[S44WatchMic.mic16kIndex], 0)
        // もう印がある見本・5 つ目まで無い見本には足さない
        XCTAssertEqual(S44WatchMic.markingLast(marked, lowPower: false, mic16k: true), marked)
        XCTAssertEqual(S44WatchMic.markingLast(added, lowPower: false, mic16k: true), added)
    }

    func testDrainPerHourSplitsByMark() {
        let h = 3600.0
        // [時刻, 残り, 溜めていた, 充電中, 外出の省電力, 低電力, 16kHz]
        let samples: [[Double]] = [
            [0, 1.00, 0, 0, 0, 0, 0],
            [h, 0.94, 0, 0, 0, 0, 0],      // 16kHz でない 1 時間: 6%
            [2 * h, 0.89, 0, 0, 0, 0, 1],  // 印が変わる区間は数えない
            [3 * h, 0.84, 0, 0, 0, 0, 1],  // 16kHz の 1 時間: 5%
            [4 * h, 0.90, 0, 1, 0, 0, 1],  // 充電中は数えない
            [5 * h, 0.85, 0, 0, 0, 0, 1],
        ]
        XCTAssertEqual(S44WatchMic.drainPerHour(samples, index: S44WatchMic.mic16kIndex, on: false), 6)
        XCTAssertEqual(S44WatchMic.drainPerHour(samples, index: S44WatchMic.mic16kIndex, on: true), 5)
        // 印の無い古い見本（5 つまで）は数えない
        let old: [[Double]] = [[0, 1.0, 0, 0, 0], [h, 0.9, 0, 0, 0]]
        XCTAssertNil(S44WatchMic.drainPerHour(old, index: S44WatchMic.lowPowerIndex, on: false))
    }
}
