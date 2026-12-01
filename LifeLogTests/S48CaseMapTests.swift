import XCTest
@testable import LifeLog

/// s48（2026-12-02）案件の地図（S48CaseMap.swift）。中身はすべて作りもの。
final class S48CaseMapTests: XCTestCase {
    private func board(_ json: String) throws -> S27WBoard {
        try JSONDecoder().decode(S27WBoard.self, from: Data(json.utf8))
    }

    func testCaseMapIsReadAndBrokenRowsAreSkipped() throws {
        let b = try board("""
        {"version": 1, "case_map": {"as_of": "2026-12-02", "ai_day": "2026-12-01",
          "card": {"name": "見本", "phase": "受入", "next": {"name": "締め", "day": "2026-12-10"}, "mine": 3, "due_soon": 1, "stuck": 2,
                   "numbers": [{"label": "消化", "value": "40", "unit": "%"}, {"value": "名前が無い"}]},
          "phases": [{"name": "結合", "from": "2026-10-01", "to": "2026-11-30"}, {"name": "受入", "from": "2026-12-01", "exit": ["条件"]}, {"from": "x"}],
          "road": [{"name": "締め", "day": "2026-12-10", "next": true}],
          "sides": [{"side": "vendor", "teams": [{"name": "開発", "people": [{"name": "見本川さん", "mine": 1, "with_me": "ask"}, {"role": "名前が無い"}]}]},
                    {"side": "client", "label": "顧客", "teams": [{"name": "業務", "people": []}]}],
          "systems": {"nodes": [{"id": "n0", "name": "A", "side": "vendor", "stuck": true, "open": 2}, {"id": "n1", "name": "B", "side": "client", "open": 5},
                                {"id": "n2", "name": "C"}],
                      "edges": [{"from": "n1", "to": "n2", "what": "集計"}, {"from": "n0", "to": "n1", "stuck": true, "why": "理由"}]},
          "pillars": [{"name": "柱", "state": "urgent", "items": [{"text": "x", "ball": "me"}], "decided": [{"text": "d", "flipped": true}]}],
          "unknown": ["分からない"]}}
        """)
        let map = try XCTUnwrap(b.caseMap)
        XCTAssertFalse(map.isEmpty)
        XCTAssertEqual(map.card?.numbers.count, 1)
        XCTAssertEqual(map.phases.count, 2)
        XCTAssertEqual(map.sides.first?.teams.first?.people.count, 1)
        XCTAssertEqual(map.pillars.first?.decided.first?.flipped, true)
        XCTAssertEqual(S48Rules.nowIndex(map.phases, today: "2026-12-02"), 1)
        XCTAssertEqual(S48Rules.nowIndex(map.phases, today: "2026-10-15"), 0)
        XCTAssertEqual(S48Rules.entryDetail(map, today: "2026-12-02"), "いま 受入・次 12/10 締め・自分の球 3・詰まり 2")
        // 側の順: 顧客 → ベンダー → 分からない。同じ側は詰まり → 開いた数の順
        let groups = S48Rules.nodesBySide(map.systems)
        XCTAssertEqual(groups.map(\.side), ["client", "vendor", nil])
        XCTAssertEqual(S48Rules.edgesSorted(map.systems).first?.why, "理由")
        XCTAssertEqual(S48Rules.edges(of: "n1", in: map.systems).count, 2)
        XCTAssertEqual(S48Rules.sideLabel("vendor"), "ベンダー")
        XCTAssertEqual(S48Rules.sideLabel(nil), "どこの側かまだ分からない")
        XCTAssertEqual(S48Rules.span(map.phases[0]), "10/1〜11/30")
    }

    func testOldK2WithoutCaseMapStillReads() throws {
        let b = try board(#"{"version": 1, "projects": []}"#)
        XCTAssertNil(b.caseMap)
        let broken = try board(#"{"version": 1, "case_map": "壊れている"}"#)
        XCTAssertNil(broken.caseMap)
    }

    func testEntryDetailWithoutPhases() {
        var map = S48CaseMap()
        XCTAssertTrue(map.isEmpty)
        XCTAssertEqual(S48Rules.entryDetail(map, today: "2026-12-02"), "全体像・フェーズ・体制・仕組み・柱")
        var card = S48Card()
        card.mine = 0
        map.card = card
        XCTAssertEqual(S48Rules.entryDetail(map, today: "2026-12-02"), "自分の球 0")
    }
}
