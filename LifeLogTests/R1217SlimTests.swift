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
            XCTAssertEqual(slim.frames.map(\.frame), plan.frames.map(\.frame), "枠は 3 つのまま")
            // 「ほかのカード」の行のほかは、何も落としていない（今日の枠か、奥の「今日のほかのカード」のどちらかにある）
            XCTAssertEqual(Set(slim.all), Set(plan.all).subtracting([.more]))
            XCTAssertEqual(slim.all.count, Set(slim.all).count, "同じものを 2 回出さない")
        }
    }

    func testNoticeCardsStayOnToday() {
        let plan = R1215Today.plan(top: [.hero, .answer, .ask, .alerts],
                                   more: [.nightMood, .morningBrief, .holiday, .promises, .knowMe, .oneYearAgo, .checkups])
        let slim = R1217Slim.todayPlan(plan, slim: true)
        for card in R1217Slim.noticeCards {
            XCTAssertTrue(slim.items(.next).contains(.card(card)), "知らせから来るカードは今日に残す: \(card)")
            XCTAssertFalse(slim.more.contains(.card(card)))
        }
        XCTAssertTrue(slim.more.contains(.card(.oneYearAgo)))
        XCTAssertTrue(slim.more.contains(.card(.checkups)))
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

    // MARK: 歯車の場所の文

    func testGearTextFollowsSlim() {
        XCTAssertEqual(R1217Slim.gearWhere(true), "奥の右上の歯車")
        XCTAssertEqual(R1217Slim.gearWhere(false), "右上の歯車")
        XCTAssertTrue(R1214cHelp.tabLines(fourPlusDeep: true, slim: true).contains { $0.contains("奥の右上の歯車") })
        XCTAssertFalse(R1214cHelp.tabLines(fourPlusDeep: true, slim: false).contains { $0.contains("奥の右上の歯車") })
        XCTAssertFalse(R1214cHelp.tabLines(fourPlusDeep: false, slim: true).contains { $0.contains("奥の右上の歯車") }, "奥が無いときは絞らない")
    }

    // MARK: 撮影の引数

    func testDemoArgument() {
        XCTAssertTrue(R1217Slim.demoValue(arguments: ["-screenshotDemo"]))
        XCTAssertFalse(R1217Slim.demoValue(arguments: ["-screenshotDemo", "-r1217SlimOff"]))
    }

    // MARK: 奥

    func testAllCountAddsGroupsAndRest() {
        XCTAssertEqual(R1217Slim.allCount(groups: [3, 4, 0], rest: 5), 12)
        XCTAssertEqual(R1217Slim.allCount(groups: [], rest: 0), 0)
    }
}
