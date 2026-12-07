import XCTest
@testable import LifeLog

/// s64: 奥の「よく開くもの」と「ほか」・設定を見るだけで閉じた数（S64Rules.swift）。数はすべて作りもの
final class S64Tests: XCTestCase {
    private let today = Date(timeIntervalSince1970: 1_796_600_000)

    private func key(_ back: Int) -> String {
        S64Layout.dayKey(S64Layout.daysBefore(back, from: today))
    }

    /// days 日ぶん何かを数えた日を作り、今日に screen.* の数を置く
    private func tally(days: Int, screens: [String: Int]) -> [String: [String: Int]] {
        var out: [String: [String: Int]] = [:]
        for back in 0..<days { out[key(back)] = ["s20.review.answered": 1] }
        for (name, n) in screens { out[key(0), default: [:]]["screen." + name] = n }
        return out
    }

    private func seenAll(_ back: Int) -> [String: String] {
        Dictionary(uniqueKeysWithValues: S33AWhere.entries.map { ($0.id, key(back)) })
    }

    // MARK: - よく開くもの

    func testTopIsFiveMostOpenedWithoutBottomAndSettings() {
        let days = tally(days: 10, screens: [
            "today": 50, "settings": 40, "detailedSettings": 30, "s30w": 20, "taskBook": 20, "s36aPeople": 20, "s36aDeep": 20,
            "lookBack": 9, "workDigest": 8, "vocabulary": 7, "accuracy": 6, "money": 5, "misheard": 4,
        ])
        let top = S64Layout.top(days: days, toc: S33AWhere.toc(), today: today)
        XCTAssertEqual(top.map(\.id), ["lookBack", "workDigest", "vocabulary", "accuracy", "money"], "多い順に 5 つ")
        XCTAssertEqual(top.first?.front, .lookBack, "前の入口のふり返りは前の入口の行として出す")
        XCTAssertEqual(top.map(\.count), [9, 8, 7, 6, 5])
        for pick in top {
            let name = pick.front?.countName ?? S64Layout.countName(for: pick.id) ?? ""
            XCTAssertFalse(S64Layout.bottom.contains(name), "下の入口は入れない: " + name)
            XCTAssertFalse(S64Layout.settings.contains(name), "設定は入れない: " + name)
        }
        let plan = S64Layout.plan(days: days, toc: S33AWhere.toc(), firstSeen: [:], today: today)
        XCTAssertEqual(plan.fronts, [.fix, .records], "よく開くものに出たふり返りは前の入口から外す")
    }

    func testFrontAndTocSameScreenCountOnce() {
        // 直す（confirmBox）は前の入口と目次の「直す」の両方にあるが、1 行だけ
        let days = tally(days: 10, screens: ["confirmBox": 9, "workDigest": 3, "accuracy": 2])
        let top = S64Layout.top(days: days, toc: S33AWhere.toc(), today: today)
        XCTAssertEqual(top.map(\.id), ["fix", "workDigest", "accuracy"])
        XCTAssertEqual(top.first?.front, .fix)
    }

    func testTopHiddenUnderSevenDays() {
        let screens = ["lookBack": 9, "workDigest": 8, "vocabulary": 7, "accuracy": 6]
        XCTAssertTrue(S64Layout.top(days: tally(days: 6, screens: screens), toc: S33AWhere.toc(), today: today).isEmpty,
                      "数えた日が 7 日に満たないうちは出さない")
        XCTAssertEqual(S64Layout.top(days: tally(days: 7, screens: screens), toc: S33AWhere.toc(), today: today).count, 4)
        let plan = S64Layout.plan(days: tally(days: 6, screens: screens), toc: S33AWhere.toc(), firstSeen: [:], today: today)
        XCTAssertEqual(plan.fronts, S64Front.allCases, "出さないときは前の入口 3 行のまま")
    }

    func testTopHiddenWithFewerThanThreeOpened() {
        let days = tally(days: 20, screens: ["today": 30, "settings": 9, "lookBack": 4, "workDigest": 2])
        XCTAssertTrue(S64Layout.top(days: days, toc: S33AWhere.toc(), today: today).isEmpty, "1 回以上の候補が 2 つだけなら出さない")
    }

    func testTopIgnoresDaysOlderThanThirty() {
        var days = tally(days: 10, screens: ["lookBack": 1, "workDigest": 1, "vocabulary": 1])
        days[key(31)] = ["screen.accuracy": 99]
        let top = S64Layout.top(days: days, toc: S33AWhere.toc(), today: today)
        XCTAssertFalse(top.contains { $0.id == "accuracy" }, "31 日前の数は見ない")
    }

    // MARK: - ほか

