import XCTest
@testable import LifeLog

/// s53 夜の Opus のテレビの印（S53Media.swift）。行・印はすべて作りもの
final class S53Tests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_796_500_000.04)

    private func line(_ speaker: String?, id: String? = nil, media: String? = nil, at seconds: TimeInterval = 0) -> ConversationLog.Line {
        var l = ConversationLog.Line(time: t0.addingTimeInterval(seconds), speaker: speaker, text: "見本")
        l.speakerID = id
        l.media = media
        return l
    }

    func testDecodeKeepsOnlyKnownKindsAndValidRows() throws {
        let json = """
        {"available": true, "items": [
          {"id": "2026-12-03|2026-12-02T20:00:50.040Z", "day": "2026-12-03", "line_time": "2026-12-02T20:00:50.040Z", "kind": "テレビ"},
          {"id": "2026-12-03|2026-12-02T20:00:50.040Z", "day": "2026-12-03", "line_time": "2026-12-02T20:00:50.040Z", "kind": "テレビ"},
          {"id": "b", "day": "2026-12-03", "line_time": "2026-12-02T20:01:00Z", "kind": "ドラマ"},
          {"id": "c", "day": "12/3", "line_time": "2026-12-02T20:01:00Z", "kind": "動画"},
          {"id": "d", "day": "2026-12-03", "line_time": "きのう", "kind": "動画"},
          {"id": 5},
          {"id": "e", "day": "2026-12-03", "line_time": "2026-12-02T20:02:00Z", "kind": "放送"}
        ]}
        """
        let marks = try XCTUnwrap(S53MediaRules.decode(Data(json.utf8)))
        XCTAssertEqual(marks.map(\.id), ["2026-12-03|2026-12-02T20:00:50.040Z", "e"])
        XCTAssertEqual(marks.first?.kind, "テレビ")
        XCTAssertNil(S53MediaRules.decode(Data(#"{"available": false, "reason": "止めてあります"}"#.utf8)))
        XCTAssertNil(S53MediaRules.decode(Data("だめ".utf8)))
    }

    func testMarkableOnlyUnnamedLinesWithoutMedia() {
        XCTAssertTrue(S53MediaRules.markable(line("人物12", id: "12")))
        XCTAssertTrue(S53MediaRules.markable(line(nil)))
        XCTAssertFalse(S53MediaRules.markable(line("自分", id: "me")), "自分の行には付けない")
        XCTAssertFalse(S53MediaRules.markable(line("見本花子", id: "7")), "名前のある人の行には付けない")
        XCTAssertFalse(S53MediaRules.markable(line("人物12", id: "12", media: "テレビ")), "もう印のある行はそのまま")
    }

    func testPendingSkipsSeenAndMatchesWithinOneMillisecond() {
        let a = S53Mark(id: "a", day: "2026-12-03", time: t0, kind: "テレビ")
        let b = S53Mark(id: "b", day: "2026-12-03", time: t0.addingTimeInterval(5), kind: "動画")
        let todo = S53MediaRules.pending([a, b], seen: ["b"])
        XCTAssertEqual(Set(todo.keys), ["テレビ"])
        let times = try! XCTUnwrap(todo["テレビ"])
        XCTAssertTrue(S53MediaRules.hits(times, t0.addingTimeInterval(0.0008)), "送るときに切ったミリ秒のずれは同じ行")
        XCTAssertFalse(S53MediaRules.hits(times, t0.addingTimeInterval(0.01)))
    }

    func testRememberKeepsOrderAndLimit() {
        let got = S53MediaRules.remember(["a", "b"], adding: ["b", "c"])
        XCTAssertEqual(got, ["a", "b", "c"])
        let many = (0..<(S53MediaRules.rememberLimit + 5)).map { "x\($0)" }
        XCTAssertEqual(S53MediaRules.remember([], adding: many).count, S53MediaRules.rememberLimit)
        XCTAssertEqual(S53MediaRules.remember([], adding: many).last, many.last)
    }
}
