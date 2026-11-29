import XCTest
@testable import LifeLog

/// s40（2026-11-29）届くのは後でいい（電池優先）と、精度を最上級に固定。Shared/Audio/S40BatteryFirst.swift
final class S40BatteryFirstTests: XCTestCase {
    private func fresh(_ name: String) -> UserDefaults {
        UserDefaults(suiteName: "s40-\(name)-\(UUID().uuidString)")!
    }

    // MARK: 電池優先: 実際に使う値だけを上書きする

    func testOverridesOnlyWhileOn() {
        // オンのあいだ: 待機モード・すぐ送る・直接送るは使わない。外出モードと「家を出ている」は使う
        XCTAssertFalse(S40BatteryFirst.standby(true, on: true))
        XCTAssertFalse(S40BatteryFirst.fastSend(true, on: true))
        XCTAssertTrue(S40BatteryFirst.awayMode(false, on: true))
        XCTAssertTrue(S40BatteryFirst.phoneAway(false, on: true))
        XCTAssertFalse(S40BatteryFirst.directAllowed(on: true, charging: false, rescueWindow: false))
        // 充電中と送り直しの窓だけは直接送ってよい
        XCTAssertTrue(S40BatteryFirst.directAllowed(on: true, charging: true, rescueWindow: false))
        XCTAssertTrue(S40BatteryFirst.directAllowed(on: true, charging: false, rescueWindow: true))
    }

    func testOffKeepsEverySavedSetting() {
        for saved in [true, false] {
            XCTAssertEqual(S40BatteryFirst.standby(saved, on: false), saved)
            XCTAssertEqual(S40BatteryFirst.fastSend(saved, on: false), saved)
            XCTAssertEqual(S40BatteryFirst.awayMode(saved, on: false), saved)
            XCTAssertEqual(S40BatteryFirst.phoneAway(saved, on: false), saved)
        }
        XCTAssertTrue(S40BatteryFirst.directAllowed(on: false, charging: false, rescueWindow: false))
    }

    func testStartsOffAndDoesNotTouchOtherKeys() {
        let defaults = fresh("keys")
        defaults.set(true, forKey: "standby")
        defaults.set(false, forKey: HolidayRules.awayModeKey)
        XCTAssertFalse(S40BatteryFirst.isOn(defaults: defaults), "初めはオフ")
        S40BatteryFirst.set(true, now: Date(timeIntervalSince1970: 100), defaults: defaults)
        XCTAssertTrue(S40BatteryFirst.isOn(defaults: defaults))
        XCTAssertEqual(S40BatteryFirst.changedAt(defaults: defaults), 100)
        // 個々の設定はそのまま
        XCTAssertTrue(defaults.bool(forKey: "standby"))
        XCTAssertFalse(defaults.bool(forKey: HolidayRules.awayModeKey))
        S40BatteryFirst.set(false, now: Date(timeIntervalSince1970: 200), defaults: defaults)
        XCTAssertFalse(S40BatteryFirst.isOn(defaults: defaults))
        XCTAssertTrue(defaults.bool(forKey: "standby"))
    }

    // MARK: 電池優先: iPhone と時計のあいだ（新しいほうを採る）

    func testTravelsBothWaysAndNewerWins() {
        let phone = fresh("phone")
        let watch = fresh("watch")
        S40BatteryFirst.set(true, now: Date(timeIntervalSince1970: 1000), defaults: phone)
        var context: [String: Any] = [:]
        S40BatteryFirst.addSettings(to: &context, defaults: phone)
        XCTAssertTrue(S40BatteryFirst.receive(context, defaults: watch))
        XCTAssertTrue(S40BatteryFirst.isOn(defaults: watch))
        // 同じ値をもう一度受けても何もしない
        XCTAssertFalse(S40BatteryFirst.receive(context, defaults: watch))
        // 時計で切った（新しい）あとに、iPhone の古い context が届いても戻らない
        S40BatteryFirst.set(false, now: Date(timeIntervalSince1970: 2000), defaults: watch)
        XCTAssertFalse(S40BatteryFirst.receive(context, defaults: watch))
        XCTAssertFalse(S40BatteryFirst.isOn(defaults: watch))
        // 時計の切り替えは iPhone に届く
        XCTAssertTrue(S40BatteryFirst.receive(S40BatteryFirst.userInfo(defaults: watch), defaults: phone))
        XCTAssertFalse(S40BatteryFirst.isOn(defaults: phone))
        // 時刻が NSNumber でも読める
        XCTAssertTrue(S40BatteryFirst.receive([S40BatteryFirst.key: true, S40BatteryFirst.atKey: NSNumber(value: 3000.0)],
                                              defaults: phone))
    }

