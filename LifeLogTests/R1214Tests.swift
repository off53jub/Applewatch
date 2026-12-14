import XCTest
@testable import LifeLog

/// 2026-12-14 の外部レビューの直し（iPhone の分。R1214Rules.swift）。名前・文はすべて作り物
@MainActor
final class R1214Tests: XCTestCase {
    // MARK: - 1. 母艦の答えの found と related

    private func decode(_ json: String) throws -> MothershipAnswer {
        try XCTUnwrap(MothershipAsk.decode(Data(json.utf8)))
    }

    func testFoundNullOrObjectWithSourcesReadsAsFound() throws {
        let row = #"{"n": 1, "day": "2026-12-01", "time": "10:00", "source": "line", "text": "見本の店に7時で"}"#
        let withAudio = #"{"n": 2, "day": "2026-12-01", "time": "10:01", "source": "plaud", "text": "見本の話", "audio": {"name": "a.m4a", "offset": 12.5}}"#
        // 直す前の PC: 最後の出典に音声が無いと null・あるとオブジェクト
        let none = try decode(#"{"found": null, "answer": "7時に決めていました [1]", "sources": [\#(row)]}"#)
        XCTAssertTrue(none.found)
        let object = try decode(#"{"found": {"name": "a.m4a", "offset": 12.5}, "answer": "話していました [1][2]", "sources": [\#(row), \#(withAudio)]}"#)
        XCTAssertTrue(object.found)
        // 音声の場所（知らないキー）は読まずに飛ばし、出典は 2 つとも読める
        XCTAssertEqual(object.sources.map(\.n), [1, 2])
    }

    func testFoundBoolIsUsedAsIs() throws {
        let row = #"{"n": 1, "day": "2026-12-01", "time": "", "source": "line", "text": "見本"}"#
        XCTAssertTrue(try decode(#"{"found": true, "answer": "答え", "sources": []}"#).found)
        XCTAssertFalse(try decode(#"{"found": false, "answer": "答え", "sources": [\#(row)]}"#).found)
    }

    func testNotFoundStaysNotFound() throws {
        let text = R1214.mothershipNotFound
        XCTAssertFalse(try decode(#"{"found": false, "answer": "\#(text)", "sources": []}"#).found)
        XCTAssertFalse(try decode(#"{"found": null, "answer": "\#(text)", "sources": []}"#).found)
        XCTAssertFalse(try decode(#"{"answer": "\#(text)"}"#).found)
        XCTAssertFalse(R1214.mothershipFound(flag: nil, answer: "  ", sourceCount: 0))
        XCTAssertTrue(R1214.mothershipFound(flag: nil, answer: "答えの本文", sourceCount: 0))
    }

    func testRelatedIsReadSeparately() throws {
        let row = #"{"n": 3, "day": "2026-12-02", "time": "09:00", "source": "line", "text": "近い記録", "audio": {"name": "b.m4a"}}"#
        let got = try decode(#"{"found": true, "answer": "答え", "sources": [], "related": [\#(row)]}"#)
        XCTAssertTrue(got.found)
        XCTAssertTrue(got.sources.isEmpty)
        XCTAssertEqual(got.related.map(\.n), [3])
        // related の無い古い PC の答えでも読める
        let old = try decode(#"{"found": true, "answer": "答え", "sources": [\#(row)]}"#)
        XCTAssertEqual(old.sources.map(\.n), [3])
        XCTAssertTrue(old.related.isEmpty)
    }

    // MARK: - 2. PC の文字が届いている区切り

    func testPCTextIsUsedBeforeEndingAsQuiet() {
        // 前: 端末の文字が空・声が 3 秒未満か測れない → PC の文字が届いていても空で終えていた
        XCTAssertTrue(R1214.endsAsQuiet(localEmpty: true, voiceSeconds: 1.2, pcHasText: false))
        XCTAssertTrue(R1214.endsAsQuiet(localEmpty: true, voiceSeconds: nil, pcHasText: false))
        // 後: PC の文字があれば先へ進む（声が測れないときも）
        XCTAssertFalse(R1214.endsAsQuiet(localEmpty: true, voiceSeconds: 1.2, pcHasText: true))
        XCTAssertFalse(R1214.endsAsQuiet(localEmpty: true, voiceSeconds: nil, pcHasText: true))
        // 声がほとんど無いと測れた区切りは、PC の文字があっても今までどおり空で終える
        XCTAssertTrue(R1214.endsAsQuiet(localEmpty: true, voiceSeconds: 0.2, pcHasText: true))
        // 今までどおり先へ進む形
        XCTAssertFalse(R1214.endsAsQuiet(localEmpty: false, voiceSeconds: 0, pcHasText: false))
        XCTAssertFalse(R1214.endsAsQuiet(localEmpty: true, voiceSeconds: 3, pcHasText: false))
    }

    func testPCHasText() {
        XCTAssertFalse(R1214.pcHasText(nil))
        XCTAssertFalse(R1214.pcHasText([]))
        XCTAssertFalse(R1214.pcHasText(["  ", "ご視聴ありがとうございました"]))
        XCTAssertTrue(R1214.pcHasText(["はい"]))
    }

    // MARK: - 3. 直前の区切りを録音の時刻で選ぶ

    private func at(_ hour: Int, _ minute: Int, _ second: Int = 0) -> Date {
        Date(timeIntervalSince1970: 1_800_000_000 + Double(hour * 3600 + minute * 60 + second))
    }

    func testLaterChunkIsNotUsedForEarlierRecording() {
        var recent = R1214Recent<String>()
        recent.add(start: at(18, 0), end: at(18, 5), value: "夕方の話")
        // 18 時の区切りのあとに 10 時の区切りが届いても、18 時の文は渡さない（前は差が負でも通っていた）
        XCTAssertNil(recent.before(at(10, 0), within: 90))
        XCTAssertNil(recent.before(at(10, 0), within: 600))
        // 18:05 に始まる区切りには渡す
        XCTAssertEqual(recent.before(at(18, 5), within: 90), "夕方の話")
    }

    func testPicksNearestEarlierByRecordingTime() {
        var recent = R1214Recent<[String]>()
        recent.add(start: at(10, 0), end: at(10, 5), value: ["見本太郎"])
        recent.add(start: at(18, 0), end: at(18, 5), value: ["見本花子"])
        recent.add(start: at(10, 5), end: at(10, 10), value: ["見本次郎"])
        XCTAssertEqual(recent.before(at(10, 10), within: 600), ["見本次郎"])
        XCTAssertEqual(recent.before(at(10, 14), within: 600), ["見本次郎"])
        XCTAssertNil(recent.before(at(10, 21), within: 600))
        // 少しの重なり（5 秒まで）は直前とみなし、それより大きい重なりは使わない
        var overlap = R1214Recent<String>()
        overlap.add(start: at(9, 0), end: at(9, 5, 4), value: "前")
        XCTAssertEqual(overlap.before(at(9, 5), within: 90), "前")
        XCTAssertNil(overlap.before(at(9, 4, 50), within: 90))
        // 同じ区切り（同じ始まり）は使わない
        XCTAssertNil(overlap.before(at(9, 0), within: 90))
    }

    func testRecentKeepsFewEntries() {
        var recent = R1214Recent<Int>()
        for i in 0..<20 { recent.add(start: at(8, i * 5), end: at(8, i * 5 + 5), value: i) }
        XCTAssertEqual(recent.entries.count, R1214.recentKeep)
        XCTAssertEqual(recent.before(at(9, 40), within: 90), 19)
    }

    // MARK: - 4. PC 待ちのあいだに後ろの区切りを見る

    func testLaterNames() {
        let order = ["a", "b", "c", "d", "e", "f"]
        XCTAssertEqual(R1214.laterNames(after: "b", in: order, has: { _ in false }), ["c", "d", "e"])
        XCTAssertEqual(R1214.laterNames(after: "b", in: order, has: { $0 == "c" }, skip: { $0 == "d" }), ["e", "f"])
        XCTAssertEqual(R1214.laterNames(after: "f", in: order, has: { _ in false }), [])
        XCTAssertEqual(R1214.laterNames(after: "x", in: order, has: { _ in false }), [])
        XCTAssertEqual(R1214.jobTakeOverAfter, 20 * 60)
    }

    // MARK: - 5. 声の候補の 1 位と 2 位が僅差なら保留

    private let names: [String: String] = ["687": "見本太郎", "933": "見本花子"]

    func testVoiceCandCloseSecondIsHeld() {
        let named: (String) -> String? = { [names] in names[$0] }
        let close = [S68Cand(id: "687", score: 0.52), S68Cand(id: "933", score: 0.50)]
        XCTAssertNil(S68VoiceCands.hint(current: "12", media: false, cands: close, named: named))
        // 2 位が自分でも、僅差なら保留
        let closeSelf = [S68Cand(id: "687", score: 0.52), S68Cand(id: SpeakerLabeler.selfID, score: 0.49)]
        XCTAssertNil(S68VoiceCands.hint(current: "12", media: false, cands: closeSelf, named: named))
        // 差が幅より大きければ出す・候補が 1 つなら出す
        let apart = [S68Cand(id: "687", score: 0.60), S68Cand(id: "933", score: 0.50)]
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: apart, named: named)?.id, "687")
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: [S68Cand(id: "687", score: 0.4)], named: named)?.id, "687")
        // 決めた人が 1 位なら、僅差でも出す
        let decided = [S68Cand(id: "933", score: 0.50, decided: true), S68Cand(id: "687", score: 0.51)]
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: decided, named: named)?.id, "933")
        // 人物N のページの名前の候補にも、僅差の行は数えない
        XCTAssertTrue(S68VoiceCands.guesses(for: "12", lineCands: [close], named: named).isEmpty)
    }

    // MARK: - 6. 店の名前が「今いる」話か

    private func shop(_ name: String, _ kind: ShopKind, _ distance: Double) -> ShopCandidate {
        ShopCandidate(id: "apple:" + name, source: .apple, name: name, kind: kind, distance: distance,
                      latitude: 35, longitude: 139, googleID: nil, fetched: Date(timeIntervalSince1970: 1_793_000_000))
    }

    func testPastFutureNegativeMentionsAreWeak() {
        let far = shop("サンプル珈琲", .cafe, 90)
        for text in ["昨日サンプル珈琲に行ったよ", "今度サンプル珈琲に行こう", "サンプル珈琲には行かない"] {
            let ranked = ShopGuess.score([far], text: text, radius: 100)
            XCTAssertEqual(ranked.first?.clues, ["会話に名前（別の時の話かも）"], text)
            XCTAssertEqual(ranked.first?.score ?? 0, 1.1, accuracy: 0.001, text)
        }
        // 近くの店の言葉の手がかりが、別の時に話した店より上に来る
        let near = shop("ミホンベーカリー", .cafe, 5)
        let farStore = shop("サンプル珈琲", .store, 90)
        let ranked = ShopGuess.score([near, farStore], text: "昨日サンプル珈琲に行ったけど、ご注文はこちらで", radius: 100)
        XCTAssertEqual(ranked.first?.name, "ミホンベーカリー")
    }

    func testPresentMentionKeepsFullPoints() {
        let far = shop("サンプル珈琲", .cafe, 90)
        // 1 か所でも今いる話の出方があれば、今までどおり +3
        let text = "昨日サンプル珈琲に行ったけど、やっぱり今日もここのサンプル珈琲のブレンドおいしい"
        let ranked = ShopGuess.score([far], text: text, radius: 100)
        XCTAssertEqual(ranked.first?.clues, ["会話に名前"])
        XCTAssertEqual(ranked.first?.score ?? 0, 3.1, accuracy: 0.001)
        // 名前の一部も同じ（未来の言い方なら弱める）
        let star = shop("スターバックス コーヒー 見本店", .cafe, 60)
        XCTAssertEqual(ShopGuess.score([star], text: "明日スターバックスで待ってるね", radius: 100).first?.clues,
                       ["会話に名前の一部（別の時の話かも）"])
        XCTAssertEqual(ShopGuess.score([star], text: "スターバックスで待ってるね", radius: 100).first?.clues, ["会話に名前の一部"])
    }

    func testMentionIsElsewhere() {
        let said = ShopGuess.normalize("昨日サンプル珈琲に行った")
        XCTAssertTrue(R1214.mentionIsElsewhere(said: said, key: ShopGuess.normalize("サンプル珈琲")))
        XCTAssertFalse(R1214.mentionIsElsewhere(said: said, key: ShopGuess.normalize("見本書房")))
        XCTAssertFalse(R1214.mentionIsElsewhere(said: ShopGuess.normalize("サンプル珈琲おいしい"), key: ShopGuess.normalize("サンプル珈琲")))
    }
}
