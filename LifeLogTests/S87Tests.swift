import XCTest
@testable import LifeLog

/// 2026-12-31（S87Rules.swift）: 記録を手前に。下の入口・日付の帯・表紙の写真・日記の組み立て。名前と場所は作り物
final class S87Tests: XCTestCase {
    private let day = "2026-12-30"

    private func at(_ clock: String) -> Date { S87Days.time(clock, on: day)! }

    private func line(_ clock: String, _ text: String, speaker: String?) -> ConversationLog.Line {
        ConversationLog.Line(time: at(clock), speaker: speaker, text: text)
    }

    private func talk(_ from: String, _ to: String, _ lines: [ConversationLog.Line], title: String? = nil,
                      media: String? = nil) -> ConversationLog.Conversation {
        ConversationLog.Conversation(start: at(from), end: at(to), docIndex: 0, lines: lines, title: title, closed: true, media: media)
    }

    // MARK: 下の入口

    func testBarHasRecordsAndNoDeep() {
        XCTAssertEqual(S87Front.bar.map(\.title), ["今日", "記録", "仕事", "タスク", "人"])
        XCTAssertEqual(S87Front.shown(.records), .records)
        XCTAssertEqual(S87Front.shown(.lookBack), .records)
        XCTAssertEqual(S87Front.shown(.deep), .today)
        XCTAssertEqual(S87Front.shown(.fix), .today)
        XCTAssertTrue(S87Front.showsDeep(.fix))
        XCTAssertFalse(S87Front.showsDeep(.today))
        XCTAssertTrue(S87Front.active(true, tabs: true))
        XCTAssertFalse(S87Front.active(true, tabs: false), "前の 5 つの入口のときは使わない")
        XCTAssertFalse(S87Front.active(false, tabs: true))
        XCTAssertFalse(S87Front.demoValue(arguments: ["-screenshotDemo", "-r1217SlimOff"]))
        XCTAssertTrue(S87Front.demoValue(arguments: ["-screenshotDemo"]))
    }

    func testDeepKeepsOtherFronts() {
        let plan = S64DeepPlan(top: [S64Pick(id: "recordsDays", count: 9, front: .records, entry: nil),
                                     S64Pick(id: "fix", count: 3, front: .fix, entry: nil)],
                               fronts: [.records, .lookBack], groups: [], rest: [])
        XCTAssertEqual(plan.withoutRecords.top.map(\.id), ["fix"])
        XCTAssertEqual(plan.withoutRecords.fronts, [.lookBack])
    }

    func testHelpNamesEveryTab() {
        let lines = R1214cHelp.tabLines(fourPlusDeep: true, slim: true, recordsFront: true)
        for title in S87Front.bar.map(\.title) {
            XCTAssertTrue(lines.contains { $0.hasPrefix(title + ":") }, title)
        }
        XCTAssertTrue(lines.contains { $0.hasPrefix("奥") })
        XCTAssertEqual(R1214cHelp.tabLines(fourPlusDeep: false, slim: true, recordsFront: true),
                       R1214cHelp.tabLines(fourPlusDeep: false, slim: true), "前の 5 つのときは前の案内")
    }

    // MARK: 日付

    func testStripFillsMissingDays() {
        XCTAssertEqual(S87Days.strip(first: "2026-12-28", today: "2026-12-31").count, 7, "記録が浅くても 1 週間は出す")
        let long = S87Days.strip(first: "2026-11-01", today: "2026-12-31")
        XCTAssertEqual(long.first, "2026-11-01")
        XCTAssertEqual(long.last, "2026-12-31")
        XCTAssertEqual(long.count, 61)
        XCTAssertEqual(S87Days.strip(first: "2020-01-01", today: "2026-12-31", limit: 30).count, 30)
    }

