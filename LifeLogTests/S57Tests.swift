import XCTest
@testable import LifeLog

/// s57 場所のノート・案件のノートを場所のページ・話題の糸に（S57EntityNote.swift・PagesFeeds.swift）。名前・文はすべて作りもの
final class S57Tests: XCTestCase {
    private let placeNote = """
    {"name": "見本カフェ", "sections": [
      {"title": "立ち寄り", "auto": true, "lines": ["- 行った日: 2 日", "| 2026-11-14 | 14:28–14:45 |", "|---|---|"]},
      {"title": "そこでの会話", "auto": true, "lines": ["- 2026-11-14 14:28–14:45: 見本の打ち合わせ"]},
      {"title": "", "lines": ["題が無い節は落とす"]},
      {"title": "メモ", "lines": ["本人の\\tメモ", 5, ""]}
    ]}
    """

    private func place(_ id: String, note: String? = nil) -> String {
        let tail: String = note.map { ", \"note\": " + $0 } ?? ""
        return """
        {"id": "\(id)", "name": "見本の場所 \(id)", "sure": false, "visit_days": 2, "visits": 3, "last_day": "2026-11-14",
         "spent": 1280, "with": [], "recent": [{"day": "2026-11-14", "time": "14:28–14:45", "amount": 780, "with": [], "talk": "見本の打ち合わせ"}]\(tail)}
        """
    }

    private func thread(_ id: String, kind: String = "work", note: String? = nil) -> String {
        let tail: String = note.map { ", \"note\": " + $0 } ?? ""
        return """
        {"id": "\(id)", "title": "見本の糸 \(id)", "kind": "\(kind)", "status": "open",
         "decided": [{"text": "金曜に出す", "day": "2026-11-14"}], "open": [], "next": "資料を直す",
         "days": ["2026-11-14", "2026-11-12"], "last_day": "2026-11-14", "source": "machine"\(tail)}
        """
    }

    // MARK: 場所のページ

    func testPlaceFeedWithoutNoteKeepsOldShape() throws {
        let json = "{\"version\": 1, \"items\": [" + place("pl_a") + "]}"
        let feed = try XCTUnwrap(PagesFeeds.decodePlaces(Data(json.utf8)))
        XCTAssertEqual(feed.items.count, 1)
        XCTAssertNil(feed.items[0].note)
        XCTAssertEqual(feed.items[0].recent.first?.talk, "見本の打ち合わせ", "立ち寄りの行は前のまま")
        // 前の版の端末の写し（note の鍵が無い）も読める
        let cached = #"{"id":"pl_old","name":"見本の古い店","sure":true,"visit_days":1,"visits":1,"last_day":"2026-11-01","with":[],"recent":[]}"#
        XCTAssertNil(try JSONDecoder().decode(PlacePage.self, from: Data(cached.utf8)).note)
    }

    func testPlaceFeedWithNote() throws {
        let json = "{\"items\": [" + place("pl_a", note: placeNote) + "]}"
        let page = try XCTUnwrap(PagesFeeds.decodePlaces(Data(json.utf8))?.items.first)
        let note = try XCTUnwrap(page.note)
        XCTAssertEqual(note.name, "見本カフェ")
        XCTAssertEqual(note.sections.map(\.title), ["立ち寄り", "そこでの会話", "メモ"], "題の無い節は落とす")
        XCTAssertEqual(note.sections.map(\.auto), [true, true, false])
        XCTAssertEqual(note.sections[2].lines, ["本人の メモ"], "制御文字は空白に・文でない行と空の行は落とす")
        // 表の区切りの行は見せない（S55 の読み分けをそのまま使う）
        XCTAssertEqual(PersonNoteRules.rows(note.sections[0]).count, 2)
        // 写しに書いて読み直しても同じ（端末の写し）
        let again = try JSONDecoder().decode(PlacePagesFeed.self, from: JSONEncoder().encode(PlacePagesFeed(generated_at: nil, items: [page])))
        XCTAssertEqual(again.items.first?.note, note)
    }

    func testPlaceBrokenNoteKeepsPlace() throws {
        let json = "{\"items\": [" + place("pl_a", note: "\"ノートではない\"") + ", "
            + place("pl_b", note: "{\"sections\": [{\"title\": \" \", \"lines\": []}]}") + ", " + place("pl_c", note: "null") + "]}"
        let feed = try XCTUnwrap(PagesFeeds.decodePlaces(Data(json.utf8)))
        XCTAssertEqual(feed.items.count, 3, "ノートが読めなくても場所は残す")
        XCTAssertTrue(feed.items.allSatisfy { $0.note == nil })
    }

    // MARK: 話題の糸

    func testThreadNoteOnlyForWork() throws {
        let pj = """
        {"name": "見本案件", "sections": [{"title": "メモ", "lines": ["本人の手書き"]},
          {"title": "話題の糸", "auto": true, "lines": ["- いま: まだのことがある", "### 決まったこと", "- 金曜に出す（2026-11-14）"]}]}
        """
        let json = "{\"items\": [" + thread("th_a", note: pj) + ", " + thread("th_b", kind: "private", note: pj) + ", "
            + thread("th_c") + "]}"
        let feed = try XCTUnwrap(PagesFeeds.decodeThreads(Data(json.utf8)))
        let byID: [String: ThreadPage] = Dictionary(uniqueKeysWithValues: feed.items.map { ($0.id, $0) })
        XCTAssertEqual(Set(byID.keys), ["th_a", "th_b", "th_c"])
        let note = try XCTUnwrap(byID["th_a"]?.note)
        XCTAssertEqual(note.sections.map(\.title), ["メモ", "話題の糸"])
        XCTAssertEqual(note.sections[1].auto, true)
        XCTAssertEqual(PersonNoteRules.rows(note.sections[1])[1], .heading("決まったこと"))
        XCTAssertNil(byID["th_b"]?.note, "私的な糸にはノートを付けない")
        XCTAssertNil(byID["th_c"]?.note, "ノートの無い糸は前のまま")
        let cached = #"{"id":"th_old","title":"見本の古い糸","kind":"work","status":"settled","decided":[],"open":[],"next":"","days":["2026-11-01"],"last_day":"2026-11-01","source":"machine"}"#
        XCTAssertNil(try JSONDecoder().decode(ThreadPage.self, from: Data(cached.utf8)).note)
    }

    // MARK: 欄の決まり

    func testEntityNoteRules() {
        let note = PersonNote(name: "見本カフェ", sections: [PersonNoteSection(title: "メモ", auto: false, lines: ["- 行"])])
        XCTAssertNil(EntityNoteRules.otherName(note, pageName: "見本カフェ"), "同じ名前なら横に出さない")
        XCTAssertEqual(EntityNoteRules.otherName(note, pageName: "見本の別名"), "見本カフェ")
        XCTAssertNil(EntityNoteRules.otherName(PersonNote(name: "", sections: note.sections), pageName: "見本"))
        XCTAssertTrue(EntityNoteRules.shows(note))
        XCTAssertFalse(EntityNoteRules.shows(nil))
        XCTAssertFalse(EntityNoteRules.shows(PersonNote(name: "見本", sections: [])))
    }
}
