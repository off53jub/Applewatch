import XCTest
@testable import LifeLog

/// s55 人物ノートを人のページに（S55PersonNote.swift・PagesFeeds.swift）。名前・文はすべて作りもの
final class S55Tests: XCTestCase {
    func testDecodeFeedWithoutNoteKeepsOldShape() throws {
        let json = """
        {"version": 1, "items": [
          {"id": "pe_1", "name": "見本花子", "line_7d": 2, "line_30d": 5, "talks_30d": 1,
           "last_talk": {"day": "2026-12-04", "summary": "見本の打ち合わせ", "source": "app"}},
          {"id": "pe_2", "name": "見本太郎", "last_talk": null, "line_7d": 0, "line_30d": 0, "talks_30d": 0}
        ]}
        """
        let feed = try XCTUnwrap(PagesFeeds.decodePeople(Data(json.utf8)))
        XCTAssertEqual(feed.items.map(\.id), ["pe_1", "pe_2"], "最近話していない人（数 0・last_talk null）も残す")
        XCTAssertNil(feed.items[0].note)
        XCTAssertNil(feed.items[1].note)
        XCTAssertNil(feed.items[1].last_talk)
        // 前の版の写し（note の鍵が無い）も読める
        let cached = #"{"id":"pe_3","name":"見本","group":"","aliases":[],"line_7d":0,"line_30d":0,"talks_30d":0,"topics":[],"promises":[],"likes":[],"next_line":"","next_why":""}"#
        XCTAssertNil(try JSONDecoder().decode(PersonPage.self, from: Data(cached.utf8)).note)
    }

    func testDecodeFeedWithNote() throws {
        let json = """
        {"items": [{"id": "pe_1", "name": "見本花子", "note": {"name": "見本花子", "sections": [
          {"title": "いまの様子", "auto": true, "lines": ["- 見本の資料を送った", "  - 字下げの行", 5, "", "   "]},
          {"title": "", "auto": false, "lines": ["題が無い節は落とす"]},
          {"title": "基本", "lines": ["### 好み", "| 日 | こと |"]},
          "節ではない"
        ]}}]}
        """
        let page = try XCTUnwrap(PagesFeeds.decodePeople(Data(json.utf8))?.items.first)
        let note = try XCTUnwrap(page.note)
        XCTAssertEqual(note.name, "見本花子")
        XCTAssertEqual(note.sections.map(\.title), ["いまの様子", "基本"])
        XCTAssertEqual(note.sections[0].auto, true)
        XCTAssertEqual(note.sections[1].auto, false, "auto が無ければ自動ではない")
        XCTAssertEqual(note.sections[0].lines, ["- 見本の資料を送った", "  - 字下げの行"], "頭の字下げは残し、文でない行・空の行は落とす")
        // 写しに書いて読み直しても同じ（端末の写し）
        let feed = PeoplePagesFeed(generated_at: nil, items: [page])
        let again = try JSONDecoder().decode(PeoplePagesFeed.self, from: JSONEncoder().encode(feed))
        XCTAssertEqual(again.items.first?.note, note)
    }

    func testNoteWithoutSectionsOrBrokenIsNil() throws {
        let json = """
        {"items": [
          {"id": "pe_1", "name": "見本花子", "note": {"name": "見本花子", "sections": [{"title": " ", "lines": []}]}},
          {"id": "pe_2", "name": "見本太郎", "note": "ノートではない"},
          {"id": "pe_3", "name": "見本次郎", "note": null}
        ]}
        """
        let feed = try XCTUnwrap(PagesFeeds.decodePeople(Data(json.utf8)))
        XCTAssertEqual(feed.items.count, 3, "ノートが読めなくても人は残す")
        XCTAssertTrue(feed.items.allSatisfy { $0.note == nil })
    }

    func testNoteLimits() throws {
        var titles: [String] = []
        for i in 0..<30 {
            titles.append("節\(i)")
        }
        let data = try JSONEncoder().encode(EncodableNote(sections: titles, lines: 60, length: 500))
        let raw = try JSONDecoder().decode(PersonNoteRules.RawNote.self, from: data)
        let note = try XCTUnwrap(PersonNoteRules.note(raw))
        XCTAssertEqual(note.sections.count, PersonNoteRules.sectionLimit)
        XCTAssertEqual(note.sections.first?.lines.count, PersonNoteRules.lineLimit)
        XCTAssertEqual(note.sections.first?.lines.first?.count, PersonNoteRules.lineMax)
        XCTAssertEqual(PersonNoteRules.line("改行\nとタブ\tは空白に  "), "改行 とタブ は空白に")
        XCTAssertNil(PersonNoteRules.line("   "))
    }

