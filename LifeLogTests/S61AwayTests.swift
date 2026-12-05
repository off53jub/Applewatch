import XCTest
@testable import LifeLog

/// s61: 家の iPad は外出中は録音を止める・外出中の iPad の行に印（S61Away.swift）。時刻・音声の名前はすべて作りもの
final class S61AwayTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_796_600_000)

    private func at(_ minutes: Double) -> Date { t0.addingTimeInterval(minutes * 60) }

    private func flag(_ state: String, writtenAt: Double, since: Double) -> S61Presence {
        S61Presence(state: state, at: at(writtenAt), since: at(since), device: "abcd1234")
    }

    // MARK: - 案 1 iPad が止めるか

    func testPausesOnlyWhenFreshAwayFlagHasLastedLongEnough() {
        let now = at(60)
        // 新しい「出ている」が 15 分続いている → 止める
        XCTAssertEqual(S61AwayRules.decide(flag: flag("away", writtenAt: 58, since: 45), now: now, isPad: true, on: true), .pause)
        // 出たばかり（5 分）→ まだ録る（コンビニくらいでは止めない）
        XCTAssertEqual(S61AwayRules.decide(flag: flag("away", writtenAt: 58, since: 55), now: now, isPad: true, on: true),
                       .record(.settling))
        // ちょうど 10 分 → 止める
        XCTAssertEqual(S61AwayRules.decide(flag: flag("away", writtenAt: 59, since: 50), now: now, isPad: true, on: true), .pause)
    }

    func testResumesImmediatelyWhenHome() {
        let now = at(60)
        XCTAssertEqual(S61AwayRules.decide(flag: flag("home", writtenAt: 59, since: 59), now: now, isPad: true, on: true),
                       .record(.home), "家に戻ったら、続いた長さに関係なくすぐ録る")
        XCTAssertEqual(S61AwayRules.decide(flag: flag("unknown", writtenAt: 59, since: 0), now: now, isPad: true, on: true),
                       .record(.unknown), "自宅が分からない iPhone の印では止めない")
    }

    func testStaleOrMissingFlagKeepsRecording() {
        let now = at(120)
        XCTAssertEqual(S61AwayRules.decide(flag: nil, now: now, isPad: true, on: true), .record(.missing))
        // 41 分前に書いた「出ている」→ 古いので録る（同期の不調で家の会話を落とさない）
        XCTAssertEqual(S61AwayRules.decide(flag: flag("away", writtenAt: 79, since: 0), now: now, isPad: true, on: true),
                       .record(.stale))
        // 39 分前ならまだ新しい
        XCTAssertEqual(S61AwayRules.decide(flag: flag("away", writtenAt: 81, since: 0), now: now, isPad: true, on: true), .pause)
        // ずっと先の時刻の印（時計のずれ）は信じない
        XCTAssertEqual(S61AwayRules.decide(flag: flag("away", writtenAt: 140, since: 0), now: now, isPad: true, on: true),
                       .record(.stale))
    }

    func testOnlyPadAndOnlyWhenSwitchOn() {
        let away = flag("away", writtenAt: 59, since: 0)
        XCTAssertEqual(S61AwayRules.decide(flag: away, now: at(60), isPad: false, on: true), .record(.notPad), "iPhone は止めない")
        XCTAssertEqual(S61AwayRules.decide(flag: away, now: at(60), isPad: true, on: false), .record(.off), "切っていれば止めない")
    }

    func testSinceAfterWrittenTimeIsClamped() {
        // since が書いた時刻より後（おかしい）なら、書いた時刻から数える
        let odd = flag("away", writtenAt: 50, since: 70)
        XCTAssertEqual(S61AwayRules.decide(flag: odd, now: at(55), isPad: true, on: true), .record(.settling))
        XCTAssertEqual(S61AwayRules.decide(flag: odd, now: at(61), isPad: true, on: true), .pause)
    }

    func testFlagRoundTripAndBadData() throws {
        let f = flag("away", writtenAt: 1, since: 0)
        let data = try XCTUnwrap(S61AwayRules.encode(f))
        let text = String(decoding: data, as: UTF8.self)
        XCTAssertFalse(text.contains("latitude") || text.contains("longitude"), "位置は書かない")
        let back = try XCTUnwrap(S61AwayRules.decode(data))
        XCTAssertEqual(back.state, "away")
        XCTAssertEqual(back.at.timeIntervalSince1970, f.at.timeIntervalSince1970, accuracy: 1)
        XCTAssertNil(S61AwayRules.decode(Data(#"{"state": "dancing", "at": "2026-12-05T00:00:00Z", "since": "2026-12-05T00:00:00Z"}"#.utf8)))
        XCTAssertNil(S61AwayRules.decode(Data("だめ".utf8)))
        // 古い形（device・v の無いもの）も読める
        XCTAssertNotNil(S61AwayRules.decode(Data(#"{"state": "home", "at": "2026-12-05T00:00:00Z", "since": "2026-12-05T00:00:00Z"}"#.utf8)))
    }

    // MARK: - iPhone の「家にいる・出ている」

    func testPhoneStateUsesFreshSureSampleThenRegion() {
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: false, regionAway: true, sampleIsHome: false, sampleAge: 10, sampleAccuracy: 20),
                       "unknown", "自宅を登録していなければ分からない")
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: true, regionAway: true, sampleIsHome: true, sampleAge: 60, sampleAccuracy: 30),
                       "home", "新しく確かな位置が自宅なら家")
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: true, regionAway: false, sampleIsHome: false, sampleAge: 60, sampleAccuracy: 30),
                       "away", "新しく確かな位置が自宅でなければ出ている")
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: true, regionAway: true, sampleIsHome: true, sampleAge: 3600, sampleAccuracy: 30),
                       "away", "古い位置なら見張りの答え")
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: true, regionAway: false, sampleIsHome: false, sampleAge: 60, sampleAccuracy: 900),
                       "home", "粗い位置なら見張りの答え")
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: true, regionAway: false, sampleIsHome: nil, sampleAge: nil, sampleAccuracy: nil),
                       "home")
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: true, regionAway: false, sampleIsHome: false, sampleAge: 600, sampleAccuracy: 30,
                                               regionAge: 60), "home", "帰ってきた知らせが位置より新しければ知らせのほう")
        XCTAssertEqual(S61AwayRules.phoneState(hasHome: true, regionAway: true, sampleIsHome: true, sampleAge: 60, sampleAccuracy: 30,
                                               regionAge: 600), "home", "位置が知らせより新しければ位置のほう")
    }

    // MARK: - 出入りの覚え

    func testHistoryAddsOnlyChangesAndKnowsSince() {
        var h: [S61AwayRules.Change] = []
        h = S61AwayRules.adding("home", at: at(0), to: h, now: at(0))
        h = S61AwayRules.adding("home", at: at(5), to: h, now: at(5))
        h = S61AwayRules.adding("away", at: at(10), to: h, now: at(10))
        h = S61AwayRules.adding("away", at: at(15), to: h, now: at(15))
        XCTAssertEqual(h.map(\.state), ["home", "away"])
        XCTAssertEqual(S61AwayRules.since(h), at(10))
        XCTAssertNil(S61AwayRules.since([]))
        // 30 日より前は捨てる（区切りの前の最後の 1 つは残す）
        let later = t0.addingTimeInterval(40 * 86400)
        var old: [S61AwayRules.Change] = (0..<5).map { S61AwayRules.Change(at: at(Double($0) * 60), state: $0 % 2 == 0 ? "home" : "away") }
        old = S61AwayRules.adding("away", at: later, to: old, now: later)
        XCTAssertEqual(old.count, 2)
        XCTAssertEqual(old.first?.at, at(240))
    }

    func testAwayWindowsSkipLeadAndTail() {
        let h = [S61AwayRules.Change(at: at(0), state: "home"),
                 S61AwayRules.Change(at: at(60), state: "away"),
                 S61AwayRules.Change(at: at(180), state: "home"),
                 S61AwayRules.Change(at: at(200), state: "away"),
                 S61AwayRules.Change(at: at(205), state: "home"),   // 5 分だけ → 窓にならない
                 S61AwayRules.Change(at: at(300), state: "away")]
        let windows = S61AwayRules.awayWindows(h, now: at(400))
        XCTAssertEqual(windows.count, 2)
        XCTAssertEqual(windows[0].start, at(70), "出てから 10 分は付けない")
        XCTAssertEqual(windows[0].end, at(175), "戻る 5 分前まで")
        XCTAssertEqual(windows[1].start, at(310))
        XCTAssertEqual(windows[1].end, at(395), "続いている外出は今まで")
        // 「分からない」に変わったら、そこで外出は終わり（付けすぎない）
        let unknown = [S61AwayRules.Change(at: at(0), state: "away"), S61AwayRules.Change(at: at(60), state: "unknown")]
        XCTAssertEqual(S61AwayRules.awayWindows(unknown, now: at(400)).first?.end, at(55))
    }

    // MARK: - 案 2 iPad の行に印

    private func line(_ minutes: Double, audio: String?, speaker: String? = "人物100001", id: String? = "100001",
                      media: String? = nil) -> ConversationLog.Line {
        var l = ConversationLog.Line(time: at(minutes), speaker: speaker, text: "見本")
        l.audio = audio
        l.speakerID = id
        l.media = media
        return l
    }

    func testTagsOnlyPadLinesInsideAwayWindows() {
        let padNames: Set<String> = ["20300101-010000.m4a", "20300101-020000.m4a", "20300101-030000.m4a"]
        let mine: Set<String> = ["20300101-030000.m4a", "20300101-040000.m4a", "20300101-050000-w.m4a"]
        let isPeer: (String) -> Bool = { padNames.contains($0) }
        let isMine: (String) -> Bool = { mine.contains($0) }
        let windows = [DateInterval(start: at(70), end: at(175))]
        func tag(_ l: ConversationLog.Line) -> Bool {
            S61AwayRules.shouldTag(l, windows: windows, isPeer: isPeer, isMine: isMine)
        }
        XCTAssertTrue(tag(line(100, audio: "20300101-010000.m4a")), "外出中の iPad の行")
        XCTAssertTrue(tag(line(100, audio: "20300101-010000.m4a", speaker: "自分", id: "me")), "iPad が自分と聞いた行も（本人はいなかった）")
        XCTAssertFalse(tag(line(65, audio: "20300101-010000.m4a")), "出てすぐの行は残す")
        XCTAssertFalse(tag(line(178, audio: "20300101-010000.m4a")), "帰りぎわの行は残す")
        XCTAssertFalse(tag(line(100, audio: "20300101-040000.m4a")), "iPhone の行には付けない")
        XCTAssertFalse(tag(line(100, audio: "20300101-050000-w.m4a")), "時計の行には付けない")
        XCTAssertFalse(tag(line(100, audio: "20300101-030000.m4a")), "両方に同じ名前があれば付けない（取り違えない）")
        XCTAssertFalse(tag(line(100, audio: "20300101-060000.m4a")), "だれの音声か分からなければ付けない")
        XCTAssertFalse(tag(line(100, audio: nil)), "音声の名前の無い行には付けない")
        XCTAssertFalse(tag(line(100, audio: "20300101-010000.m4a", media: "テレビ")), "もう印のある行はそのまま")
        XCTAssertFalse(S61AwayRules.isPadLine(audio: "20300101-010000-i.m4a", isPeer: { _ in true }, isMine: { _ in false }),
                       "取り込んだ音声は iPad の行ではない")
    }

    func testMarkableFromPCSkipsWatchAndMarked() {
        XCTAssertTrue(S61AwayRules.markableFromPC(line(0, audio: "20300101-010000.m4a", speaker: "自分", id: "me")))
        XCTAssertTrue(S61AwayRules.markableFromPC(line(0, audio: nil)))
        XCTAssertFalse(S61AwayRules.markableFromPC(line(0, audio: "20300101-010000-w.m4a")))
        XCTAssertFalse(S61AwayRules.markableFromPC(line(0, audio: "20300101-010000.m4a", media: "テレビ")))
    }

    func testDaysCoverOnlyRecentDaysTouchingWindows() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        let now = Date(timeIntervalSince1970: 1_893_499_200)  // 2030-01-01 12:00 UTC
        let earlier = DateInterval(start: now.addingTimeInterval(-30 * 3600), end: now.addingTimeInterval(-26 * 3600))
        XCTAssertEqual(S61AwayRules.days(for: [earlier], now: now, calendar: calendar), ["2029-12-31"])
        let span = DateInterval(start: now.addingTimeInterval(-14 * 3600), end: now.addingTimeInterval(-1 * 3600))
        XCTAssertEqual(S61AwayRules.days(for: [span], now: now, calendar: calendar), ["2030-01-01", "2029-12-31"])
        let old = DateInterval(start: now.addingTimeInterval(-10 * 86400), end: now.addingTimeInterval(-9 * 86400))
        XCTAssertEqual(S61AwayRules.days(for: [old], now: now, calendar: calendar), [], "3 日より前は見ない（家の PC の夜の分に任せる）")
    }

    func testPCKindIsAcceptedByMediaFeed() throws {
        let json = """
        {"available": true, "items": [
          {"id": "2030-01-01|2030-01-01T03:00:00.000Z", "day": "2030-01-01", "line_time": "2030-01-01T03:00:00.000Z",
           "kind": "家の iPad（外出中）", "source": "ipad_away"}
        ]}
        """
        let marks = try XCTUnwrap(S53MediaRules.decode(Data(json.utf8)))
        XCTAssertEqual(marks.map(\.kind), [S61AwayRules.kind])
    }
}
