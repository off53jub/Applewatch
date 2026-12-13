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
        XCTAssertEqual(S78WatchHold.silence(holding: true), 30 * 60)
    }

    /// 溜めているあいだの待ちは、時計が iPhone を起こす間（外出中は 10 分に 1 回まで）より十分に長い
    func testHoldingWaitIsLongerThanWakeGap() {
        XCTAssertGreaterThanOrEqual(S78WatchHold.holdingQuiet, S39WatchPower.wakeGapAway * 3)
        // 前の 10 分は、起こす間と同じ長さだった（だから録れていても出ていた）
        XCTAssertEqual(S21Rules.watchQuiet, S39WatchPower.wakeGapAway)
    }

    /// 知らせの本文は待ちの分を言う（10 分のときは前と同じ文）
    func testBodySaysTheWait() {
        XCTAssertEqual(S78WatchHold.body(wait: 600),
                       "10分以上、時計の LifeLog から知らせがありません。時計の電池や LifeLog を確かめてください（iPhone から離れているだけなら、そのままで大丈夫です）。")
        XCTAssertTrue(S78WatchHold.body(wait: 1800).hasPrefix("30分以上、"))
    }
}