    func testLineKinds() {
        XCTAssertEqual(PersonNoteRules.kind("- 見本の行"), PersonNoteLine.bullet("見本の行", level: 0))
        XCTAssertEqual(PersonNoteRules.kind("  - 字下げの行"), PersonNoteLine.bullet("字下げの行", level: 1))
        XCTAssertEqual(PersonNoteRules.kind("    - もっと下"), PersonNoteLine.bullet("もっと下", level: 2))
        XCTAssertEqual(PersonNoteRules.kind("### 小見出し"), PersonNoteLine.heading("小見出し"))
        XCTAssertEqual(PersonNoteRules.kind("| 日 | こと |"), PersonNoteLine.table("| 日 | こと |"))
        XCTAssertNil(PersonNoteRules.kind("|---|:--:|"), "表の区切りは出さない")
        XCTAssertNil(PersonNoteRules.kind("- "))
        XCTAssertEqual(PersonNoteRules.kind("ふつうの文"), PersonNoteLine.text("ふつうの文"))
        XCTAssertEqual(PersonNoteRules.kind("#1 の件"), PersonNoteLine.text("#1 の件"), "# の後に空白が無ければ見出しではない")
        let section = PersonNoteSection(title: "見本", auto: false, lines: ["- 一", "|---|", "### 二"])
        let expected: [PersonNoteLine] = [.bullet("一", level: 0), .heading("二")]
        XCTAssertEqual(PersonNoteRules.rows(section), expected)
    }

    func testMemoText() throws {
        XCTAssertEqual(PersonNoteRules.memoText("  1 行目\r\n2 行目  "), "1 行目\n2 行目")
        XCTAssertNil(PersonNoteRules.memoText("   \n "))
        XCTAssertNil(PersonNoteRules.memoText(String(repeating: "字", count: 501)))
        XCTAssertNotNil(PersonNoteRules.memoText(String(repeating: "字", count: 500)))
        XCTAssertNil(PersonNoteRules.memoText("ベル\u{07}"), "改行のほかの制御文字は送らない")
        XCTAssertNil(PersonNoteRules.memoText("タブ\tも"))
        XCTAssertEqual(PersonNoteRules.memoCount("  見本  "), 2)
        let body = try XCTUnwrap(PersonNoteRules.memoBody(id: "pe_1", name: "見本花子", text: " 見本のメモ "))
        let sent = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: String])
        XCTAssertEqual(sent, ["id": "pe_1", "name": "見本花子", "text": "見本のメモ"])
        XCTAssertNil(PersonNoteRules.memoBody(id: "", name: "見本花子", text: "見本"))
        XCTAssertNil(PersonNoteRules.memoBody(id: String(repeating: "i", count: 81), name: "見本花子", text: "見本"))
        XCTAssertNil(PersonNoteRules.memoBody(id: "pe_1", name: "見本花子", text: ""))
        XCTAssertEqual(PersonNoteRules.feature, "personmemo")
        XCTAssertEqual(PersonNoteRules.memoPath, "people-pages/memo")
    }

    func testPeopleLimitIs120() throws {
        var rows: [String] = []
        for i in 0..<150 {
            rows.append(#"{"id": "pe_\#(i)", "name": "見本\#(i)"}"#)
        }
        let json = #"{"items": ["# + rows.joined(separator: ",") + "]}"
        let feed = try XCTUnwrap(PagesFeeds.decodePeople(Data(json.utf8)))
        XCTAssertEqual(feed.items.count, PagesFeeds.peopleLimit)
        XCTAssertEqual(PagesFeeds.peopleLimit, 120)
    }
}

/// testNoteLimits 用の作りもの（長いノートを JSON にする）
private struct EncodableNote: Encodable {
    let sections: [String]
    let lines: Int
    let length: Int

    private struct Part: Encodable {
        let title: String
        let lines: [String]
    }

    private enum Keys: String, CodingKey { case name, sections }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Keys.self)
        try c.encode("見本花子", forKey: .name)
        var out: [Part] = []
        let line: String = "- " + String(repeating: "行", count: length)
        for title in sections {
            out.append(Part(title: title, lines: Array(repeating: line, count: lines)))
        }
        try c.encode(out, forKey: .sections)
    }
}
