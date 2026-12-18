import XCTest
@testable import LifeLog

/// 2026-12-17（R1217EBriefCompare.swift）: 「朝のまとめ 比べる」の写しは、裏では取りに行かず、画面を開いたときだけ
final class R1217EBriefCompareTests: XCTestCase {
    func testScreenAlwaysFetches() {
        XCTAssertTrue(R1217EBriefCompare.shouldFetch(onScreen: true, background: false))
        XCTAssertTrue(R1217EBriefCompare.shouldFetch(onScreen: true, background: true))
    }

    func testBackgroundOnlyWhenSwitchedOn() {
        XCTAssertFalse(R1217EBriefCompare.shouldFetch(onScreen: false, background: false))
        XCTAssertTrue(R1217EBriefCompare.shouldFetch(onScreen: false, background: true))
    }

    func testSwitchStartsOff() {
        let d = UserDefaults.standard
        let saved = d.object(forKey: R1217EBriefCompare.backgroundKey)
        defer { d.set(saved, forKey: R1217EBriefCompare.backgroundKey) }
        d.removeObject(forKey: R1217EBriefCompare.backgroundKey)
        XCTAssertFalse(R1217EBriefCompare.inBackground)
        d.set(true, forKey: R1217EBriefCompare.backgroundKey)
        XCTAssertTrue(R1217EBriefCompare.inBackground)
    }

    func testDueEvery30Minutes() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let every: TimeInterval = 30 * 60
        XCTAssertTrue(R1217EBriefCompare.due(last: nil, now: now, every: every, force: false))
        XCTAssertFalse(R1217EBriefCompare.due(last: now.addingTimeInterval(-60), now: now, every: every, force: false))
        XCTAssertTrue(R1217EBriefCompare.due(last: now.addingTimeInterval(-60), now: now, every: every, force: true))
        XCTAssertTrue(R1217EBriefCompare.due(last: now.addingTimeInterval(-every), now: now, every: every, force: false))
    }
}
