import XCTest
@testable import LifeLog

/// s84: 家では iPad、外では時計（S84HomeIPad.swift・Shared/Audio/S84HomeRest.swift）。時刻・名前・住所はすべて作りもの
final class S84HomeIPadTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_798_000_000)
    private func at(_ minutes: Double) -> Date { t0.addingTimeInterval(minutes * 60) }
    private func flag(_ recording: Bool, writtenAt: Double, since: Double) -> S84PadFlag {
        S84PadFlag(recording: recording, at: at(writtenAt), since: at(since), device: "abcd1234")
    }

    // MARK: - 時計を休ませてよいか

    func testRestsOnlyWhenHomeAndPadIsRecording() {
        let good = flag(true, writtenAt: 58, since: 30)
        XCTAssertEqual(S84Rules.decide(flag: good, home: true, now: at(60)), .rest)
        XCTAssertEqual(S84Rules.decide(flag: good, home: false, now: at(60)), .away, "外では時計が録る")
    }

    func testDoubtfulCasesKeepTheWatchRecording() {
        XCTAssertEqual(S84Rules.decide(flag: nil, home: true, now: at(60)), .missing)
        XCTAssertEqual(S84Rules.decide(flag: flag(true, writtenAt: 47, since: 0), home: true, now: at(60)), .stale, "13 分前の便りは古い")
        XCTAssertEqual(S84Rules.decide(flag: flag(true, writtenAt: 75, since: 0), home: true, now: at(60)), .stale, "先の時刻は信じない")
        XCTAssertEqual(S84Rules.decide(flag: flag(false, writtenAt: 59, since: 0), home: true, now: at(60)), .notRecording)
        XCTAssertEqual(S84Rules.decide(flag: flag(true, writtenAt: 59, since: 55), home: true, now: at(60)), .settling)
    }

    // MARK: - 期限つきの休み

    func testWatchComesBackByItselfWhenNotRenewed() {
        let now = t0.timeIntervalSince1970
        let until = S84HomeRest.nextUntil(current: 0, rest: true, now: now)
        XCTAssertEqual(until, now + 30 * 60)
        XCTAssertTrue(S84HomeRest.resting(until: until, now: now + 29 * 60))
        XCTAssertFalse(S84HomeRest.resting(until: until, now: now + 30 * 60), "延長が来なければ録り始める")
        XCTAssertFalse(S84HomeRest.resting(until: now + 3 * 3600, now: now), "おかしな先の時刻では休まない")
        XCTAssertFalse(S84HomeRest.resting(until: 0, now: now))
    }

    func testRenewsOnlyWhenHalfUsed() {
        let now = t0.timeIntervalSince1970
        XCTAssertEqual(S84HomeRest.nextUntil(current: now + 20 * 60, rest: true, now: now), now + 20 * 60, "十分残っていれば送り直さない")
        XCTAssertEqual(S84HomeRest.nextUntil(current: now + 10 * 60, rest: true, now: now), now + 30 * 60)
        XCTAssertEqual(S84HomeRest.nextUntil(current: now + 20 * 60, rest: false, now: now), 0)
    }

    func testWatchReadsOnlyItsOwnKey() {
        let name = "s84.tests"
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        S84HomeRest.readSettings([S84HomeRest.contextKey: 123.0], defaults: defaults)
        XCTAssertEqual(defaults.double(forKey: S84HomeRest.watchKey), 123)
        S84HomeRest.readSettings(["held": false], defaults: defaults)
        XCTAssertEqual(defaults.double(forKey: S84HomeRest.watchKey), 123, "古い iPhone の設定では変えない")
        S84HomeRest.readSettings([S84HomeRest.contextKey: 0.0], defaults: defaults)
        XCTAssertEqual(defaults.double(forKey: S84HomeRest.watchKey), 0)
    }

    // MARK: - iPad

    func testPadStartsOnOpenUnlessStoppedByHand() {
        func starts(isPad: Bool = true, reader: Bool = false, on: Bool = true, recording: Bool = false, stopped: Date? = nil) -> Bool {
            S84Rules.startsOnOpen(isPad: isPad, reader: reader, on: on, recording: recording, stoppedAt: stopped, now: at(0))
        }
        XCTAssertTrue(starts())
        XCTAssertFalse(starts(isPad: false), "iPhone は始めない")
        XCTAssertFalse(starts(reader: true), "読むだけなら始めない")
        XCTAssertFalse(starts(on: false))
        XCTAssertFalse(starts(recording: true))
        XCTAssertFalse(starts(stopped: at(-60)), "手で止めたばかり")
        XCTAssertTrue(starts(stopped: at(-13 * 60)))
    }

    func testPadUsesOnlyAudioAndRecordPaths() {
        for path in ["hello", "jobs", "jobs/20261227-120000.m4a", "transcribe", "speakers", "scene", "records/2026-12-27"] {
            XCTAssertTrue(S84PadPC.allows(path, isPad: true), path)
        }
        for path in ["claude", "llm", "diag", "index", "edits", "edits/ack", "location/stays", "todo", "recordsx"] {
            XCTAssertFalse(S84PadPC.allows(path, isPad: true), path)
            XCTAssertTrue(S84PadPC.allows(path, isPad: false), path)
        }
        XCTAssertEqual(S84PadPC.usable(["jobs", "llm", "records", "semantic"], isPad: true), ["jobs", "records"])
        XCTAssertEqual(S84PadPC.usable(["jobs", "llm"], isPad: false), ["jobs", "llm"])
    }

    func testPadSendsRecordsOnlyFromTheDayItConnected() {
        XCTAssertEqual(S84PadPC.oldest("2026-11-01", since: "2026-12-27", isPad: true), "2026-12-27")
        XCTAssertEqual(S84PadPC.oldest("2026-12-29", since: "2026-12-27", isPad: true), "2026-12-29")
        XCTAssertEqual(S84PadPC.oldest("2026-11-01", since: "2026-12-27", isPad: false), "2026-11-01")
    }

    func testFlagRoundTripHasNoPlace() throws {
        let data = try XCTUnwrap(S84Rules.encode(flag(true, writtenAt: 0, since: 0)))
        XCTAssertEqual(S84Rules.decode(data), flag(true, writtenAt: 0, since: 0))
        let keys = Set(try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any]).keys)
        XCTAssertEqual(keys, ["recording", "at", "since", "device", "v"])
    }

    func testHandoffCardExpires() {
        let card = S84Handoff.Card(address: "192.0.2.1:47615", key: "test-key", at: at(0))
        XCTAssertTrue(S84Handoff.usable(card, now: at(60)))
        XCTAssertFalse(S84Handoff.usable(card, now: at(25 * 60)))
        XCTAssertFalse(S84Handoff.usable(S84Handoff.Card(address: "", key: "test-key", at: at(0)), now: at(1)))
    }
}
