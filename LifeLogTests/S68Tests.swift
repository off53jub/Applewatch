import XCTest
@testable import LifeLog

/// s68: 家の PC の声の候補を行・人物N のページに出す（S68VoiceCands.swift）。数・名前はすべて作りもの
final class S68Tests: XCTestCase {
    private let names: [String: String] = ["687": "見本太郎", "933": "見本花子"]
    private var named: (String) -> String? { { [names] in names[$0] } }

    private func cand(_ id: String, _ score: Double, decided: Bool? = nil) -> S68Cand {
        S68Cand(id: id, score: score, decided: decided)
    }

    private func line(_ audio: String, _ offset: Double, time: String? = nil, _ cands: [S68Cand]) -> S68CandLine {
        S68CandLine(audio: audio, offset: offset, line_time: time, decided: nil, cands: cands)
    }

    // MARK: 行との結び付け

    func testMatchByAudioAndOffset() {
        let lines = [line("a.m4a", 45.51, [cand("687", 0.5)]), line("a.m4a", 50.15, [cand("933", 0.4)]),
                     line("b.m4a", 45.51, [cand("933", 0.6)])]
        let t = Date(timeIntervalSince1970: 1_800_000_000)
        // 記録の offset は丸めていない（45.514 → PC は 45.51）
        XCTAssertEqual(S68VoiceCands.match(audio: "a.m4a", offset: 45.514, time: t, in: lines)?.cands.first?.id, "687")
        XCTAssertEqual(S68VoiceCands.match(audio: "b.m4a", offset: 45.506, time: t, in: lines)?.cands.first?.id, "933")
        // 0.011 秒より離れていれば当てない・音声が違えば当てない・音声が無ければ当てない
        XCTAssertNil(S68VoiceCands.match(audio: "a.m4a", offset: 45.53, time: t, in: lines))
        XCTAssertNil(S68VoiceCands.match(audio: "c.m4a", offset: 45.51, time: t, in: lines))
        XCTAssertNil(S68VoiceCands.match(audio: nil, offset: 45.51, time: t, in: lines))
    }

    func testMatchFallsBackToLineTimeOnSameAudio() {
        let when = Date(timeIntervalSince1970: 1_800_000_000.51)
        let lines = [line("a.m4a", 3.0, time: PCJSON.string(when), [cand("687", 0.5)])]
        // offset が合わなくても、同じ音声で時刻が 1 秒以内なら当てる（/speaker-check と同じ合わせ方）
        XCTAssertNotNil(S68VoiceCands.match(audio: "a.m4a", offset: 9.0, time: when.addingTimeInterval(0.4), in: lines))
        XCTAssertNil(S68VoiceCands.match(audio: "a.m4a", offset: 9.0, time: when.addingTimeInterval(1.5), in: lines))
        XCTAssertNil(S68VoiceCands.match(audio: "b.m4a", offset: 9.0, time: when, in: lines))
        // offset が無い行も時刻で
        XCTAssertNotNil(S68VoiceCands.match(audio: "a.m4a", offset: nil, time: when, in: lines))
    }

    // MARK: 行に出すか

