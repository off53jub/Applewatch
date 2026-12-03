import XCTest
@testable import LifeLog

/// s52（2026-12-04）録音中の文字盤を「細針」にする決まり。Shared/Design/S52WatchHands.swift
final class S52WatchHandsTests: XCTestCase {
    private var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        return c
    }

    private func at(_ hour: Int, _ minute: Int, _ second: Int = 0) -> Date {
        calendar.date(from: DateComponents(year: 2026, month: 12, day: 4, hour: hour, minute: minute, second: second))!
    }

    func testTwelveOClockIsStraightUp() {
        XCTAssertEqual(S52WatchHands.angles(at(0, 0), seconds: true, calendar: calendar),
                       .init(hour: 0, minute: 0, second: 0))
        // 24 時間の午後も 12 時間の文字盤に乗る
        XCTAssertEqual(S52WatchHands.angles(at(12, 0), seconds: true, calendar: calendar).hour, 0)
    }

    func testHandsMoveBetweenMarks() {
        // 3:30:30 → 時針は 3 と 4 のあいだ、分針は 6 を少し過ぎ、秒針は 6
        let a = S52WatchHands.angles(at(15, 30, 30), seconds: true, calendar: calendar)
        XCTAssertEqual(a.hour, 105.25, accuracy: 0.001)
        XCTAssertEqual(a.minute, 183, accuracy: 0.001)
        XCTAssertEqual(a.second, 180, accuracy: 0.001)
    }

    func testDimmedStopsAtTheMinute() {
        // 手首を下ろしているあいだ（秒なし）は分の頭で止め、秒針は 0
        let a = S52WatchHands.angles(at(9, 5, 45), seconds: false, calendar: calendar)
        XCTAssertEqual(a.minute, 30, accuracy: 0.001)
        XCTAssertEqual(a.hour, 272.5, accuracy: 0.001)
        XCTAssertEqual(a.second, 0)
    }

    func testTicksAreTwelveWithFourLong() {
        XCTAssertEqual(S52WatchHands.ticks.count, 12)
        XCTAssertEqual(S52WatchHands.ticks.filter { $0.long }.map { $0.angle }, [0, 90, 180, 270])
    }

    func testPointGoesClockwiseFromTop() {
        let up = S52WatchHands.point(angle: 0, length: 10)
        XCTAssertEqual(up.x, 0, accuracy: 0.0001)
        XCTAssertEqual(up.y, -10, accuracy: 0.0001)
        let right = S52WatchHands.point(angle: 90, length: 10)
        XCTAssertEqual(right.x, 10, accuracy: 0.0001)
        XCTAssertEqual(right.y, 0, accuracy: 0.0001)
    }

    func testHandsFitInsideTheTicks() {
        XCTAssertLessThan(S52WatchHands.hourLength, S52WatchHands.minuteLength)
        // 秒針の先は長い目盛りの内側で止める
        XCTAssertLessThan(S52WatchHands.secondLength, S52WatchHands.tickOuter - S52WatchHands.tickLong)
    }
}
