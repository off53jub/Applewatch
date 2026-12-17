import XCTest
@testable import LifeLog

/// 2026-12-17（MisheardExpiry.swift）: 「聞き間違いかも」の期限と上限。既定は切で、今までと同じ動き。作り物の言葉だけ
final class MisheardExpiryTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)
    private let dayKey: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    /// daysAgo 日前に見つけ、refDaysAgo の日の行を持つ候補
    private func suspect(_ wrong: String, found daysAgo: Double, refs refDaysAgo: [Double],
                         state: MisheardBox.State = .open) -> MisheardBox.Suspect {
        let refs = refDaysAgo.map { d -> MisheardBox.Ref in
            let t = now.addingTimeInterval(-d * 86400)
            return MisheardBox.Ref(day: dayKey.string(from: t), time: t, text: "てすと " + wrong)
        }
        var s = MisheardBox.Suspect(wrong: wrong, guess: "はなこ", reason: "", refs: refs,
                                    found: now.addingTimeInterval(-daysAgo * 86400))
        s.state = state
        return s
    }

    // MARK: 既定は切（今までどおり）

    func testDefaultsAreOff() {
        XCTAssertEqual(MisheardSettings.expireDaysDefault, 0)
        XCTAssertEqual(MisheardSettings.openCapDefault, 0)
    }

    func testOffExpiresNothing() {
        let list = [suspect("てすと語", found: 40, refs: [40]), suspect("はなこ語", found: 1, refs: [1])]
        XCTAssertTrue(MisheardRules.toExpire(list, now: now, days: 0, cap: 0).isEmpty)
    }

    func testOffSkipsEveryDayWithOpenRefs() {
        let old = suspect("てすと語", found: 40, refs: [40])
        let new = suspect("はなこ語", found: 1, refs: [1])
        let done = suspect("ふるい語", found: 3, refs: [3], state: .fixed)
        let skip = MisheardRules.skippingDays([old, new, done], now: now, days: 0)
        XCTAssertEqual(skip, Set(old.refs.map(\.day) + new.refs.map(\.day)))
    }

    // MARK: 期限

    func testExpireByLastSeen() {
        let old = suspect("てすと語", found: 20, refs: [20])
        let fresh = suspect("はなこ語", found: 2, refs: [2])
        // 見つけたのは古いが、別の会話でまた見つかって新しい行が足された候補は残す
        let seenAgain = suspect("また語", found: 20, refs: [20, 3])
        let ids = MisheardRules.toExpire([old, fresh, seenAgain], now: now, days: 14, cap: 0)
        XCTAssertEqual(ids, [old.id])
    }

    func testClosedSuspectsAreNotTouched() {
        let kept = suspect("てすと語", found: 60, refs: [60], state: .kept)
        XCTAssertTrue(MisheardRules.toExpire([kept], now: now, days: 7, cap: 1).isEmpty)
    }

    // MARK: 上限

    func testCapKeepsNewest() {
        let a = suspect("あ語", found: 1, refs: [1])
        let b = suspect("い語", found: 2, refs: [2])
        let c = suspect("う語", found: 3, refs: [3])
        let ids = MisheardRules.toExpire([c, a, b], now: now, days: 0, cap: 2)
        XCTAssertEqual(ids, [c.id])
    }

    func testDaysAndCapTogether() {
        let list = (1...5).map { suspect("語\($0)", found: Double($0 * 5), refs: [Double($0 * 5)]) }  // 5・10・15・20・25 日前
        let ids = MisheardRules.toExpire(list, now: now, days: 14, cap: 1)
        // 14 日で 15・20・25 日前が閉じ、残る 2 つのうち古い 10 日前が上限で閉じる
        XCTAssertEqual(ids, Set(list.dropFirst().map(\.id)))
    }

    // MARK: 作り直しで飛ばす日

    func testSkipOnlyFreshRefsWhenDaysOn() {
        let longLived = suspect("てすと語", found: 20, refs: [20, 2])
        let skip = MisheardRules.skippingDays([longLived], now: now, days: 14)
        XCTAssertEqual(skip, [longLived.refs[1].day])
        XCTAssertFalse(skip.contains(longLived.refs[0].day))
    }

    // MARK: 数の範囲・保存の形・説明の一文

    func testClamp() {
        XCTAssertEqual(MisheardRules.clampDays(-3), 0)
        XCTAssertEqual(MisheardRules.clampDays(500), 90)
        XCTAssertEqual(MisheardRules.clampCap(0), 0)
        XCTAssertEqual(MisheardRules.clampCap(99_999), 10_000)
    }

    func testExpiredStateRoundTrips() throws {
        var s = suspect("てすと語", found: 20, refs: [20])
        s.state = .expired
        s.settled = now
        let back = try JSONDecoder().decode(MisheardBox.Suspect.self, from: JSONEncoder().encode(s))
        XCTAssertEqual(back.state, .expired)
        // 前の版の保存（expired の無い形）もそのまま読める
        let open = try JSONDecoder().decode(MisheardBox.Suspect.self, from: JSONEncoder().encode(suspect("はなこ語", found: 1, refs: [1])))
        XCTAssertEqual(open.state, .open)
    }

    func testNoteOnlyWhenOn() {
        XCTAssertEqual(MisheardRules.expiryNote(days: 0, cap: 0), "")
        XCTAssertTrue(MisheardRules.expiryNote(days: 14, cap: 0).contains("14日"))
        XCTAssertTrue(MisheardRules.expiryNote(days: 0, cap: 300).contains("300個"))
    }
}
