import CoreGraphics
import XCTest
@testable import LifeLog

/// s50（2026-12-02）字の位置で行を並べる（S50OCRLayout.swift）と、チャットの書き起こしを足す（WorkDigest.replacing）。中身はすべて作りもの。
@MainActor
final class S50OCRLayoutTests: XCTestCase {
    /// 左上が原点。x0〜x1・高さ y の中ほど・傾き（右の端の高さのずれ）
    private func line(_ text: String, _ x0: CGFloat, _ x1: CGFloat, _ y: CGFloat, h: CGFloat = 0.012, tilt: CGFloat = 0) -> S50OCRLine {
        S50OCRLine(text: text, left: CGPoint(x: x0, y: y), right: CGPoint(x: x1, y: y + tilt), height: h)
    }

    func testTableCellsOnTheSameRowAreJoined() {
        // 表: 左の列（日付）と右の列が別の塊。右の列の方が少し上に読めた行もある
        let lines = [
            line("見本の表の見出し", 0.05, 0.60, 0.100),
            line("12/1", 0.07, 0.17, 0.200),
            line("見本の一つ目の行", 0.19, 0.70, 0.199),
            line("見本の二つ目の行", 0.19, 0.65, 0.2195),
            line("12/2", 0.07, 0.17, 0.220),
        ]
        XCTAssertEqual(S50OCRLayout.arrange(lines), ["見本の表の見出し", "12/1 見本の一つ目の行", "12/2 見本の二つ目の行"])
    }

    func testTiltedLongLineIsNotJoinedWithTheNextLine() {
        // 写真が傾いて、長い行の右の端が次の行の高さまで下がっている。次の行は左から始まるのでつながない
        let lines = [
            line("見本のとても長い一行目の文", 0.04, 0.97, 0.100, h: 0.013, tilt: 0.015),
            line("見本の二行目", 0.04, 0.26, 0.121, h: 0.013),
        ]
        XCTAssertEqual(S50OCRLayout.arrange(lines), ["見本のとても長い一行目の文", "見本の二行目"])
    }

    func testTiltedRowStillJoins() {
        // 傾いた行: 右の塊は左の塊の線を伸ばした高さにある
        let lines = [
            line("12/3", 0.07, 0.17, 0.300, tilt: 0.002),
            line("見本の傾いた行", 0.19, 0.70, 0.3045),
        ]
        XCTAssertEqual(S50OCRLayout.arrange(lines), ["12/3 見本の傾いた行"])
    }

    func testLinesBelowTheNoticeAreDropped() {
        let lines = [
            line("【決まったこと】", 0.05, 0.40, 0.30),
            line("・見本の決まりごと", 0.05, 0.60, 0.32),
            line("返信", 0.08, 0.15, 0.74),
            line("Claude は AI であり、間違えることがあります。", 0.41, 0.70, 0.785),
            line("DELL", 0.45, 0.55, 0.90),
            line("見本のモニターの下の字", 0.10, 0.50, 0.95),
        ]
        let rows = S50OCRLayout.arrange(lines)
        XCTAssertEqual(rows.count, 4)
        XCTAssertFalse(rows.contains("DELL"))
        // 飾りの行（返信・注意書き）は S49OCR が落とす
        XCTAssertEqual(S49OCR.dropChrome(rows.joined(separator: "\n")), "【決まったこと】\n・見本の決まりごと")
    }

    func testNoticeNearTheTopCutsNothing() {
        let lines = [
            line("間違えることがあります", 0.40, 0.70, 0.10),
            line("・見本の行", 0.05, 0.40, 0.50),
        ]
        XCTAssertEqual(S50OCRLayout.arrange(lines).count, 2)
    }

    func testWordsForTheReader() {
        let terms = [S32ATerm(term: "見本語"), S32ATerm(term: "確かな語", firm: true), S32ATerm(term: "空白 のある語"),
                     S32ATerm(term: "字"), S32ATerm(term: "見本語")]
        XCTAssertEqual(S50OCRLayout.words(terms: terms, projects: ["見本案件", "確かな語"]), ["確かな語", "見本語", "見本案件"])
    }

    func testHandTranscriptIsAddedOnlyWhenTheDayIsEmpty() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let have = WorkDigest.Entry(id: "A", day: "2026-12-01", text: "【日付】2026-12-01\n・見本", source: .photo)
        let fixes = [
            WorkDigest.Replacement(id: "hand-1", text: "【日付】2026-12-02\n・見本の手の版", sections: nil, day: "2026-12-02", add: true),
            WorkDigest.Replacement(id: "hand-2", text: "【日付】2026-12-01\n・同じ日", sections: nil, day: "2026-12-01", add: true),
            WorkDigest.Replacement(id: "hand-3", text: "【日付】2026-12-03\n・消した", sections: nil, day: "2026-12-03", add: true),
            WorkDigest.Replacement(id: "claude-9", text: "【日付】2026-12-04\n・無い id", sections: nil, day: "2026-12-04", add: false),
        ]
        let result = WorkDigest.replacing([have], with: fixes, now: now, removed: ["hand-3"])
        XCTAssertEqual(result.changed, 1)
        XCTAssertEqual(result.entries.map(\.id), ["A", "hand-1"])
        XCTAssertEqual(result.entries[1].source, .photo)
        XCTAssertEqual(result.entries[1].fixedAt, now)
        // 2 回目は同じ id があるので足さない（同じ文なので替えもしない）
        XCTAssertEqual(WorkDigest.replacing(result.entries, with: fixes, now: now, removed: ["hand-3"]).changed, 0)
    }

    func testAddFlagIsDecoded() throws {
        let json = #"{"version": 1, "digest_fix": [{"id": "h", "day": "2026-12-02", "text": "見本", "add": true}, {"id": "c", "day": "2026-12-02", "text": "見本"}]}"#
        let b = try JSONDecoder().decode(S27WBoard.self, from: Data(json.utf8))
        XCTAssertEqual(b.digestFix.map(\.add), [true, false])
    }
}