    func testHintShowsNamedTopThatDiffersFromLabel() {
        let cands = [cand("687", 0.543), cand("933", 0.241)]
        // 今の札が人物N（名前なし）
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: cands, named: named),
                       S68Hint(id: "687", name: "見本太郎", score: 0.543, decided: false))
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: cands, named: named)?.text, "見本太郎さんかも")
        // 今の札が別の名前のある人・札が無い
        XCTAssertNotNil(S68VoiceCands.hint(current: "933", media: false, cands: cands, named: named))
        XCTAssertNotNil(S68VoiceCands.hint(current: nil, media: false, cands: cands, named: named))
    }

    func testHintHiddenWhenTopEqualsLabel() {
        XCTAssertNil(S68VoiceCands.hint(current: "687", media: false, cands: [cand("687", 0.7), cand("933", 0.5)], named: named))
    }

    func testHintHiddenWhenScoreLow() {
        XCTAssertNil(S68VoiceCands.hint(current: "12", media: false, cands: [cand("687", 0.349)], named: named))
        XCTAssertNotNil(S68VoiceCands.hint(current: "12", media: false, cands: [cand("687", S68VoiceCands.minScore)], named: named))
        XCTAssertEqual(S68VoiceCands.minScore, 0.35)
    }

    func testHintHiddenForSelfUnnamedAndMedia() {
        // 自分が 1 位なら、2 位に名前のある人がいても出さない
        XCTAssertNil(S68VoiceCands.hint(current: "12", media: false, cands: [cand("me", 0.6), cand("687", 0.5)], named: named))
        // 名前の無い人物N どうしの候補は出さない
        XCTAssertNil(S68VoiceCands.hint(current: "12", media: false, cands: [cand("40", 0.8)], named: named))
        // テレビなどの行には出さない・候補が無ければ出さない
        XCTAssertNil(S68VoiceCands.hint(current: "12", media: true, cands: [cand("687", 0.8)], named: named))
        XCTAssertNil(S68VoiceCands.hint(current: "12", media: false, cands: [], named: named))
    }

    func testHintPrefersDecidedThenScore() {
        // 決めた人が並びの 1 位
        let decided = [cand("933", 0.5, decided: true), cand("687", 0.6)]
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: decided, named: named)?.id, "933")
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: decided, named: named)?.decided, true)
        // 決めた人がいなければ点のいちばん高い人（並びが崩れていても）
        XCTAssertEqual(S68VoiceCands.hint(current: "12", media: false, cands: [cand("933", 0.4), cand("687", 0.6)], named: named)?.id,
                       "687")
    }

    func testNamedLookupSkipsSelfUnnamedHidden() {
        var hidden = SpeakerLabeler.Person(id: "5", name: "隠した人", context: nil)
        hidden.hidden = true
        let people = [SpeakerLabeler.Person(id: SpeakerLabeler.selfID, name: nil, context: nil),
                      SpeakerLabeler.Person(id: "12", name: nil, context: nil),
                      SpeakerLabeler.Person(id: "687", name: "見本太郎", context: nil), hidden]
        let look = S68VoiceCands.namedLookup(people)
        XCTAssertEqual(look("687"), "見本太郎")
        XCTAssertNil(look(SpeakerLabeler.selfID))
        XCTAssertNil(look("12"))
        XCTAssertNil(look("5"))
    }

    // MARK: 人物N のページの名前の候補

    func testGuessesCollectPerUnnamedVoice() {
        let lines: [[S68Cand]] = [
            [cand("687", 0.6), cand("933", 0.3)],
            [cand("687", 0.5)],
            [cand("933", 0.7)],
            [cand("687", 0.2)],              // 点が低い → 数えない
            [cand("me", 0.9), cand("687", 0.5)],  // 自分が 1 位 → 数えない
            [cand("40", 0.9)],              // 名前の無い人 → 数えない
        ]
        let got = S68VoiceCands.guesses(for: "12", lineCands: lines, named: named)
        XCTAssertEqual(got.map(\.target), ["687", "933"])
        XCTAssertEqual(got[0].count, 2)
        XCTAssertEqual(got[0].mean, 0.55, accuracy: 1e-9)
        XCTAssertEqual(got[0].reason, "声が近い（0.55）")
        XCTAssertEqual(got[1].reason, "声が近い（0.70）")
        XCTAssertEqual(S68VoiceCands.rank(got[0]), 4)
        XCTAssertEqual(S68VoiceCands.rank(S68VoiceGuess(target: "933", name: "見本花子", mean: 0.4, count: 1)), 2)
        XCTAssertTrue(S68VoiceCands.isVoiceCand([got[0].reason]))
        XCTAssertFalse(S68VoiceCands.isVoiceCand(["声がよく似ている", "予定「会議」の参加者（2回）"]))
        // その声自身は候補にしない
        XCTAssertTrue(S68VoiceCands.guesses(for: "687", lineCands: [[cand("687", 0.9)]], named: named).isEmpty)
    }

    // MARK: 読む・覚える

    func testDecodeFeed() throws {
        let json = """
        {"available": true, "day": "2026-12-07", "generated_at": "2026-12-08T03:47:19+09:00", "version": 1,
         "lines": [{"audio": "20261207-073433-w.m4a", "offset": 45.51, "line_time": "2026-12-06T22:35:18.510Z",
                    "decided": false, "cands": [{"person": "n:687", "id": "687", "score": 0.543},
                                                {"person": "me", "id": "me", "score": 0.241}]},
                   {"audio": "a.m4a", "offset": 3.0, "decided": true,
                    "cands": [{"person": "n:687", "id": "687", "score": 0.62, "decided": true}]}]}
        """
        let lines = try XCTUnwrap(S68VoiceCands.decode(Data(json.utf8), day: "2026-12-07"))
        XCTAssertEqual(lines.count, 2)
        XCTAssertEqual(lines[0].cands.map(\.id), ["687", "me"])
        XCTAssertEqual(lines[0].line_time, "2026-12-06T22:35:18.510Z")
        XCTAssertNil(lines[0].cands[0].decided)
        XCTAssertEqual(lines[1].cands[0].decided, true)
        XCTAssertNil(lines[1].line_time)
        // 別の日の答え・available でない答えは使わない。空の日は空
        XCTAssertNil(S68VoiceCands.decode(Data(json.utf8), day: "2026-12-06"))
        XCTAssertNil(S68VoiceCands.decode(Data(#"{"available": false}"#.utf8), day: "2026-12-07"))
        XCTAssertEqual(S68VoiceCands.decode(Data(#"{"available": true, "day": "2026-12-07", "lines": []}"#.utf8),
                                            day: "2026-12-07"), [])
        XCTAssertNil(S68VoiceCands.decode(Data(#"{"error": "not found"}"#.utf8), day: "2026-12-07"))
    }

    func testWorthKeepingDropsSelfOnlyAndLowLines() {
        let lines = [line("a.m4a", 1, [cand("me", 0.8)]), line("a.m4a", 2, [cand("687", 0.2)]),
                     line("a.m4a", 3, [cand("me", 0.8), cand("687", 0.4)])]
        XCTAssertEqual(S68VoiceCands.worthKeeping(lines).map(\.offset), [3])
    }

    func testFetchTimingAndDays() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        XCTAssertTrue(S68VoiceCands.shouldFetch(nil, now: now))
        XCTAssertFalse(S68VoiceCands.shouldFetch((fetched: now.addingTimeInterval(-1800), count: 0), now: now))
        XCTAssertTrue(S68VoiceCands.shouldFetch((fetched: now.addingTimeInterval(-3600), count: 0), now: now))
        XCTAssertFalse(S68VoiceCands.shouldFetch((fetched: now.addingTimeInterval(-3600), count: 10), now: now))
        XCTAssertTrue(S68VoiceCands.shouldFetch((fetched: now.addingTimeInterval(-12 * 3600), count: 10), now: now))
        // 時計が戻ったら読み直す
        XCTAssertTrue(S68VoiceCands.shouldFetch((fetched: now.addingTimeInterval(600), count: 10), now: now))

        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        let noon = calendar.date(from: DateComponents(year: 2026, month: 12, day: 8, hour: 12))!
        XCTAssertEqual(S68VoiceCands.days(now: noon, calendar: calendar), ["2026-12-07", "2026-12-06"])
    }

    func testIndexGroupsByAudioInOrder() {
        let idx = S68VoiceCands.index([line("b.m4a", 5, []), line("a.m4a", 9, []), line("a.m4a", 2, [])])
        XCTAssertEqual(idx["a.m4a"]?.map(\.offset), [2, 9])
        XCTAssertEqual(idx["b.m4a"]?.count, 1)
    }
}
