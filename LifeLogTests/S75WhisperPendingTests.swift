import XCTest
@testable import LifeLog

/// s75（2026-12-12）: 家の PC の Whisper が GPU の空きを待っている間の答え（`whisper_pending`）の扱いを確かめる。
/// 1. PC の答えの印を読める（印の無い、ふだんの答えと古い PC の答えも今までどおり読める）
/// 2. Whisper 抜きの答えは「多数決で書けた区切り」として覚えない（夜の聞き直しでもう一度 PC に送るため）
/// 3. 夜の聞き直しで待ってもう一度聞くのは、決めた回数まで
@MainActor
final class S75WhisperPendingTests: XCTestCase {
    func testReplyDecodesWhisperPendingMark() throws {
        let json = #"{"lines":[{"start":1.0,"end":2.5,"text":"明日行きます"}],"seconds":3.2,"engines":["haas"],"whisper_pending":true}"#
        let reply = try JSONDecoder().decode(PCReply.self, from: Data(json.utf8))
        XCTAssertEqual(reply.whisper_pending, true)
        XCTAssertEqual(reply.engines ?? [], ["haas"])
        XCTAssertEqual(reply.lines.count, 1)
    }

    func testReplyWithoutMarkStillDecodes() throws {
        // ふだんの答え（Whisper が GPU にある）と古い PC の答えには印が無い
        let usual = #"{"lines":[],"seconds":0.4,"engines":["haas","whisper"]}"#
        let reply = try JSONDecoder().decode(PCReply.self, from: Data(usual.utf8))
        XCTAssertNil(reply.whisper_pending)
        XCTAssertEqual(reply.engines?.count, 2)
        let old = #"{"lines":[],"seconds":0.4}"#
        let oldReply = try JSONDecoder().decode(PCReply.self, from: Data(old.utf8))
        XCTAssertNil(oldReply.whisper_pending)
        XCTAssertNil(oldReply.engines)
    }

    func testJobResultCarriesTheMark() throws {
        // 後で受け取る文字起こし（GET /jobs/<名前>）の結果にも同じ印が入る
        let json = #"{"status":"done","result":{"lines":[],"seconds":8.1,"engines":["haas"],"whisper_pending":true}}"#
        let reply = try XCTUnwrap(JobReply.decode(Data(json.utf8)))
        XCTAssertEqual(reply.status, "done")
        XCTAssertEqual(reply.result?.whisper_pending, true)
    }

    func testPendingAnswerIsNotRememberedAsEnsemble() {
        // ふだん: モデルが 2 つ以上なら「多数決で書けた」
        XCTAssertTrue(NightlyRecheck.countsAsEnsemble(engineCount: 2, whisperPending: false))
        XCTAssertTrue(NightlyRecheck.countsAsEnsemble(engineCount: 3, whisperPending: false))
        // モデルが 1 つ（この PC で Whisper を待っている間）は、印が無くても覚えない（前から）
        XCTAssertFalse(NightlyRecheck.countsAsEnsemble(engineCount: 1, whisperPending: false))
        XCTAssertFalse(NightlyRecheck.countsAsEnsemble(engineCount: 1, whisperPending: true))
        // 軽いモデルが 2 つある PC でも、Whisper 抜きの答えは覚えない（夜にもう一度送る）
        XCTAssertFalse(NightlyRecheck.countsAsEnsemble(engineCount: 2, whisperPending: true))
        XCTAssertFalse(NightlyRecheck.countsAsEnsemble(engineCount: 0, whisperPending: false))
    }

    func testNightAsksAgainOnlyAFewTimes() {
        XCTAssertFalse(NightlyRecheck.shouldAskAgain(whisperPending: false, asked: 0))
        var asked = 0
        while NightlyRecheck.shouldAskAgain(whisperPending: true, asked: asked) { asked += 1 }
        XCTAssertEqual(asked, NightlyRecheck.whisperRetryLimit)
        XCTAssertFalse(NightlyRecheck.shouldAskAgain(whisperPending: true, asked: NightlyRecheck.whisperRetryLimit))
        // 待つ時間の合計は、1 回の聞き直しで 2 分より短い（夜の聞き直しを長く止めない）
        XCTAssertLessThan(Double(NightlyRecheck.whisperRetryLimit) * NightlyRecheck.whisperRetryWait, 120)
        XCTAssertGreaterThan(NightlyRecheck.whisperRetryWait, 0)
    }
}
