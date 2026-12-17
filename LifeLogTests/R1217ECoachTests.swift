import XCTest
@testable import LifeLog

/// 2026-12-17（R1217ECoach.swift）: 今夜のコーチの写しは、裏では取りに行かず、話し方の振り返りを開いたときだけ
final class R1217ECoachTests: XCTestCase {
    func testScreenAlwaysWantsCoach() {
        XCTAssertTrue(R1217ECoach.wantsCoach(onScreen: true, background: false))
        XCTAssertTrue(R1217ECoach.wantsCoach(onScreen: true, background: true))
    }

    func testBackgroundOnlyWhenSwitchedOn() {
        XCTAssertFalse(R1217ECoach.wantsCoach(onScreen: false, background: false))
        XCTAssertTrue(R1217ECoach.wantsCoach(onScreen: false, background: true))
    }

    func testSwitchStartsOff() {
        let d = UserDefaults.standard
        let saved = d.object(forKey: R1217ECoach.backgroundKey)
        defer { d.set(saved, forKey: R1217ECoach.backgroundKey) }
        d.removeObject(forKey: R1217ECoach.backgroundKey)
        XCTAssertFalse(R1217ECoach.inBackground)
        d.set(true, forKey: R1217ECoach.backgroundKey)
        XCTAssertTrue(R1217ECoach.inBackground)
    }

    func testDueEvery30Minutes() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let every: TimeInterval = 30 * 60
        XCTAssertTrue(R1217ECoach.due(last: nil, now: now, every: every, force: false))
        XCTAssertFalse(R1217ECoach.due(last: now.addingTimeInterval(-60), now: now, every: every, force: false))
        XCTAssertTrue(R1217ECoach.due(last: now.addingTimeInterval(-60), now: now, every: every, force: true))
        XCTAssertTrue(R1217ECoach.due(last: now.addingTimeInterval(-every), now: now, every: every, force: false))
    }
}
