import XCTest
@testable import LifeLog

/// s41（2026-11-29）時計の抜けの原因の記録。Shared/Audio/S41GapTrail.swift
final class S41WatchGapTrailTests: XCTestCase {
    private var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        return c
    }

    private func at(_ hour: Int, _ minute: Int = 0, day: Int = 29) -> Double {
        calendar.date(from: DateComponents(year: 2026, month: 11, day: day, hour: hour, minute: minute))!.timeIntervalSince1970
    }

    // MARK: 1 止まりと戻り

    func testStopOpensAndCloses() {
        var list: [S41GapTrail.Stop] = []
        list = S41GapTrail.adding(list, .init(start: at(14, 15), cause: S41GapTrail.stallCause("mic")), day: "2026-11-29", calendar: calendar)
        // まだ戻っていないあいだの 2 つ目のきっかけは重ねない（最初のきっかけを残す）
        list = S41GapTrail.adding(list, .init(start: at(14, 20), cause: "route"), day: "2026-11-29", calendar: calendar)
        XCTAssertEqual(list.count, 1)
        XCTAssertEqual(list[0].cause, "stall:mic")
        XCTAssertNil(list[0].end)
        // 目印（始まり＝終わり）は止まりのあいだでも足す
        list = S41GapTrail.adding(list, .init(start: at(14, 30), end: at(14, 30), cause: S41GapTrail.Cause.guardEnded.rawValue),
                                  day: "2026-11-29", calendar: calendar)
        XCTAssertEqual(list.count, 2)
        list = S41GapTrail.closing(list, end: at(16, 5))
        XCTAssertEqual(list[0].end, at(16, 5))
        XCTAssertFalse(list[0].byUser)
        XCTAssertEqual(list[1].end, at(14, 30), "閉じた目印はそのまま")
    }

    func testStopsKeepTodayAndLimit() {
        var list: [S41GapTrail.Stop] = [.init(start: at(23, day: 28), end: at(23, 10, day: 28), cause: "int")]
        for i in 0..<60 {
            let s = at(1) + Double(i) * 60
            list = S41GapTrail.adding(list, .init(start: s, end: s + 10, cause: "route"), day: "2026-11-29", calendar: calendar)
        }
        XCTAssertEqual(list.count, S41GapTrail.stopsMax)
        XCTAssertTrue(list.allSatisfy { S41GapTrail.dayKey($0.start, calendar: calendar) == "2026-11-29" }, "昨日の分は捨てる")
        XCTAssertEqual(list.last?.start, at(1) + 59 * 60, "古いものから捨てる")
    }

    func testStopDictRoundTrip() {
        let stop = S41GapTrail.Stop(start: 100, end: 200, cause: "int:alarm", byUser: true)
        XCTAssertEqual(S41GapTrail.Stop(dict: stop.dict), stop)
        XCTAssertEqual(S41GapTrail.Stop(dict: ["s": NSNumber(value: 5), "c": "exit"])?.start, 5)
        XCTAssertNil(S41GapTrail.Stop(dict: ["s": 1]))
        XCTAssertEqual(S41GapTrail.interruptionCause(nil), "int")
        XCTAssertEqual(S41GapTrail.interruptionCause("alarm"), "int:alarm")
    }

    // MARK: 2・3 区間

    func testMergeJoinsNearSameKind() {
        let spans: [S41GapTrail.Span] = [
            .init(start: 100, end: 145, kind: "silent"), .init(start: 200, end: 245, kind: "silent"),
            .init(start: 250, end: 295, kind: "novoice"), .init(start: 1000, end: 1045, kind: "silent"),
        ]
        let merged = S41GapTrail.merged(spans)
        XCTAssertEqual(merged, [.init(start: 100, end: 245, kind: "silent"), .init(start: 250, end: 295, kind: "novoice"),
                                .init(start: 1000, end: 1045, kind: "silent")])
        // 上限を超えたら古いものから
        let many = (0..<150).map { S41GapTrail.Span(start: Double($0) * 1000, end: Double($0) * 1000 + 10) }
        XCTAssertEqual(S41GapTrail.merged(many).count, S41GapTrail.spansMax)
        XCTAssertEqual(S41GapTrail.merged(many).first?.start, 50 * 1000)
    }

    func testSpanArrayRoundTrip() {
        let span = S41GapTrail.Span(start: 10, end: 20, kind: "silent")
        XCTAssertEqual(S41GapTrail.Span(array: span.array), span)
        XCTAssertEqual(S41GapTrail.Span(array: [NSNumber(value: 1), NSNumber(value: 2)]), .init(start: 1, end: 2))
        XCTAssertNil(S41GapTrail.Span(array: [1]))
        XCTAssertTrue(S41GapTrail.keepsRest(start: 0, end: 60))
        XCTAssertFalse(S41GapTrail.keepsRest(start: 0, end: 59))
    }

    func testDelaySummary() {
        XCTAssertNil(S41GapTrail.delay([]))
        let d = S41GapTrail.delay([30, 10, 20, 700, -5])!
        XCTAssertEqual(d.count, 5)
        XCTAssertEqual(d.median, 20)
        XCTAssertEqual(d.max, 700)
        XCTAssertEqual(d.late, 1)
        XCTAssertEqual(S41GapTrail.delay([10, 20])!.median, 15)
    }

    func testPhoneStateFromLedger() {
        let day = Date(timeIntervalSince1970: at(10))
        let items: [S41GapTrail.LedgerItem] = [
            .init(start: day, end: day.addingTimeInterval(45), received: day.addingTimeInterval(75), transcribed: day, lines: 3),
            .init(start: day.addingTimeInterval(45), end: day.addingTimeInterval(90), received: day.addingTimeInterval(800),
                  transcribed: day, lines: 0),
            .init(start: day.addingTimeInterval(-86400), end: nil, received: day, transcribed: day, lines: 0),
        ]
        let state = S41GapTrail.phoneState(items, day: "2026-11-29", calendar: calendar)
        let delay = state["delay"] as? [String: Any]
        XCTAssertEqual(delay?["n"] as? Int, 2)
        XCTAssertEqual(delay?["late"] as? Int, 1)
        XCTAssertEqual(state["emptyN"] as? Int, 1, "昨日の分は数えない")
        XCTAssertEqual((state["empty"] as? [[Any]])?.count, 1)
        XCTAssertTrue(S41GapTrail.phoneState([], day: "2026-11-29", calendar: calendar).isEmpty)
    }

    // MARK: 4 前面・裏

    func testPhasesSkipRepeatsAndLimit() {
        var list: [S41GapTrail.Phase] = []
        let base = at(9)
        list = S41GapTrail.adding(list, .init(time: base, phase: "b", recording: true, dimmed: true, guarding: false),
                                  day: "2026-11-29", calendar: calendar)
        list = S41GapTrail.adding(list, .init(time: base + 5, phase: "b", recording: true, dimmed: true, guarding: false),
                                  day: "2026-11-29", calendar: calendar)
        XCTAssertEqual(list.count, 1, "すぐ前と同じ段階は足さない")
        list = S41GapTrail.adding(list, .init(time: base + 60, phase: "a", recording: true, dimmed: nil, guarding: true),
                                  day: "2026-11-29", calendar: calendar)
        XCTAssertEqual(list.count, 2)
        for i in 0..<120 {
            list = S41GapTrail.adding(list, .init(time: base + 100 + Double(i), phase: i % 2 == 0 ? "i" : "a", recording: false,
                                                  dimmed: false, guarding: false), day: "2026-11-29", calendar: calendar)
        }
        XCTAssertEqual(list.count, S41GapTrail.phasesMax)
        let arr = S41GapTrail.Phase(time: 1, phase: "a", recording: true, dimmed: nil, guarding: true).array
        XCTAssertEqual(S41GapTrail.phase(array: arr), .init(time: 1, phase: "a", recording: true, dimmed: nil, guarding: true))
        XCTAssertEqual(S41GapTrail.phaseCode(active: false, inactive: true), "i")
        XCTAssertEqual(S41GapTrail.phaseCode(active: false, inactive: false), "b")
    }

    // MARK: iPhone → 家の PC（入れ子を浅く）

    func testPhoneDetailFlattens() {
        let context: [String: Any] = [S41GapTrail.contextKey: ["stops": [["s": 1.0, "c": "exit"]], "unsentN": 3]]
        let detail = S41GapTrail.phoneDetail(context)
        XCTAssertNotNil(detail["watchS41Stops"])
        XCTAssertEqual(detail["watchS41UnsentN"] as? Int, 3)
        XCTAssertTrue(S41GapTrail.phoneDetail([:]).isEmpty, "古い時計（鍵が無い）では足さない")
        XCTAssertEqual(Set(S41GapTrail.flattened(["delay": 1, "emptyN": 2], prefix: S41GapTrail.phoneStateKey).keys),
                       ["s41PhoneDelay", "s41PhoneEmptyN"])
    }
}