    func testOpeningDay() {
        XCTAssertEqual(S87Days.opening(today: "2026-12-31", hasToday: true, recorded: ["2026-12-30"]), "2026-12-31")
        XCTAssertEqual(S87Days.opening(today: "2026-12-31", hasToday: false, recorded: ["2026-12-28", "2026-12-30"]), "2026-12-30")
        XCTAssertEqual(S87Days.opening(today: "2026-12-31", hasToday: false, recorded: []), "2026-12-31")
    }

    func testSpanAcrossMidnight() {
        let night = S87Days.span("23:00", "00:30", on: day)!
        XCTAssertEqual(night.upperBound, S87Days.date("2026-12-31"))
        XCTAssertEqual(S87Days.span("10:00", nil, on: day)!.upperBound, at("10:30"))
        XCTAssertNil(S87Days.span("25:00", nil, on: day))
        XCTAssertEqual(S87Days.step("2026-12-31", by: 1), "2027-01-01")
    }

    // MARK: 家の PC の答え

    func testDecodeDropsBadRows() {
        let json = """
        {"available": true, "day": "2026-12-30", "headline": "見本の公園の日", "weather": "晴れ", "summary": "見本の文。",
         "events": [{"time": "10:00", "end": null, "text": "見本の公園を歩いた。"}, {"time": "99:00", "text": "おかしい時刻"}, {"text": 3}],
         "stays": [{"start": "09:00", "end": "10:00", "lat": 43.06, "lon": 141.35, "name": null, "kind": "work"},
                   {"start": "09:00", "end": "10:00", "lat": 430, "lon": 141.35}],
         "distance_km": 4.2, "steps": 8000, "sleep_min": 400}
        """
        let page = S87PageRules.decode(Data(json.utf8), day: day)
        XCTAssertEqual(page?.headline, "見本の公園の日")
        XCTAssertEqual(page?.events.count, 1)
        XCTAssertEqual(page?.stays.count, 1)
        XCTAssertEqual(page?.stays.first?.kind, "work")
        XCTAssertEqual(page?.distanceKm, 4.2)
        XCTAssertNil(S87PageRules.decode(Data(json.utf8), day: "2026-12-29"), "違う日は入れない")
        XCTAssertNil(S87PageRules.decode(Data(#"{"available": false, "day": "2026-12-30"}"#.utf8), day: day))
        let index = S87PageRules.decodeIndex(Data(#"{"available": true, "days": [{"day": "2026-12-30", "headline": "見本"}, {"day": "x", "headline": "y"}]}"#.utf8))
        XCTAssertEqual(index, ["2026-12-30": "見本"])
    }

    // MARK: 表紙の写真

    func testWorkPhotosAreNotCover() {
        var page = S87Page(day: day)
        page.stays = [S87Page.Stay(start: "10:00", end: "18:00", lat: 43, lon: 141, name: "見本の会社", kind: "work")]
        let windows = S87Cover.workWindows(page, day: day, dayOff: false)
        XCTAssertFalse(S87Cover.allowed(at("12:00"), windows: windows))
        XCTAssertFalse(S87Cover.allowed(at("18:10"), windows: windows), "前後 15 分も外す")
        XCTAssertTrue(S87Cover.allowed(at("19:00"), windows: windows))
        XCTAssertFalse(S87Cover.allowed(at("12:00"), windows: S87Cover.workWindows(nil, day: day, dayOff: false)), "滞在が分からない平日は昼を外す")
        XCTAssertTrue(S87Cover.workWindows(nil, day: day, dayOff: true).isEmpty)
    }

    func testCoverPick() {
        XCTAssertNil(S87Cover.pick([]))
        let shots = [("09:00", false), ("12:00", false), ("12:05", false), ("20:00", false)].map { (taken: at($0.0), favorite: $0.1) }
        XCTAssertEqual(S87Cover.pick(shots), 1, "いちばん多く撮った所の最初")
        let liked = [("09:00", false), ("12:00", false), ("20:00", true)].map { (taken: at($0.0), favorite: $0.1) }
        XCTAssertEqual(S87Cover.pick(liked), 2)
    }

    // MARK: 日記

    func testBlocksAndPhotos() {
        var page = S87Page(day: day)
        page.events = [S87Page.Event(time: "10:00", end: "11:00", text: "見本 1"), S87Page.Event(time: "13:00", end: "14:00", text: "見本 2")]
        let blocks = S87Journal.placing(S87Journal.blocks(page, activities: [], day: day),
                                        photos: [at("08:00"), at("10:30"), at("12:00"), at("13:30")])
        XCTAssertEqual(blocks.map(\.photos), [[0, 1, 2], [3]])
        XCTAssertEqual(blocks[0].time, "10:00〜11:00")
        XCTAssertTrue(S87Journal.blocks(nil, activities: [], day: day).isEmpty)
    }

    func testQuoteUsesOnlyKnownSpeakers() {
        let range = at("10:00")...at("11:00")
        let good = "来月の見本の旅行、電車で行こうよ。"
        let talks = [
            talk("10:00", "10:40", [
                line("10:01", "これは番号の人の長めの見本の言葉です。", speaker: "人物12"),
                line("10:02", "はい", speaker: "自分"),
                line("10:03", good, speaker: "自分"),
            ]),
            talk("10:10", "10:20", [line("10:12", "これはテレビの声の見本の文です。", speaker: "自分")], media: "テレビ"),
        ]
        let quote = S87Journal.quote(range, in: talks)
        XCTAssertEqual(quote?.text, good)
        XCTAssertEqual(quote?.conversation, at("10:00"))
        XCTAssertNil(S87Journal.quote(at("15:00")...at("16:00"), in: talks))
    }

    func testPlacesHideHomeAndGuess() {
        var page = S87Page(day: day)
        page.stays = [
            S87Page.Stay(start: "08:00", end: "09:00", lat: 43, lon: 141, name: "自宅", kind: "home"),
            S87Page.Stay(start: "10:00", end: "11:00", lat: 43, lon: 141, name: "見本の公園"),
            S87Page.Stay(start: "11:00", end: "12:00", lat: 43, lon: 141, name: nil),
            S87Page.Stay(start: "12:00", end: "13:00", lat: 43, lon: 141, name: "見本の公園"),
        ]
        XCTAssertEqual(S87Journal.places(page), ["見本の公園"])
        XCTAssertTrue(S87Route.wentOut(page.stays))
        XCTAssertFalse(S87Route.wentOut([page.stays[0]]))
    }

    // MARK: 数の言い方・今日の会話

    func testWords() {
        XCTAssertEqual(S87Text.minutes(45), "45分")
        XCTAssertEqual(S87Text.minutes(120), "2時間")
        XCTAssertEqual(S87Text.minutes(125), "2時間5分")
        XCTAssertEqual(S87Text.distance(0.42), "約 400 m")
        XCTAssertEqual(S87Text.distance(4.62), "約 4.6 km")
        XCTAssertEqual(S87Text.distance(210.4), "約 210 km")
        XCTAssertEqual(S87Text.talkMinutes([(start: at("10:00"), end: at("10:30")), (start: at("10:20"), end: at("10:50"))]), 50)
    }

    func testTodayRows() {
        let l = [line("10:01", "見本", speaker: "自分")]
        let talks = [talk("09:00", "09:40", l, title: "見本の朝の話"), talk("10:00", "10:20", l), talk("11:00", "11:05", l, media: "テレビ"),
                     talk("12:00", "12:00", l)]
        let rows = S87Today.rows(talks)
        XCTAssertEqual(rows.map(\.title), ["見出しのない会話", "見本の朝の話"], "新しい順・テレビと、見出しの無い 1 分未満は出さない")
        XCTAssertTrue(rows[1].detail.hasPrefix("09:00・40分"))
    }
}
