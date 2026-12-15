import XCTest
@testable import LifeLog

/// 2026-12-15（R1215VSplit.swift）: 2 人が混ざった声を分ける。作り物の番号・名前だけ
final class R1215VTests: XCTestCase {
    private var cal: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        return c
    }

    private let t0 = Date(timeIntervalSince1970: 1_797_000_000)

    private func person(_ id: String, name: String? = nil, hidden: Bool? = nil, quiet: Bool? = nil) -> SpeakerLabeler.Person {
        var p = SpeakerLabeler.Person(id: id, name: name, context: nil)
        p.hidden = hidden
        p.quiet = quiet
        return p
    }

    private func line(_ seconds: Double, _ id: String?, media: String? = nil) -> ConversationLog.Line {
        var l = ConversationLog.Line(time: t0.addingTimeInterval(seconds), speaker: id.map { "人物" + $0 }, text: "作り物")
        l.speakerID = id
        l.media = media
        return l
    }

    private func voiceAsk(_ id: String, number: String, choices: [String]) -> ReviewItem {
        ReviewItem(id: id, kind: "voice", question: "人物\(number) は、だれですか", answer: "pick", choices: choices,
                   group: "voice_top", speaker_id: number)
    }

    private func record(undone: Bool? = nil) -> R1215VRecord {
        R1215VRecord(id: "vsplit-abc", source: "11", target: "12", times: [1.0, 2.0], days: ["2026-12-14"],
                     on: "2026-12-15", asked: false, undone: undone)
    }

    // MARK: 読む

    func testParseKeepsGoodItemsAndDropsBadOnes() throws {
        let json = """
        {"available":true,"items":[
          {"id":"vsplit-abc","kind":"voice_split","status":"split","speaker_id":"11","asked":false,"by":"pitch",
           "move":[{"day":"2026-12-14","time":"2026-12-14T01:00:00.040Z"}],"move_count":1,"keep_count":3,
           "keep_samples":[{"day":"2026-12-14","time":"10:00:00","text":"作り物"}],"move_samples":[],"expires":"2026-12-29"},
          {"id":"bad id with space","status":"split","speaker_id":"11"},
          {"id":"vsplit-x","status":"split","speaker_id":"人物11"},
          {"id":"vsplit-ask-1","status":"too_few","speaker_id":"13","asked":true},
          {"broken":1}]}
        """
        let items = try XCTUnwrap(R1215VRules.parse(Data(json.utf8)))
        XCTAssertEqual(items.map(\.id), ["vsplit-abc", "vsplit-ask-1"])
        XCTAssertEqual(items[0].move?.first?.day, "2026-12-14")
        XCTAssertEqual(items[1].status, "too_few")
        XCTAssertNil(R1215VRules.parse(Data(#"{"available":false}"#.utf8)))
    }

    func testDateReadsFractionalAndPlainSeconds() {
        let a = R1215VRules.date("2026-12-14T01:00:00.040Z")
        let b = R1215VRules.date("2026-12-14T01:00:00Z")
        XCTAssertNotNil(a)
        XCTAssertNotNil(b)
        XCTAssertEqual(a!.timeIntervalSince(b!), 0.04, accuracy: 0.001)
        XCTAssertNil(R1215VRules.date("きのう"))
    }

    // MARK: 分けてよい声

    func testCanSplitOnlyUnnamedVisibleVoices() {
        let people: [SpeakerLabeler.Person] = [person("11"), person("12", name: "見本 花子"), person(SpeakerLabeler.selfID),
                                               person("13", hidden: true), person("14", quiet: true)]
        XCTAssertTrue(R1215VRules.canSplit("11", asked: false, people: people))
        XCTAssertFalse(R1215VRules.canSplit("12", asked: true, people: people), "名前のある人は分けない")
        XCTAssertFalse(R1215VRules.canSplit(SpeakerLabeler.selfID, asked: true, people: people), "自分は分けない")
        XCTAssertFalse(R1215VRules.canSplit("13", asked: true, people: people), "記録に出さない人は分けない")
        XCTAssertFalse(R1215VRules.canSplit("14", asked: false, people: people), "自動では「もう聞かない」の声を分けない")
        XCTAssertTrue(R1215VRules.canSplit("14", asked: true, people: people), "本人が押したときは分ける")
        XCTAssertFalse(R1215VRules.canSplit("99", asked: true, people: people), "端末にいない声は分けない")
    }

    // MARK: 移す行

    func testPickMatchesTimesWithinHalfSecondAndOnlyThatVoice() {
        let lines: [ConversationLog.Line] = [line(0, "11"), line(10, "11"), line(20.3, "11"), line(30, "11", media: "テレビ"),
                                             line(40, "12"), line(50, "11")]
        let wanted: [Date] = [t0.addingTimeInterval(20), t0.addingTimeInterval(30), t0.addingTimeInterval(40),
                              t0.addingTimeInterval(0.4)]
        let got = R1215VRules.pick(lines, source: "11", wanted: wanted)
        XCTAssertEqual(got.map { ($0.time.timeIntervalSince(t0) * 10).rounded() / 10 }, [0, 20.3])  // Date の小数の誤差は丸める
        XCTAssertTrue(R1215VRules.pick(lines, source: "11", wanted: []).isEmpty)
    }

    // MARK: 分けたあとの問い

    func testLocalItemsAskBothVoicesWithInheritedChoices() {
        let item = R1215VSplitItem(id: "vsplit-abc", status: "split", speaker_id: "11",
                                   keep_samples: [R1215VSample(day: "2026-12-14", time: "10:00:00", text: "残る")],
                                   move_samples: [R1215VSample(day: "2026-12-14", time: "10:01:00", text: "移る")])
        let base = voiceAsk("spt-11", number: "11", choices: ["見本 花子", "人物7", "自分", "知らない人"])
        let now = cal.date(from: DateComponents(year: 2026, month: 12, day: 15, hour: 9))!
        let items = R1215VRules.localItems(record: record(), item: item, base: base, today: now, calendar: cal)
        XCTAssertEqual(items.map(\.id), ["r1215v-vsplit-abc-a", "r1215v-vsplit-abc-b"])
        XCTAssertEqual(items.map(\.speaker_id), ["11", "12"])
        XCTAssertEqual(items[0].choices, ["見本 花子", "自分", "知らない人"], "「人物N」のボタンは外す")
        XCTAssertEqual(items[0].samples?.first?.text, "残る")
        XCTAssertEqual(items[1].samples?.first?.text, "移る")
        XCTAssertEqual(items[0].expires, "2026-12-29")
        XCTAssertTrue(items.allSatisfy { S26VVoice.isVoiceAsk($0) && S29NReviewLink.isNameAsk($0) && HomeFeeds.isID($0.id) })
        let plain = R1215VRules.localItems(record: record(), item: item, base: nil, today: now, calendar: cal)
        XCTAssertEqual(plain[0].choices, R1215VRules.defaultChoices)
    }

    func testMergedHidesOldAskOfSplitVoiceAndAddsLocals() {
        let old = voiceAsk("spt-11", number: "11", choices: ["自分"])
        let other = voiceAsk("spt-20", number: "20", choices: ["自分"])
        let ramen = ReviewItem(id: "r-1", kind: "ramen", question: "q", answer: "yesno")
        let item = R1215VSplitItem(id: "vsplit-abc", status: "split", speaker_id: "11")
        let locals = R1215VRules.localItems(record: record(), item: item, base: old, today: t0)
        let merged = R1215VRules.merged([old, other, ramen], records: [record()], locals: locals)
        XCTAssertEqual(merged.map(\.id), ["spt-20", "r-1", "r1215v-vsplit-abc-a", "r1215v-vsplit-abc-b"])
        let undone = R1215VRules.merged([old, other, ramen], records: [record(undone: true)], locals: locals)
        XCTAssertEqual(undone.map(\.id), ["spt-11", "spt-20", "r-1"], "戻したら元の問いに戻る")
    }

    // MARK: 「2 人以上が混ざっている」

    func testMixedOfferedOnlyForUnnamedVoiceAsks() {
        let people: [SpeakerLabeler.Person] = [person("11"), person("12", name: "見本 花子")]
        XCTAssertTrue(R1215VRules.mixedOffered(voiceAsk("a", number: "11", choices: ["自分"]), people: people))
        XCTAssertFalse(R1215VRules.mixedOffered(voiceAsk("b", number: "12", choices: ["自分"]), people: people))
        let ramen = ReviewItem(id: "r-1", kind: "ramen", question: "人物11 と行った？", answer: "yesno")
        XCTAssertFalse(R1215VRules.mixedOffered(ramen, people: people))
    }

    func testAskBodyHasOnlyTheNumber() throws {
        let body = try XCTUnwrap(R1215VRules.askBody(number: "11", at: t0, timeZone: TimeZone(identifier: "Asia/Tokyo")!))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: String])
        XCTAssertEqual(object["speaker_id"], "11")
        XCTAssertEqual(Set(object.keys), ["speaker_id", "at"])
        XCTAssertNil(R1215VRules.askBody(number: "人物11", at: t0))
        XCTAssertEqual(MothershipOutbox.feature(for: R1215VRules.path), R1215VRules.feature)
    }

    // MARK: 元に戻す

    func testCanUndoOnlyWhileBothAreUnnamed() {
        XCTAssertTrue(R1215VRules.canUndo(record(), people: [person("11"), person("12")]))
        XCTAssertFalse(R1215VRules.canUndo(record(), people: [person("11"), person("12", name: "見本 花子")]))
        XCTAssertFalse(R1215VRules.canUndo(record(undone: true), people: [person("11"), person("12")]))
        XCTAssertFalse(R1215VRules.canUndo(record(), people: [person("11")]))
    }

    // MARK: 人の画面

    func testCandidatesFindNameButtonsAndSkipNotThis() {
        let a = voiceAsk("a", number: "11", choices: ["見本 花子さん", "自分"])
        let b = voiceAsk("b", number: "20", choices: ["見本 太郎", "自分"])
        let line = ReviewItem(id: "c", kind: "speaker_line", question: "この声は 見本 花子 さんですか", answer: "yesno",
                              group: "speaker_line")
        let got = R1215VRules.candidates(for: "見本 花子", items: [a, b, line], notThis: [])
        XCTAssertEqual(got.map(\.id), ["a", "c"])
        XCTAssertEqual(R1215VRules.choice(for: "見本 花子", in: a), "見本 花子さん", "ボタンの言葉のまま答える")
        XCTAssertEqual(R1215VRules.choice(for: "見本 花子", in: line), "yes")
        let skipped = R1215VRules.candidates(for: "見本 花子", items: [a, b, line],
                                             notThis: [R1215VRules.notThisKey("a", "見本 花子")])
        XCTAssertEqual(skipped.map(\.id), ["c"])
    }
}
