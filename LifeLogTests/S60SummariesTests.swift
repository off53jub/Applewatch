import XCTest
@testable import LifeLog

/// s60 月・年のまとめと会った記録（S60Summaries.swift）。名前・お店・文はすべて作りもの
final class S60SummariesTests: XCTestCase {
    private let full = """
    {"available": true, "version": 1, "generated_at": "2026-12-05T15:00:00+09:00",
     "months": [
       {"month": "2026-10", "title": "月のまとめ 2026 年 10 月", "sections": [
         {"title": "この月の流れ", "lines": ["- 見本の流れ", "- たぶん: 見本の遊び"]},
         {"title": "会った人", "lines": ["| 人 | 会った日 |", "|---|---|", "| 見本A | 1 |"]},
         {"title": "", "lines": ["題の無い節は落とす"]},
         {"title": "空の節", "lines": []},
         {"title": "字下げ", "lines": ["  - 字下げ\\tの行", 7, ""]}]},
       {"month": "2026-11", "title": "月のまとめ 2026 年 11 月", "sections": [{"title": "この月の流れ", "lines": ["- 見本"]}]},
       {"month": "2026-13", "title": "おかしな月", "sections": [{"title": "x", "lines": ["- y"]}]},
       {"month": "2026-11", "title": "同じ月の 2 つ目", "sections": [{"title": "x", "lines": ["- y"]}]},
       {"month": "2026-09", "title": "節の無い月", "sections": "節ではない"},
       "月ではない"],
     "years": [{"year": "2026", "title": "年のまとめ 2026 年", "sections": [{"title": "月ごとの流れ", "lines": ["### 5 月のまとめ", "- 見本の月"]}]},
               {"year": "26", "title": "おかしな年", "sections": [{"title": "x", "lines": ["- y"]}]}],
     "met": {
       "recent": [
         {"day": "2026-10-28", "person": "見本B", "kind": "通話・オンライン", "where": "", "what": "通話", "talk": "", "sure": false},
         {"day": "2026-11-02", "person": "見本B", "kind": "会った", "where": "見本の店", "what": "昼", "talk": "見本の話", "sure": "確か"},
         {"day": "2026-10-30", "person": "見本A", "kind": "会った", "where": "見本の店", "what": "食事", "talk": "見本の話", "sure": true},
         {"day": "2026-10-31", "person": "見本C", "kind": "会っていない", "what": "x", "sure": true},
         {"day": "2026-1-30", "person": "見本D", "kind": "会った", "what": "x", "sure": true},
         {"day": "2026-10-29", "person": "", "kind": "会った", "what": "x", "sure": true}],
       "by_month": [{"month": "2026-10", "met_days": 1, "online_days": 1, "people": ["見本A", "見本B", 3]},
                    {"month": "2026-11", "met_days": 1, "people": ["見本B"]},
                    {"month": "2026-12", "met_days": 99, "online_days": 0, "people": []}]}}
    """

    func testDecodeMonthsAndYears() throws {
        let feed = try XCTUnwrap(SummaryRules.decode(Data(full.utf8)))
        XCTAssertEqual(feed.generated_at, "2026-12-05T15:00:00+09:00")
        XCTAssertEqual(feed.months.map(\.key), ["2026-11", "2026-10"], "おかしな月・同じ月の 2 つ目・節の無い月を落とし、新しい順")
        let oct = feed.months[1]
        XCTAssertEqual(oct.sections.map(\.title), ["この月の流れ", "会った人", "字下げ"], "題の無い節・行の無い節は落とす")
        XCTAssertEqual(oct.sections[2].lines, ["  - 字下げ の行"], "制御文字は空白に・文でない行は落とす・字下げは残す")
        // 表の区切りの行は見せない（人物ノートと同じ読み分け）
        XCTAssertEqual(PersonNoteRules.rows(SummaryRules.noteSection(oct.sections[1])).count, 2)
        XCTAssertEqual(feed.years.map(\.key), ["2026"])
        XCTAssertEqual(PersonNoteRules.rows(SummaryRules.noteSection(feed.years[0].sections[0])).first, PersonNoteLine.heading("5 月のまとめ"))
    }

    func testDecodeMetLog() throws {
        let met = try XCTUnwrap(SummaryRules.decode(Data(full.utf8))).met
        XCTAssertEqual(met.recent.map(\.day), ["2026-11-02", "2026-10-30", "2026-10-28"], "おかしな行を落とし、新しい順")
        XCTAssertEqual(met.recent.map(\.sure), [false, true, false], "sure は true のときだけ（文の「確か」は通さない）")
        XCTAssertEqual(met.recent[1].place, "見本の店")
        XCTAssertEqual(met.by_month.map(\.month), ["2026-11", "2026-10"], "おかしな日数の月は落とし、新しい順")
        XCTAssertEqual(met.by_month[1].people, ["見本A", "見本B"])
        XCTAssertEqual(met.by_month[0].online_days, 0, "online_days は無ければ 0")
    }

