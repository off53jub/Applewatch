import XCTest
@testable import LifeLog

/// s66: 記録の行の終わりを必ず書く（S66LineEnds.swift）。数はすべて作りもの
final class S66Tests: XCTestCase {
    func testKnownEndIsUsedButNotPastNextLine() {
        let ends = S66LineEnds.ends(offsets: [1, 5, 9], known: [4.2, 7.5, nil], texts: ["あ", "い", "う"],
                                    voice: nil, duration: 20)
        XCTAssertEqual(ends[0], 4.2)
        XCTAssertEqual(ends[1], 7.5)
        // 区切りの終わりが次の行の始まりを越えるときは、次の行の始まりで止める
        let capped = S66LineEnds.ends(offsets: [1, 5], known: [6.3, nil], texts: ["あ", "い"], voice: nil, duration: 20)
        XCTAssertEqual(capped[0], 5)
    }

    func testVoiceSpanWhenNoKnownEnd() {
        let voice: [(start: TimeInterval, end: TimeInterval)] = [(0.8, 3.6), (4.9, 12.0)]
        let ends = S66LineEnds.ends(offsets: [1, 5], known: [nil, nil], texts: ["あいうえお", "かきくけこ"],
                                    voice: voice, duration: 30)
        XCTAssertEqual(ends[0], 3.6)
        XCTAssertEqual(ends[1], 12)
        // 声の区間が次の行まで続いていれば、次の行の始まりで止める
        let long = S66LineEnds.ends(offsets: [1, 2.5], known: [nil, nil], texts: ["あ", "い"],
                                    voice: [(0.5, 9.0)], duration: 30)
        XCTAssertEqual(long[0], 2.5)
    }

    func testTextLengthWhenNothingElse() {
        // 15 文字 → 15 ÷ 4.5 ＋ 0.3 = 3.63 秒（家の PC の voices.guess_end と同じ）
        let ends = S66LineEnds.ends(offsets: [1], known: [nil], texts: ["あいうえお かきくけこ さしすせそ"], voice: nil, duration: 60)
        XCTAssertEqual(ends[0], 4.63)
        // 次の行の始まりのほうが先ならそれ
        let short = S66LineEnds.ends(offsets: [1, 2], known: [nil, nil], texts: ["あいうえおかきくけこさしすせそ", "あ"],
                                     voice: nil, duration: 60)
        XCTAssertEqual(short[0], 2)
    }

    func testBadKnownEndsAreIgnored() {
        // 始まりより前の終わり・数の合わない known は使わない
        let ends = S66LineEnds.ends(offsets: [3], known: [2.0], texts: ["あいう"], voice: nil, duration: 10)
        XCTAssertEqual(ends[0], 3.97)
        let wrongCount = S66LineEnds.ends(offsets: [3, 6], known: [5.0], texts: ["あいう", "え"], voice: nil, duration: 10)
        XCTAssertEqual(wrongCount[0], 3.97)
    }

    func testNextStartIgnoresSameStartAndOrder() {
        XCTAssertEqual(S66LineEnds.nextStart(after: 0, in: [2, 2, 8, 5]), 5)
        XCTAssertNil(S66LineEnds.nextStart(after: 2, in: [2, 2, 8, 5]))
    }

    func testCarryMovesEndsByStart() {
        let moved = S66LineEnds.carry(oldOffsets: [1, 5], oldEnds: [4, 8], to: [1, 3, 5, nil])
        XCTAssertEqual(moved.count, 4)
        XCTAssertEqual(moved[0], 4)
        XCTAssertNil(moved[1])
        XCTAssertEqual(moved[2], 8)
        XCTAssertNil(moved[3])
    }
}
