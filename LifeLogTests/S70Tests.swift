import XCTest
@testable import LifeLog

/// s70（2026-12-10）: 「今日」のカードを押しても画面が開かない（S33ARules.swift の S33AOrder.linkCards）。
/// 押すと画面が開く行のあるカードは、行に数え方を重ねず、開いた先で数える
final class S70Tests: XCTestCase {
    func testLinkCardsCoverTheQuestionCards() {
        // 本人が「開けない」と言った 2 枚（今日の 1 問・1日1分の答え合わせ）は必ず入っている
        XCTAssertTrue(S33AOrder.linkCards.contains(.ask))
        XCTAssertTrue(S33AOrder.linkCards.contains(.checkups))
        XCTAssertEqual(S33AOrder.linkCards, [.hero, .answer, .ask, .knowMe, .checkups, .prep])
        XCTAssertFalse(S33AOrder.linkCards.contains(.record))
    }

    func testOrderStillWorksWithoutRowTaps() {
        // 行で数えなくても、並びは変わらない: いつも上の 3 枚は数に関係なく上、答え合わせ・自分を知るは答えた数で上がる
        XCTAssertTrue(S33AOrder.fixed.isSuperset(of: [.hero, .answer, .ask]))
        let uses = S33AOrder.uses(["checkup.answered": 3, "know.answered": 1])
        XCTAssertEqual(uses[.checkups], 3)
        XCTAssertEqual(uses[.knowMe], 1)
        // 開いた先で数えた分（s33a.card.<名前>）も、今までと同じ名前で足される
        XCTAssertEqual(S33AOrder.uses([S33AOrder.tallyName(.prep): 2])[.prep], 2)
        XCTAssertEqual(S33AOrder.uses([S33AOrder.tallyName(.checkups): 2, "checkup.answered": 1])[.checkups], 3)
    }

    func testOldCardTapIsOffOutsideTheDemo() {
        // 前の数え方に戻す口は、見本の記録と引数がそろったときだけ（ふつうの起動・テストでは false）
        XCTAssertFalse(S33ABook.oldCardTap)
    }
}