    func testUnavailableOrBrokenKeepsOldCopy() {
        XCTAssertNil(SummaryRules.decode(Data(#"{"available": false, "reason": "まだありません"}"#.utf8)))
        XCTAssertNil(SummaryRules.decode(Data("{こわれた".utf8)))
        XCTAssertNil(SummaryRules.decode(Data(#"{"items": []}"#.utf8)), "months・years・met のどれも無ければ読まない")
        XCTAssertFalse(SummaryRules.hasAny(nil))
        XCTAssertFalse(SummaryRules.hasAny(SummariesFeed()))
    }

    func testPartialFeed() throws {
        let feed = try XCTUnwrap(SummaryRules.decode(Data(#"{"met": {"recent": [{"day": "2026-12-01", "person": "見本A", "kind": "会った"}]}}"#.utf8)))
        XCTAssertTrue(feed.months.isEmpty && feed.years.isEmpty)
        XCTAssertEqual(feed.met.recent.first?.what, "")
        XCTAssertTrue(SummaryRules.hasAny(feed))
    }

    func testLimits() throws {
        var months: [String] = []
        for i in 0..<40 {
            var lines: [String] = []
            for k in 0..<100 { lines.append("\"- \(k)\"") }
            var sections: [String] = []
            for j in 0..<30 { sections.append("{\"title\": \"節\(j)\", \"lines\": [" + lines.joined(separator: ",") + "]}") }
            let m: Int = i % 12 + 1
            let month: String = "\(2020 + i / 12)-" + (m < 10 ? "0\(m)" : "\(m)")
            months.append("{\"month\": \"\(month)\", \"title\": \"t\", \"sections\": [" + sections.joined(separator: ",") + "]}")
        }
        let feed = try XCTUnwrap(SummaryRules.decode(Data(("{\"months\": [" + months.joined(separator: ",") + "]}").utf8)))
        XCTAssertEqual(feed.months.count, SummaryRules.monthLimit)
        XCTAssertEqual(feed.months[0].sections.count, SummaryRules.sectionLimit)
        XCTAssertEqual(feed.months[0].sections[0].lines.count, SummaryRules.lineLimit)
    }

    func testLabelsAndLines() {
        XCTAssertEqual(SummaryRules.label("2026-10"), "2026 年 10 月")
        XCTAssertEqual(SummaryRules.label("2026"), "2026 年")
        XCTAssertTrue(SummaryRules.isMonth("2026-12"))
        XCTAssertFalse(SummaryRules.isMonth("2026-00"))
        XCTAssertFalse(SummaryRules.isYear("２０２６"))
        let sure = MetEntry(day: "2026-10-30", person: "見本A", kind: "会った", place: "見本の店", what: "食事", talk: "", sure: true)
        let maybe = MetEntry(day: "2026-10-28", person: "見本B", kind: "通話・オンライン", place: "", what: "通話", talk: "", sure: false)
        XCTAssertEqual(SummaryRules.title(sure), "見本A")
        XCTAssertEqual(SummaryRules.title(maybe), "見本B（たぶん）")
        XCTAssertEqual(SummaryRules.detail(sure), "見本の店・食事")
        XCTAssertEqual(SummaryRules.detail(maybe), "通話・オンライン・通話")
        XCTAssertEqual(SummaryRules.monthLine(MetMonth(month: "2026-10", met_days: 3, online_days: 1, people: ["見本A", "見本B"])),
                       "会った日 3 日・通話だけ 1 日・2 人")
        XCTAssertEqual(SummaryRules.monthLine(MetMonth(month: "2026-11", met_days: 0)), "会った日 0 日")
        let page = SummaryPage(key: "2026-10", title: "t", sections: [SummarySection(title: "会った人", lines: ["| 人 |", "- 見本の一行"])])
        XCTAssertEqual(SummaryRules.preview(page), "見本の一行", "一覧の 2 行目は表の行を飛ばす")
    }

    func testCopyRoundTrip() throws {
        let feed = try XCTUnwrap(SummaryRules.decode(Data(full.utf8)))
        let again = try JSONDecoder().decode(SummariesFeed.self, from: JSONEncoder().encode(feed))
        XCTAssertEqual(again, feed, "端末の写しに書いて読み直しても同じ")
    }
}
