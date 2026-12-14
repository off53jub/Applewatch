import XCTest
@testable import LifeLog

/// 2026-12-14 外部レビュー 2 回目の直し（家の PC と iPhone をまたぐ分。R1214BRules.swift・Canonical.swift）。名前・文はすべて作り物
@MainActor
final class R1214BTests: XCTestCase {
    // MARK: - 1. 母艦の食い違いの印を正本の行で読む

    private func day(_ lines: String) throws -> CanonicalDay {
        let json = #"{"available": true, "day": "2026-12-01", "lines": [\#(lines)]}"#
        return try XCTUnwrap(CanonicalRules.decode(Data(json.utf8), day: "2026-12-01"))
    }

    func testConflictMarksAreRead() throws {
        let a = #"{"time": "10:00:00", "source": "plaud", "speaker": null, "plaud_speaker": "話者1", "text": "見本の集まりは3時から", "conflict_with": ["10:00:08", "bad"], "conflict_why": ["数字"], "speaker_held": true}"#
        let b = #"{"time": "10:00:08", "source": "plaud", "speaker": "見本", "speaker_how": "line", "text": "見本の集まりは4時から", "conflict_with": ["10:00:00"], "conflict_why": ["数字"], "speaker_votes": 2}"#
        let c = #"{"time": "10:00:20", "source": "app", "speaker": null, "text": "見本の補足", "near_plaud": true}"#
        let plain = #"{"time": "10:01:00", "source": "app", "speaker": null, "text": "見本の行"}"#
        let got = try day([a, b, c, plain].joined(separator: ","))
        XCTAssertEqual(got.lines.count, 4)
        let first = got.lines[0], second = got.lines[1], third = got.lines[2], fourth = got.lines[3]
        XCTAssertEqual(first.conflictWith, ["10:00:08"])
        XCTAssertEqual(first.conflictWhy, ["数字"])
        XCTAssertEqual(first.speakerHeld, true)
        XCTAssertEqual(first.who, "PLAUD 話者1（保留）")
        XCTAssertEqual(second.speakerVotes, 2)
        XCTAssertEqual(third.nearPlaud, true)
        XCTAssertFalse(fourth.hasConflict)
        XCTAssertNil(fourth.nearPlaud)
        XCTAssertNil(CanonicalRules.conflictLabel(fourth))
        // 短い 1 行と、開いたときの相手（2 つの候補）
        XCTAssertEqual(CanonicalRules.conflictLabel(first), "時刻に別の記録あり（数字）")
        XCTAssertEqual(CanonicalRules.partners(of: first, in: got.lines).map(\.text), ["見本の集まりは4時から"])
        XCTAssertEqual(CanonicalRules.partners(of: second, in: got.lines).map(\.text), ["見本の集まりは3時から"])
        XCTAssertEqual(CanonicalRules.partners(of: fourth, in: got.lines), [])
    }

    func testBrokenMarksAreDroppedButLineStays() throws {
        let odd = #"{"time": "11:00:00", "source": "plaud", "speaker": "見本", "text": "見本の文", "conflict_with": "10:00:00", "near_plaud": "yes", "speaker_held": true, "speaker_votes": "2"}"#
        let got = try day(odd)
        XCTAssertEqual(got.lines.count, 1)
        XCTAssertFalse(got.lines[0].hasConflict)
        XCTAssertNil(got.lines[0].nearPlaud)
        XCTAssertNil(got.lines[0].speakerHeld)  // 話し手のある行に保留は付けない
        XCTAssertNil(got.lines[0].speakerVotes)
    }

    func testOldSavedCopyWithoutMarksStillDecodes() throws {
        let saved = #"{"day": "2026-12-01", "lines": [{"id": 0, "time": "10:00:00", "source": "app", "text": "見本"}]}"#
        let got = try JSONDecoder().decode(CanonicalDay.self, from: Data(saved.utf8))
        XCTAssertEqual(got.lines.first?.text, "見本")
        XCTAssertNil(got.lines.first?.conflictWith)
    }

    // MARK: - 2. 20 分待った PC の仕事

