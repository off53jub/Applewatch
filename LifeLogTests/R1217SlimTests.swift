import XCTest
@testable import LifeLog

/// 2026-12-17（R1217Slim.swift）: 見る所を絞る。消すものは無く、奥へ下げるだけ
final class R1217SlimTests: XCTestCase {
    private func plans() -> [R1215TodayPlan] {
        var out: [R1215TodayPlan] = []
        for part in [DayPart.morning, .day, .night] {
            let base = S24Today.layout(fold: true, part: part)
            out.append(R1215Today.plan(top: base.top, more: base.more))
        }
        return out
    }

    // MARK: 絞るのは 4 つ＋奥のときだけ

    func testActiveOnlyWithNewTabs() {
        XCTAssertTrue(R1217Slim.active(true, tabs: true))
        XCTAssertFalse(R1217Slim.active(true, tabs: false))
        XCTAssertFalse(R1217Slim.active(false, tabs: true))
    }

    // MARK: 歯車

    func testGearOnlyInDeepWhenSlim() {
        XCTAssertTrue(R1217Slim.showsGear(slim: true, deep: true))
        XCTAssertFalse(R1217Slim.showsGear(slim: true, deep: false))
        XCTAssertTrue(R1217Slim.showsGear(slim: false, deep: false))
        XCTAssertTrue(R1217Slim.showsGear(slim: false, deep: true))
    }

    // MARK: 今日

    func testTodayDropsMoreRowButKeepsItsContents() {
        for plan in plans() {
            let slim = R1217Slim.todayPlan(plan, slim: true)
            XCTAssertFalse(slim.all.contains(.more))
            XCTAssertEqual(slim.more, plan.more, "畳んだ中身は奥で見せるので、そのまま残す")
            XCTAssertEqual(slim.frames.map(\.frame), plan.frames.map(\.frame), "枠は 3 つのまま")
            // 「ほかのカード」の行のほかは、何も落としていない
            XCTAssertEqual(Set(slim.all), Set(plan.all).subtracting([.more]))
        }
    }

    func testTodayUnchangedWhenOff() {
        for plan in plans() {
            XCTAssertEqual(R1217Slim.todayPlan(plan, slim: false), plan)
        }
    }

    func testActionFrameStillThere() {
        for plan in plans() {
            let slim = R1217Slim.todayPlan(plan, slim: true)
            XCTAssertEqual(slim.items(.action), plan.items(.action), "本人の対応が要ることは今日に残す")
        }
    }

    // MARK: 設定

    func testSettingsDropsActNowOnlyWhenSlim() {
        let check = R1215Settings.blocks(check: true, simple: true)
        XCTAssertTrue(check.contains(.actNow))
        let slim = R1217Slim.settingsBlocks(check, slim: true)
        XCTAssertFalse(slim.contains(.actNow))
        XCTAssertEqual(slim.first, .picker)
        XCTAssertEqual(slim.count, check.count - 1)
        XCTAssertEqual(R1217Slim.settingsBlocks(check, slim: false), check)
        let setup = R1215Settings.blocks(check: false, simple: true)
        XCTAssertEqual(R1217Slim.settingsBlocks(setup, slim: true), setup, "設定の側は変えない")
    }

    // MARK: 奥

    func testAllCountAddsGroupsAndRest() {
        XCTAssertEqual(R1217Slim.allCount(groups: [3, 4, 0], rest: 5), 12)
        XCTAssertEqual(R1217Slim.allCount(groups: [], rest: 0), 0)
    }
}