    func testRestHoldsTwoOrFewerOpens() {
        let days = tally(days: 30, screens: ["misheard": 2, "vocabulary": 3, "workDigest": 10])
        let (groups, rest) = S64Layout.fold(days: days, toc: S33AWhere.toc(), firstSeen: seenAll(20), today: today)
        let restIds = Set(rest.map(\.id))
        XCTAssertTrue(restIds.contains("misheard"), "2 回以下は「ほか」")
        XCTAssertFalse(restIds.contains("vocabulary"), "3 回は元の組のまま")
        XCTAssertFalse(restIds.contains("workDigest"))
        // 消さない: 元の組と「ほか」を合わせると目次の全部
        XCTAssertEqual(groups.reduce(0) { $0 + $1.entries.count } + rest.count, S33AWhere.entries.count)
        XCTAssertTrue(groups.allSatisfy { !$0.entries.isEmpty }, "空の組は出さない")
        // 探すではこれまでどおり当たる
        XCTAssertTrue(S33AWhere.search("聞き間違い").contains { $0.id == "misheard" })
    }

    func testRestKeepsEntriesWithoutCountName() {
        let days = tally(days: 30, screens: [:])
        let rest = Set(S64Layout.fold(days: days, toc: S33AWhere.toc(), firstSeen: seenAll(20), today: today).rest.map(\.id))
        for id in ["s36Prompt", "facts", "people", "places", "drafts", "ramen", "homePC"] {
            XCTAssertNil(S64Layout.countName(for: id), id)
            XCTAssertFalse(rest.contains(id), "数える名前の分からない行は畳まない: " + id)
        }
        XCTAssertTrue(rest.contains("misheard"), "0 回で名前の分かる行は畳む")
    }

    func testRestWaitsFourteenDaysFromFirstSeen() {
        let days = tally(days: 30, screens: [:])
        XCTAssertTrue(S64Layout.fold(days: days, toc: S33AWhere.toc(), firstSeen: seenAll(13), today: today).rest.isEmpty,
                      "初めて出てから 14 日たっていなければ畳まない")
        XCTAssertTrue(S64Layout.fold(days: days, toc: S33AWhere.toc(), firstSeen: [:], today: today).rest.isEmpty,
                      "初めて出た日が分からなければ畳まない")
        XCTAssertFalse(S64Layout.fold(days: days, toc: S33AWhere.toc(), firstSeen: seenAll(14), today: today).rest.isEmpty)
    }

    func testNoteSeenKeepsFirstDay() {
        let book = S64Layout.noteSeen(["a", "b"], in: ["a": "2026-11-01"], today: today)
        XCTAssertEqual(book["a"], "2026-11-01", "前からある日は変えない")
        XCTAssertEqual(book["b"], key(0))
    }

    // MARK: - 数える名前

    func testCountNamesMatchExistingAlias() {
        XCTAssertEqual(S64Layout.countName(for: "tasks"), "taskBook")
        XCTAssertEqual(S64Layout.countName(for: "work"), "s30w")
        XCTAssertEqual(S64Layout.countName(for: "fix"), "confirmBox")
        XCTAssertEqual(S64Layout.countName(for: "detailedSettings"), "detailedSettings")
        let ids = Set(S33AWhere.entries.map(\.id))
        for id in ids {
            guard let name = S64Layout.countName(for: id) else { continue }
            // S36ARules.screenAlias（数える名前 → 目次の id）と食い違わない
            XCTAssertEqual(S36ARules.screenAlias[name] ?? id, id, id)
        }
        for id in S64Layout.sameName.union(S64Layout.otherName.keys) {
            XCTAssertTrue(ids.contains(id), "目次に無い id: " + id)
        }
        for f in S64Front.allCases { XCTAssertTrue(ids.contains(f.tocId), f.tocId) }
    }

    // MARK: - 設定を見るだけ

    func testLookedOnly() {
        let before: [String: [String: Int]] = [key(0): ["screen.settings": 3, "screen.today": 2]]
        // 設定を開き直しただけ・ほかの数だけ → 見るだけ
        XCTAssertTrue(S64Layout.lookedOnly(before: before, after: [key(0): ["screen.settings": 5, "screen.today": 2, "s20.x": 4]]))
        // 行き先を開いた・段を押した・目次の行を押した → 見るだけではない
        XCTAssertFalse(S64Layout.lookedOnly(before: before, after: [key(0): ["screen.settings": 3, "screen.today": 2, "screen.diagnostics": 1]]))
        XCTAssertFalse(S64Layout.lookedOnly(before: before, after: [key(0): ["screen.settings": 3, "s64.settings.quick": 1]]))
        XCTAssertFalse(S64Layout.lookedOnly(before: before, after: [key(0): ["s36a.where.go": 1]]))
        // 日をまたいでも、新しい日の数で分かる
        XCTAssertFalse(S64Layout.lookedOnly(before: before, after: [key(-1): ["s64.settings.backup": 1]]))
        // 見るだけの数そのものは入れない
        XCTAssertTrue(S64Layout.lookedOnly(before: [:], after: [key(0): [S64Layout.lookOnlyKey: 1]]))
    }
}