    func testQueuedJustBefore20MinutesWaitsAndDoneAt20MinutesIsUsed() {
        let before = 19 * 60 + 59.0
        XCTAssertEqual(R1214B.jobPlan(.queued, waited: before, canFront: true), .wait)
        XCTAssertEqual(R1214B.jobPlan(.queued, waited: before, canFront: false), .wait)
        // 20 分で仕上がっていれば、消さずにそれを使う
        XCTAssertEqual(R1214B.jobPlan(.done, waited: 0, canFront: true), .use)
        // 20 分でまだ待ちなら、先に回してもらって待つ（消さない）
        XCTAssertEqual(R1214B.jobPlan(.queued, waited: 20 * 60, canFront: true), .front)
        // 先に回す口の無い古い PC は、今までどおり頼み直しへ（ただし消せたときだけ）
        XCTAssertEqual(R1214B.jobPlan(.queued, waited: 20 * 60, canFront: false), .takeOver)
        // 先に回しても 1 時間（仮）待ったら、頼み直しへ
        XCTAssertEqual(R1214B.jobPlan(.queued, waited: R1214B.frontGiveUpAfter, canFront: true), .takeOver)
    }

    func testWorkingJobKeepsWaiting() {
        let waits: [TimeInterval] = [0, 19 * 60 + 59, 20 * 60, 3 * 3600]
        for waited in waits {
            XCTAssertEqual(R1214B.jobPlan(.working, waited: waited, canFront: true), .wait)
            XCTAssertEqual(R1214B.jobPlan(.working, waited: waited, canFront: false), .wait)
        }
        // 処理中のまま止まった仕事は、受け付けから 6 時間（仮）で待つのをやめ、消さず頼み直さず端末の中で進む
        XCTAssertEqual(R1214B.jobPlan(.working, waited: R1214B.workingGiveUpAfter - 1, canFront: true), .wait)
        XCTAssertEqual(R1214B.jobPlan(.working, waited: R1214B.workingGiveUpAfter, canFront: true), R1214B.JobPlan.none)
        // 送っている途中（PC にまだ無い）は今までどおり 20 分で頼み直し・PC に無ければ今までどおり
        XCTAssertEqual(R1214B.jobPlan(.staged, waited: 19 * 60, canFront: true), .wait)
        XCTAssertEqual(R1214B.jobPlan(.staged, waited: 20 * 60, canFront: true), .takeOver)
        XCTAssertEqual(R1214B.jobPlan(.missing, waited: 0, canFront: true), R1214B.JobPlan.none)
    }

    func testConnectionLostWhileRequestingAgainDoesNotRequestAgain() {
        // 消す途中で通信が切れた
        let lost = R1214B.deleteOutcome(statusCode: nil, body: nil)
        XCTAssertEqual(lost, .failed)
        XCTAssertFalse(R1214B.mayRequestAgain(lost))
        // PC がエラーを返した・合言葉が違う
        XCTAssertFalse(R1214B.mayRequestAgain(R1214B.deleteOutcome(statusCode: 500, body: nil)))
        XCTAssertFalse(R1214B.mayRequestAgain(R1214B.deleteOutcome(statusCode: 401, body: nil)))
        // 消えた・もう無かったときだけ頼み直す
        XCTAssertTrue(R1214B.mayRequestAgain(R1214B.deleteOutcome(statusCode: 200, body: Data(#"{"deleted": true}"#.utf8))))
        XCTAssertTrue(R1214B.mayRequestAgain(R1214B.deleteOutcome(statusCode: 404, body: nil)))
        // そのあいだに仕上がった・文字にし始めた（PC が 409 で残した）
        let done = R1214B.deleteOutcome(statusCode: 409, body: Data(#"{"id": "a.m4a", "status": "done", "deleted": false}"#.utf8))
        let busy = R1214B.deleteOutcome(statusCode: 409, body: Data(#"{"id": "a.m4a", "status": "working", "deleted": false}"#.utf8))
        XCTAssertEqual(done, .done)
        XCTAssertEqual(busy, .busy)
        XCTAssertFalse(R1214B.mayRequestAgain(done))
        XCTAssertFalse(R1214B.mayRequestAgain(busy))
    }

    func testDeleteOnlyAfterReceivedAndSaved() {
        XCTAssertTrue(R1214B.mayDeleteAfterUse(received: true, savedOnDevice: true))
        XCTAssertFalse(R1214B.mayDeleteAfterUse(received: true, savedOnDevice: false))
        XCTAssertFalse(R1214B.mayDeleteAfterUse(received: false, savedOnDevice: true))
    }
}