    func testOldContextWithoutKeysChangesNothing() {
        let watch = fresh("old")
        S40BatteryFirst.set(true, now: Date(timeIntervalSince1970: 50), defaults: watch)
        // 古い iPhone の context（鍵が無い）・時刻の無い値は読まない
        XCTAssertFalse(S40BatteryFirst.receive(["chunkLength": "short", "skipSilence": true], defaults: watch))
        XCTAssertFalse(S40BatteryFirst.receive([S40BatteryFirst.key: false], defaults: watch))
        XCTAssertTrue(S40BatteryFirst.isOn(defaults: watch))
    }

    func testSettingsContextCarriesKeysNextToOldOnes() {
        var context: [String: Any] = [:]
        ChunkCutter.addSettings(to: &context)
        XCTAssertNotNil(context[S40BatteryFirst.key] as? Bool)
        XCTAssertNotNil(context[S40BatteryFirst.atKey] as? Double)
        // 今までの鍵もそのまま（古い時計は知らない鍵を読み飛ばす）
        XCTAssertNotNil(context[ChunkCutter.lengthKey])
        XCTAssertNotNil(context[S39WatchPower.onKey])
    }

    // MARK: 精度を最上級に固定

    func testBitrateFixedAt48k() throws {
        XCTAssertEqual(RecordingExperiment.defaultBitrate, 48_000)
        XCTAssertEqual(RecordingExperiment.bitrate(combo: nil, meeting: false, meetingRate: RecordingExperiment.meetingBitrate), 48_000)
        XCTAssertEqual(RecordingExperiment.watchBitrate(), 48_000)
        // 時計への指図（古い時計も従う）も 48kbps
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        let now = try XCTUnwrap(cal.date(from: DateComponents(year: 2026, month: 11, day: 30, hour: 10)))
        let plan = S26UWatchPlan.make(base: .short, combo: nil, now: now, calendar: cal)
        XCTAssertEqual(plan.bitrate, 48_000)
        XCTAssertEqual(S26UWatchPlan.bitrate(local: 32_000, plan: plan, meeting: false, now: now), 48_000)
        // 区切りの長さは設定のまま
        XCTAssertEqual(plan.length, ChunkCutter.Length.short.rawValue)
    }

    func testExperimentEndedEvenWhenSettingsSayOn() {
        let defaults = UserDefaults.standard
        let keys = [RecordingExperiment.onKey, RecordingExperiment.startKey, S22Watch.hourlyOnKey, S22Watch.hourlyStartKey]
        let saved = keys.map { defaults.object(forKey: $0) }
        defer { for (key, value) in zip(keys, saved) { defaults.set(value, forKey: key) } }
        let today = RecordingExperiment.dayKey(.now)
        RecordingExperiment.isOn = true
        RecordingExperiment.start = today
        defaults.set(true, forKey: S22Watch.hourlyOnKey)
        defaults.set(today, forKey: S22Watch.hourlyStartKey)
        XCTAssertTrue(RecordingExperiment.ended)
        XCTAssertFalse(RecordingExperiment.active)
        XCTAssertNil(RecordingExperiment.current())
        XCTAssertNil(S22Watch.hourlyNow())
        // 時計には「オフ」と伝える（古い時計も実験をやめる）。設定の値そのものは残る
        var context: [String: Any] = [:]
        ChunkCutter.addSettings(to: &context)
        XCTAssertEqual(context[RecordingExperiment.onKey] as? Bool, false)
        XCTAssertEqual(context[S22Watch.hourlyOnKey] as? Bool, false)
        XCTAssertTrue(RecordingExperiment.isOn)
        XCTAssertTrue(defaults.bool(forKey: S22Watch.hourlyOnKey))
    }

    func testNoVoiceDropIsAlwaysOff() {
        let defaults = UserDefaults.standard
        let saved = defaults.object(forKey: VoiceGate.enabledKey)
        defer { defaults.set(saved, forKey: VoiceGate.enabledKey) }
        VoiceGate.enabled = true
        XCTAssertTrue(VoiceGate.enabled, "保存されている値は残す")
        XCTAssertFalse(VoiceGate.effective)
        XCTAssertFalse(VoiceGate.shouldDrop(tonalFrames: 0, enabled: VoiceGate.effective, meeting: false))
        var context: [String: Any] = [:]
        ChunkCutter.addSettings(to: &context)
        XCTAssertEqual(context[VoiceGate.enabledKey] as? Bool, false, "古い時計にも「捨てない」と伝える")
    }

    func testRetiredSettingsLeaveTheList() {
        XCTAssertTrue(S40Accuracy.retiredSettingIDs.contains(VoiceGate.enabledKey))
        XCTAssertTrue(S40Accuracy.retiredSettingIDs.contains(RecordingExperiment.onKey))
        XCTAssertTrue(S40Accuracy.retiredSettingIDs.contains(S22Watch.hourlyOnKey))
    }
}
