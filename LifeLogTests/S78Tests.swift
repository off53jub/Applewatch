import XCTest
@testable import LifeLog

/// s78（2026-12-13）時計が区切りを溜めているあいだは、「時計の録音が届いていません」を 30 分（仮）待つ。LifeLog/S78WatchHold.swift
final class S78Tests: XCTestCase {
    /// 溜めていないとき・分からないとき（古い時計）は、前と同じ 10 分
    func testNotHoldingKeepsTenMinutes() {
        XCTAssertEqual(S78WatchHold.silence(holding: false), S21Rules.watchQuiet)
        XCTAssertEqual(S78WatchHold.silence(holding: nil), S21Rules.watchQuiet)
        XCTAssertEqual(S21Rules.watchQuiet, 600)
    }

    /// 溜めているあいだは 30 分
    func testHoldingWaitsThirtyMinutes() {
        XCTAssertEqual(S78WatchHold.silence(holding: true), S78WatchHold.holdingQuiet)
        XCTAssertGreaterThan(S78WatchHold.silence(holding: true), S78WatchHold.silence(holding: false))
    }

    /// 溜めているあいだの待ちは、時計が iPhone を起こす間（外出中は 10 分に 1 回まで）より十分に長い
    func testHoldingWaitIsLongerThanWakeGap() {
        XCTAssertGreaterThanOrEqual(S78WatchHold.holdingQuiet, S39WatchPower.wakeGapAway * 3)
    }

    /// 知らせの本文は待ちの分を言う（10 分のときは前と同じ文）
    func testBodySaysTheWait() {
        XCTAssertEqual(S78WatchHold.body(wait: 600),
                       "10分以上、時計の LifeLog から知らせがありません。時計の電池や LifeLog を確かめてください（iPhone から離れているだけなら、そのままで大丈夫です）。")
        XCTAssertTrue(S78WatchHold.body(wait: 1800).hasPrefix("30分以上、"))
        // 溜めているあいだは「わざと送っていないが長すぎる」と言い、電池を疑わせない
        let held = S78WatchHold.body(wait: 1800, holding: true)
        XCTAssertTrue(held.hasPrefix("30分以上、"))
        XCTAssertTrue(held.contains("あとでまとめて送るあいだ"))
        XCTAssertFalse(held.contains("電池"))
    }

    /// 届いた様子で覚えた値を、知らせの予約も読む（読む元が 2 つあって待ちがずれていた。2026-12-14）
    func testHoldingNowReadsTheLastNotedState() throws {
        let suite = "S78Tests.\(UUID().uuidString)"
        let d = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { d.removePersistentDomain(forName: suite) }
        S78WatchHold.note(true, defaults: d)
        XCTAssertEqual(S78WatchHold.holdingNow(defaults: d), true)
        XCTAssertEqual(S78WatchHold.silence(holding: S78WatchHold.holdingNow(defaults: d)), S78WatchHold.holdingQuiet)
        S78WatchHold.note(nil, defaults: d)   // 鍵を送らない古い時計は「溜めていない」＝前と同じ 10 分
        XCTAssertEqual(S78WatchHold.silence(holding: S78WatchHold.holdingNow(defaults: d)), S21Rules.watchQuiet)
    }
}
