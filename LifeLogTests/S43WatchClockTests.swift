import XCTest
@testable import LifeLog

/// s43（2026-11-30）録音中の時計の LifeLog を文字盤の代わりにする決まり。Shared/Design/S43WatchClock.swift
final class S43WatchClockTests: XCTestCase {
    private var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        return c
    }

    private func at(_ hour: Int, _ minute: Int, day: Int = 30) -> Date {
        calendar.date(from: DateComponents(year: 2026, month: 11, day: day, hour: hour, minute: minute))!
    }

    func testTimeTextIs24Hour() {
        XCTAssertEqual(S43WatchClock.timeText(at(9, 5), calendar: calendar), "9:05")
        XCTAssertEqual(S43WatchClock.timeText(at(14, 30), calendar: calendar), "14:30")
        XCTAssertEqual(S43WatchClock.timeText(at(0, 0), calendar: calendar), "0:00")
    }

    func testDateLineHasWeekday() {
        // 2026-11-30 は月曜
        XCTAssertEqual(S43WatchClock.dateLine(at(10, 0), calendar: calendar), "11/30(月)")
        XCTAssertEqual(S43WatchClock.dateLine(at(10, 0, day: 29), calendar: calendar), "11/29(日)")
    }

    func testGoHomeOnlyAfterTwoMinutesWhileRecording() {
        let left = at(10, 0)
        XCTAssertFalse(S43WatchClock.goHome(leftAt: left, now: left.addingTimeInterval(119), recording: true))
        XCTAssertTrue(S43WatchClock.goHome(leftAt: left, now: left.addingTimeInterval(120), recording: true))
        // 録音していないときは、見ていた画面のまま
        XCTAssertFalse(S43WatchClock.goHome(leftAt: left, now: left.addingTimeInterval(600), recording: false))
        // 下ろした時刻が分からないときも戻さない
        XCTAssertFalse(S43WatchClock.goHome(leftAt: nil, now: left, recording: true))
    }
}
