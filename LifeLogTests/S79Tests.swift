import XCTest
@testable import LifeLog

/// s79（2026-12-13）母艦の「追記 33」のアプリの分の決まり。LifeLog/S79Rules.swift・Shared/Audio/S79WatchWake.swift。
/// 名前・声・時刻はすべて作り物。
final class S79Tests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_800_000_000)

    // MARK: - 設定

    /// 試しの 2 つ（時計を起こす・開いたら 3 分録る）と電池の知らせは初めはオフ、ほかは初めはオン
    func testDefaults() {
        let suite = "s79tests.defaults"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        defer { defaults.removePersistentDomain(forName: suite) }
        for key in [S79Settings.wakeWatchKey, S79Settings.openProbeKey, S79Settings.watchBatteryNoticeKey,
                    S79Settings.riskStandbyKey] {   // 33-15 は先に 2 日測る（初めはオフ）
            XCTAssertFalse(S79Settings.isOn(key, defaults: defaults), key)
        }
        for key in [S79Settings.autoQuietKey, S79Settings.morningOneKey, S79Settings.askInAppKey, S79Settings.gapKindsKey,
                    S79Settings.lateSummaryKey, S79Settings.peerMergePhoneKey,
                    S79Settings.stitchLateKey, S79Settings.longSplitKey] {
            XCTAssertTrue(S79Settings.isOn(key, defaults: defaults), key)
        }
        defaults.set(false, forKey: S79Settings.autoQuietKey)
        XCTAssertFalse(S79Settings.isOn(S79Settings.autoQuietKey, defaults: defaults))
        defaults.set(true, forKey: S79Settings.wakeWatchKey)
        XCTAssertTrue(S79Settings.isOn(S79Settings.wakeWatchKey, defaults: defaults))
    }

    func testDailyCount() {
        let suite = "s79tests.count"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        defer { defaults.removePersistentDomain(forName: suite) }
        XCTAssertEqual(S79Count.today("k", day: "2026-12-13", defaults: defaults), 0)
        S79Count.bump("k", day: "2026-12-13", defaults: defaults)
        S79Count.bump("k", day: "2026-12-13", defaults: defaults)
        XCTAssertEqual(S79Count.today("k", day: "2026-12-13", defaults: defaults), 2)
        // 日が変わったら 0 から
        XCTAssertEqual(S79Count.today("k", day: "2026-12-14", defaults: defaults), 0)
        S79Count.bump("k", day: "2026-12-14", defaults: defaults)
        XCTAssertEqual(S79Count.today("k", day: "2026-12-14", defaults: defaults), 1)
    }

    // MARK: - 33-1 開かれない知らせを便りへ下げる

    func testAutoQuietPicksUnopenedKinds() {
        let sums: [String: Int] = [
            "notice.shown.s23count": 18, "notice.opened.s23count": 1,
            "notice.shown.night-mood": 12,
            "notice.shown.tasks": 13, "notice.opened.tasks": 2,
            "notice.shown.good-tonight": 4,
            "notice.shown.watch-silent": 9,
            "notice.shown.watch-battery": 10,
            "notice.shown.taskDue": 7,
            "notice.shown.morning-brief": 13,
            "notice.shown.digest-morning": 13,
            "notice.opened.other-thing": 3,
        ]
        // 5 通以上出て開いたのが 1 通以下。録音が止まった系・期限・朝のまとめ・便りは下げない
        XCTAssertEqual(S79AutoQuiet.candidates(sums: sums, kept: [], already: []), ["night-mood", "s23count"])
        // 本人が戻した種類・もう下げてある種類は選ばない
        XCTAssertEqual(S79AutoQuiet.candidates(sums: sums, kept: ["s23count"], already: []), ["night-mood"])
        XCTAssertEqual(S79AutoQuiet.candidates(sums: sums, kept: [], already: ["night-mood"]), ["s23count"])
        // ボタンで答えた数も「開いた」に数える
        var acted = sums
        acted["notice.acted.night-mood"] = 2
        XCTAssertEqual(S79AutoQuiet.candidates(sums: acted, kept: [], already: []), ["s23count"])
        // 届いてから 15 分以内にアプリを開いた数（S38A）も「開いた」に数える（2026-12-14 のレビュー）
        var openedApp = sums
        openedApp[S38AOpened.appKindPrefix + "night-mood"] = 3
        XCTAssertEqual(S79AutoQuiet.candidates(sums: openedApp, kept: [], already: []), ["s23count"])
        // 門を通らない種類・出かける録音の問い・iPhone の録音が止まった知らせは、数が満たしても候補にしない
        let others: [String: Int] = ["notice.shown.brief": 9, "notice.shown.placeAsk": 9, "notice.shown.knowGeo": 9,
                                     "notice.shown.s23resumephone": 9]
        XCTAssertEqual(S79AutoQuiet.candidates(sums: others, kept: [], already: []), [])
    }

    func testAutoQuietNeverTouchesRecordingAndDue() {
        for kind in ["phone-stopped", "watch-silent", "watch-not-recording", "watch-battery", "stall", "pc-silent",
                     "fresh", "taskDue", "signExpiry", "urgent", "morning-brief", "digest-morning", "bundle"] {
            XCTAssertTrue(S79AutoQuiet.isProtected(kind), kind)
            XCTAssertFalse(S79AutoQuiet.swallows(kind: kind, demoted: [kind], on: true), kind)
        }
        for kind in ["night-mood", "good-tonight", "tasks", "s23count"] {
            XCTAssertFalse(S79AutoQuiet.isProtected(kind), kind)
        }
        XCTAssertTrue(S79AutoQuiet.swallows(kind: "night-mood", demoted: ["night-mood"], on: true))
        XCTAssertFalse(S79AutoQuiet.swallows(kind: "night-mood", demoted: ["night-mood"], on: false), "設定を切れば前のとおり出す")
        XCTAssertFalse(S79AutoQuiet.swallows(kind: "night-mood", demoted: [], on: true))
    }

    // MARK: - 33-2 朝の知らせを 1 通に

    func testMorningFoldOnlyWhenBriefComesFirst() {
        let slot = t0.addingTimeInterval(5400)
        func folds(on: Bool = true, morningOne: Bool = true, briefAt: Date?) -> Bool {
            S79MorningOne.folds(on: on, morningOne: morningOne, briefAt: briefAt, digestSlot: slot, now: t0)
        }
        XCTAssertTrue(folds(briefAt: t0.addingTimeInterval(3600)))
        XCTAssertTrue(folds(briefAt: slot), "同じ時刻なら混ぜる")
        XCTAssertFalse(folds(briefAt: t0.addingTimeInterval(7200)), "朝の便りのほうが先なら混ぜない")
        XCTAssertFalse(folds(briefAt: t0.addingTimeInterval(-60)), "もう出た朝のまとめには混ぜない")
        XCTAssertFalse(folds(briefAt: nil))
        XCTAssertFalse(folds(on: false, briefAt: t0.addingTimeInterval(3600)))
        XCTAssertFalse(folds(morningOne: false, briefAt: t0.addingTimeInterval(3600)))
    }

    func testMorningFoldText() {
        XCTAssertEqual(S79MorningOne.title(base: "昨日と今日", count: 4), "昨日と今日（ほかの便り 4 件）")
        XCTAssertEqual(S79MorningOne.title(base: "昨日と今日", count: 0), "昨日と今日")
        XCTAssertEqual(S79MorningOne.line(titles: ["A", "B", "A", "C", "D"]), "ほかの便り: D・C・A など")
        XCTAssertEqual(S79MorningOne.line(titles: ["A", "A"]), "ほかの便り: A")
        XCTAssertNil(S79MorningOne.line(titles: []))
        XCTAssertEqual(S79MorningOne.body(base: "本文", titles: []), "本文")
        XCTAssertEqual(S79MorningOne.body(base: "本文", titles: ["A"]), "本文\nほかの便り: A")
        XCTAssertEqual(S79MorningOne.body(base: "", titles: ["A"]), "ほかの便り: A")
    }

    func testDigestLeavesOutWhatTheBriefCarried() {
        let rows: [(title: String, at: Double)] = [("a", 100), ("b", 200), ("c", 300)]
        // 朝のまとめ（250 に出る）に 200 までの分を載せた → 便りには、そのあとの分だけ
        XCTAssertEqual(S79MorningOne.leftForDigest(rows: rows, carriedUntil: 200, foldFireAt: 250, previousSlot: 50), ["c"])
        // 混ぜた朝のまとめが前の便りより前のものなら、何も除かない
        XCTAssertEqual(S79MorningOne.leftForDigest(rows: rows, carriedUntil: 200, foldFireAt: 40, previousSlot: 50), ["a", "b", "c"])
        // 混ぜていない
        XCTAssertEqual(S79MorningOne.leftForDigest(rows: rows, carriedUntil: 0, foldFireAt: 0, previousSlot: 50), ["a", "b", "c"])
        // 全部載せた
        XCTAssertEqual(S79MorningOne.leftForDigest(rows: rows, carriedUntil: 300, foldFireAt: 400, previousSlot: 50), [])
    }

    // MARK: - 33-3 問いは知らせで出さない

    func testQuestionsStayInTheApp() {
        let question = S24NoticeRules.lane(identifier: "s23-count-1700000000", category: "s23count")
        XCTAssertEqual(question, .question)
        XCTAssertTrue(S79AskInApp.drops(lane: question, on: true))
        XCTAssertFalse(S79AskInApp.drops(lane: question, on: false), "設定を切れば前のとおり")
        for lane in S24NoticeRules.Lane.allCases where lane != .question {
            XCTAssertFalse(S79AskInApp.drops(lane: lane, on: true), lane.rawValue)
        }
    }

    // MARK: - 33-6 「届いていません」を 3 つに分ける

    func testWatchGapKinds() {
        XCTAssertEqual(S79WatchGap.kind(holding: nil, pcHolds: false, swapping: false), .notRecording)
        XCTAssertEqual(S79WatchGap.kind(holding: false, pcHolds: false, swapping: false), .notRecording)
        XCTAssertEqual(S79WatchGap.kind(holding: true, pcHolds: false, swapping: false), .holding)
        XCTAssertEqual(S79WatchGap.kind(holding: nil, pcHolds: true, swapping: false), .holding)
        XCTAssertEqual(S79WatchGap.kind(holding: true, pcHolds: true, swapping: true), .swapping)
        // いつもの待ちで鳴らすのは 1 つ目だけ
        XCTAssertEqual(S79WatchGap.Kind.allCases.filter { S79WatchGap.rings($0) }, [.notRecording])
        // 1 つ目の待ちは、前と同じ（10 分。溜めているあいだは s78 の 30 分）
        XCTAssertEqual(S79WatchGap.wait(.notRecording, base: 600), 600)
        XCTAssertEqual(S79WatchGap.wait(.notRecording, base: 1800), 1800)
        // 2 つ目・3 つ目は長い待ちのあとでだけ（まったく出さないにはしない）
        XCTAssertEqual(S79WatchGap.wait(.holding, base: 1800), 120 * 60)
        XCTAssertEqual(S79WatchGap.wait(.swapping, base: 600), 60 * 60)
        XCTAssertEqual(S79WatchGap.wait(.swapping, base: 2 * 3600), 2 * 3600, "いつもの待ちより短くはしない")
        for kind in S79WatchGap.Kind.allCases where !S79WatchGap.rings(kind) {
            XCTAssertGreaterThan(S79WatchGap.wait(kind, base: S78WatchHold.holdingQuiet), S78WatchHold.holdingQuiet, kind.rawValue)
        }
    }

    func testSwappingWindow() {
        func swapping(phone: TimeInterval? = nil, mismatch: TimeInterval? = nil) -> Bool {
            S79WatchGap.swapping(phoneChangedAt: phone.map { t0.addingTimeInterval($0) },
                                 mismatchSince: mismatch.map { t0.addingTimeInterval($0) }, now: t0)
        }
        XCTAssertFalse(swapping())
        XCTAssertTrue(swapping(phone: -600))
        XCTAssertFalse(swapping(phone: -3600), "30 分（仮）を過ぎたら入れ替え中とは言わない")
        XCTAssertTrue(swapping(mismatch: -60))
        XCTAssertFalse(swapping(mismatch: -86400), "版が違うまま 1 日たったら、入れ替え中ではない")
        XCTAssertFalse(swapping(phone: 600), "先の時刻は見ない")
    }

    // MARK: - 33-12 時計のアプリを iPhone から起こす

    func testShouldWakeWatch() {
        func wake(on: Bool = true, paired: Bool = true, held: Bool = false, wanted: Bool? = true, recording: Bool? = true,
                  seen: TimeInterval? = -700, asked: TimeInterval? = nil, count: Int = 0,
                  quiet: TimeInterval = S79WatchWake.quietAfter) -> Bool {
            S79WatchWake.shouldWake(on: on, paired: paired, held: held, wanted: wanted, recording: recording,
                                    lastSeen: seen.map { t0.addingTimeInterval($0) }, lastAsked: asked.map { t0.addingTimeInterval($0) },
                                    askedToday: count, now: t0, quiet: quiet)
        }
        // 録音しているつもりのまま、便りが 10 分（仮）無い
        XCTAssertTrue(wake())
        XCTAssertFalse(wake(seen: -300), "まだ便りが新しい")
        // 時計が「つもりなのに録音していない」と言っている
        XCTAssertTrue(wake(recording: false, seen: 0))
        // 古い時計（つもりを言ってこない）は「録音している」で代える
        XCTAssertTrue(wake(wanted: nil, recording: true))
        XCTAssertFalse(wake(wanted: nil, recording: false))
        // 起こさないとき
        XCTAssertFalse(wake(on: false), "初めはオフ")
        XCTAssertFalse(wake(paired: false))
        XCTAssertFalse(wake(held: true), "録音を休む場所")
        XCTAssertFalse(wake(wanted: false), "止めるボタンで止めた")
        XCTAssertFalse(wake(seen: nil))
        XCTAssertFalse(wake(asked: -300), "前に起こしてから 10 分（仮）たっていない")
        XCTAssertTrue(wake(asked: -700))
        XCTAssertFalse(wake(count: S79WatchWake.dailyCap), "1 日の上限")
        XCTAssertFalse(wake(quiet: 1800), "溜めているあいだは 30 分待つ")
    }

    func testWakeRecovered() {
        XCTAssertTrue(S79WatchWake.recovered(askedAt: t0, recording: true, at: t0.addingTimeInterval(120)))
        XCTAssertFalse(S79WatchWake.recovered(askedAt: t0, recording: true, at: t0.addingTimeInterval(400)))
        XCTAssertFalse(S79WatchWake.recovered(askedAt: t0, recording: false, at: t0.addingTimeInterval(120)))
        XCTAssertFalse(S79WatchWake.recovered(askedAt: t0, recording: true, at: t0.addingTimeInterval(-10)))
        XCTAssertFalse(S79WatchWake.recovered(askedAt: nil, recording: true, at: t0))
    }

    // MARK: - 33-15 危ない時間だけ待機させる

    func testRiskReasons() {
        func reason(phone: Int = 500, watch: String? = "500", charging: Bool? = false, battery: Double? = 0.9,
                    seen: TimeInterval? = -60) -> String? {
            S79RiskStandby.reason(phoneBuild: phone, watchBuild: watch, charging: charging, battery: battery,
                                  seenAt: seen.map { t0.addingTimeInterval($0) }, now: t0)
        }
        XCTAssertNil(reason())
        XCTAssertEqual(reason(watch: "498"), "version")
        XCTAssertEqual(reason(watch: "502"), "version")
        XCTAssertNil(reason(watch: "1"), "手元のビルドは見ない")
        XCTAssertNil(reason(phone: 1, watch: "498"))
        XCTAssertNil(reason(watch: nil))
        XCTAssertEqual(reason(charging: true), "charging")
        XCTAssertEqual(reason(battery: 0.25), "battery")
        XCTAssertNil(reason(battery: 0.30), "30%（仮）ちょうどは危なくない")
        XCTAssertNil(reason(charging: true, seen: -3 * 3600), "時計の様子が古い")
        XCTAssertNil(reason(charging: true, seen: nil))
        XCTAssertEqual(reason(watch: "498", seen: nil), "version", "版のずれは、様子が古くても危ない")
    }

    /// 設定が切れている・危なくないときは、前と同じ（待機モードがオン・電池優先でない・時計が録音中）
    func testStandbyIsUnchangedWhenNotRisky() {
        for saved in [true, false] {
            for batteryFirst in [true, false] {
                for recording in [true, false] {
                    for wanted in [true, false] {
                        let old = S40BatteryFirst.standby(saved, on: batteryFirst) && recording
                        XCTAssertEqual(S79RiskStandby.wantsStandby(saved: saved, batteryFirst: batteryFirst, watchRecording: recording,
                                                                   watchWanted: wanted, risky: true, on: false), old)
                        XCTAssertEqual(S79RiskStandby.wantsStandby(saved: saved, batteryFirst: batteryFirst, watchRecording: recording,
                                                                   watchWanted: wanted, risky: false, on: true), old)
                        // 電池優先でなければ、危ない時間でも前と同じ
                        if !batteryFirst {
                            XCTAssertEqual(S79RiskStandby.wantsStandby(saved: saved, batteryFirst: false, watchRecording: recording,
                                                                       watchWanted: wanted, risky: true, on: true), old)
                        }
                    }
                }
            }
        }
    }

    func testStandbyDuringRiskUnderBatteryFirst() {
        func wants(saved: Bool = true, recording: Bool, wanted: Bool) -> Bool {
            S79RiskStandby.wantsStandby(saved: saved, batteryFirst: true, watchRecording: recording, watchWanted: wanted,
                                        risky: true, on: true)
        }
        XCTAssertTrue(wants(recording: true, wanted: true))
        XCTAssertTrue(wants(recording: false, wanted: true), "時計が録るつもりなのに止まっているときこそ待機させる")
        XCTAssertFalse(wants(recording: false, wanted: false), "時計を止めてあるなら待機させない")
        XCTAssertFalse(wants(saved: false, recording: true, wanted: true), "待機モードそのものが切ってあれば動かさない")
    }

    func testRiskMeterSteps() {
        // 数え始め
        var s = S79RiskStandby.step(since: 0, startLevel: -1, active: true, level: 0.8, now: 1000)
        XCTAssertEqual([s.minutes, s.dropPct], [0, 0])
        XCTAssertEqual(s.since, 1000)
        XCTAssertEqual(s.level, 0.8)
        // 1 分に満たないあいだは、何も足さず数え始めも動かさない
        s = S79RiskStandby.step(since: 1000, startLevel: 0.8, active: true, level: 0.8, now: 1030)
        XCTAssertEqual([s.minutes, s.dropPct], [0, 0])
        XCTAssertEqual(s.since, 1000)
        // 2 分と少し・電池 3% 減
        s = S79RiskStandby.step(since: 1000, startLevel: 0.8, active: true, level: 0.77, now: 1125)
        XCTAssertEqual([s.minutes, s.dropPct], [2, 3])
        XCTAssertEqual(s.since, 1120)
        XCTAssertEqual(s.level, 0.77)
        // 終わり
        s = S79RiskStandby.step(since: 1000, startLevel: 0.8, active: false, level: 0.79, now: 1600)
        XCTAssertEqual([s.minutes, s.dropPct], [10, 1])
        XCTAssertEqual(s.since, 0)
        // 電池が分からない・増えた（充電した）ときは減りを数えない
        s = S79RiskStandby.step(since: 1000, startLevel: 0.8, active: false, level: -1, now: 1600)
        XCTAssertEqual(s.dropPct, 0)
        s = S79RiskStandby.step(since: 1000, startLevel: 0.5, active: false, level: 0.9, now: 1600)
        XCTAssertEqual(s.dropPct, 0)
        // 数えていない
        s = S79RiskStandby.step(since: 0, startLevel: -1, active: false, level: 0.8, now: 1000)
        XCTAssertEqual([s.minutes, s.dropPct], [0, 0])
        XCTAssertEqual(s.since, 0)
    }

    // MARK: - 33-28 遅れて届いた日のまとめ

    func testLateDayWaitsUntilSettled() {
        func decide(first: TimeInterval? = -3600, last: TimeInterval? = -600, lines: Int = 30, left: Int? = 0,
                    redoneOn: String? = nil) -> S79LateDay.Action {
            S79LateDay.decide(first: first.map { t0.addingTimeInterval($0) }, last: last.map { t0.addingTimeInterval($0) },
                              lines: lines, leftOnWatch: left, redoneOn: redoneOn, today: "2026-12-13", now: t0)
        }
        XCTAssertEqual(decide(first: nil, last: nil), .asBefore, "遅れて届いた覚えが無い日は前のとおり")
        XCTAssertEqual(decide(lines: 5), .asBefore, "少しだけなら前のとおり（書き足し）")
        XCTAssertEqual(decide(), .wait, "まだ届いている途中")
        XCTAssertEqual(decide(first: -5 * 3600, last: -4 * 3600), .redo, "3 時間（仮）静かになった")
        XCTAssertEqual(decide(first: -5 * 3600, last: -4 * 3600, left: 3), .wait, "時計にまだ残っている")
        XCTAssertEqual(decide(first: -5 * 3600, last: -4 * 3600, left: nil), .redo, "時計の残りが分からなければ待たない")
        XCTAssertEqual(decide(first: -40 * 3600, last: -600, left: 3), .redo, "36 時間（仮）より長くは待たない")
        XCTAssertEqual(decide(first: -5 * 3600, last: -4 * 3600, redoneOn: "2026-12-13"), .wait, "作り直しは 1 日 1 回まで")
        XCTAssertEqual(decide(first: -5 * 3600, last: -4 * 3600, redoneOn: "2026-12-12"), .redo)
    }

    // MARK: - 33-35 開いたら 3 分だけ iPhone も録る

    func testOpenProbe() {
        func start(on: Bool = true, isPad: Bool = false, phone: Bool = false, held: Bool = false, watch: Bool = true,
                   seen: TimeInterval? = -60, last: TimeInterval? = nil, count: Int = 0) -> Bool {
            S79OpenProbe.shouldStart(on: on, isPad: isPad, phoneRecording: phone, held: held, watchRecording: watch,
                                     watchSeenAt: seen.map { t0.addingTimeInterval($0) }, last: last.map { t0.addingTimeInterval($0) },
                                     countToday: count, now: t0)
        }
        XCTAssertTrue(start())
        XCTAssertFalse(start(on: false), "初めはオフ")
        XCTAssertFalse(start(isPad: true))
        XCTAssertFalse(start(phone: true), "もう iPhone で録っている")
        XCTAssertFalse(start(held: true), "録音を休む場所")
        XCTAssertFalse(start(watch: false), "比べる相手（時計）が録っていない")
        XCTAssertFalse(start(seen: -3600), "時計の様子が古い")
        XCTAssertFalse(start(seen: nil))
        XCTAssertFalse(start(last: -600), "前の試しから 30 分（仮）たっていない")
        XCTAssertTrue(start(last: -2400))
        XCTAssertFalse(start(count: S79OpenProbe.dailyCap), "1 日の上限")
        XCTAssertEqual(S79OpenProbe.seconds, 180)
    }

    // MARK: - 33-39 iPad の人物N を iPhone の帳面に寄せる

    private func unit(_ v: [Float]) -> [Float] {
        let n = sqrt(v.reduce(0) { $0 + $1 * $1 })
        return v.map { $0 / n }
    }

    private func voice(_ v: [Float], at offset: TimeInterval = 0) -> SpeakerLabeler.Voice {
        SpeakerLabeler.Voice(embedding: unit(v), pinned: false, added: t0.addingTimeInterval(offset), model: SpeakerLabeler.model)
    }

    private func person(_ id: String, name: String? = nil, voices: [SpeakerLabeler.Voice] = [],
                        peer: [SpeakerLabeler.Voice]? = nil, seconds: Double = 60, updated: Date? = nil) -> SpeakerLabeler.Person {
        var p = SpeakerLabeler.Person(id: id, name: name, context: nil, voices: voices, seconds: seconds,
                                      lastHeard: t0, updated: updated, hidden: nil)
        p.peerVoices = peer
        return p
    }

    private func isPhoneNumber(_ id: String) -> Bool { (Int(id) ?? 0) < 100_000 }

    private let a: [Float] = [1, 0, 0]
    private let a2: [Float] = [1, 0.05, 0]
    private let b: [Float] = [0, 1, 0]

    private func plan(_ people: [SpeakerLabeler.Person], keep: Set<String> = [], apart: Set<[String]> = [],
                      limit: Float = 0.30) -> [String] {
        S79PeerMerge.plan(people, isOwn: isPhoneNumber, keep: keep, apart: apart, limit: limit).map { "\($0.source)>\($0.target)" }
    }

    func testPhoneMergesPadNumberIntoPhoneNumber() {
        let source = person("100001", peer: [voice(a), voice(a2, at: 1)])
        let target = person("23", voices: [voice(a), voice(a2, at: 1)])
        XCTAssertEqual(plan([source, target]), ["100001>23"])
        // iPad から見たとき（この端末の番号＝100000〜）は、何も寄せない（向きは iPad → iPhone の 1 つだけ）
        let padView = S79PeerMerge.plan([source, target], isOwn: { !self.isPhoneNumber($0) }, keep: [], apart: [], limit: 0.30)
        XCTAssertTrue(padView.isEmpty)
    }

    func testPeerMergeSkipsUnsafePairs() {
        let source = person("100001", peer: [voice(a), voice(a2, at: 1)])
        let target = person("23", voices: [voice(a), voice(a2, at: 1)])
        XCTAssertEqual(plan([source, target], apart: [["100001", "23"]]), [], "同じ区切りで別の声とされた 2 人")
        XCTAssertEqual(plan([source, target], keep: ["23"]), [], "まとめた記録のある声")
        XCTAssertEqual(plan([source, target], keep: ["100001"]), [])
        XCTAssertEqual(plan([source, person("23", voices: [voice(b), voice(b, at: 1)])]), [], "声が遠い")
        XCTAssertEqual(plan([source, person("23", name: "見本", voices: [voice(a), voice(a2, at: 1)])]), [], "名前のある人へは寄せない")
        XCTAssertEqual(plan([source, person("23", voices: [voice(a)])]), [], "寄せ先の声が 1 つだけ")
        XCTAssertEqual(plan([person("100001", peer: [voice(a)]), target]), [], "寄せ元の声が 1 つだけ")
        XCTAssertEqual(plan([person("100001", peer: [voice(a), voice(a2, at: 1)], updated: t0), target]), [], "手で変えた声")
        // 名前のある人とも同じくらい近ければ寄せない
        XCTAssertEqual(plan([source, target, person("24", name: "見本", voices: [voice(a), voice(a2, at: 1)])]), [])
    }

    func testPeerMergeIsStricterThanTheUsualLine() {
        // 近さ 0.28: ふだんの線（0.30）には入るが、s79 の線（0.30 − 0.04）には入らない
        let c: [Float] = [0.72, 0.694, 0]
        let source = person("100001", peer: [voice(c), voice(c, at: 1)])
        let target = person("23", voices: [voice(a), voice(a, at: 1)])
        XCTAssertEqual(plan([source, target]), [])
        XCTAssertEqual(plan([source, target], limit: 0.36), ["100001>23"])
    }

    func testPeerMergeOnePerTargetPerNight() {
        let people = [
            person("100001", peer: [voice(a), voice(a2, at: 1)], seconds: 90),
            person("100002", peer: [voice(a), voice(a2, at: 1)], seconds: 30),
            person("23", voices: [voice(a), voice(a2, at: 1)]),
        ]
        // iPad の側で同じ人が 2 つの番号に割れていても、1 つの寄せ先に寄せるのは 1 晩に 1 人（長く話したほうから）
        XCTAssertEqual(plan(people), ["100001>23"])
        // この端末（iPhone）のほかの人物N とも同じくらい近ければ、どちらにも寄せない
        XCTAssertEqual(plan(people + [person("24", voices: [voice(a), voice(a2, at: 1)])]), [])
        XCTAssertEqual(S79PeerMerge.maxMerges, 10)
    }

    // MARK: - 33-40 遅れて届いた区切りを元の会話につなぐ

    private func piece(_ start: TimeInterval, _ end: TimeInterval, media: Bool = false, work: Bool = false,
                       other: Bool = false) -> S79Stitch.Piece {
        S79Stitch.Piece(start: t0.addingTimeInterval(start), end: t0.addingTimeInterval(end), media: media, work: work, other: other)
    }

    private func mark(_ offsets: TimeInterval...) -> Set<Double> {
        Set(offsets.map { t0.addingTimeInterval($0).timeIntervalSince1970 })
    }

    func testStitchPlan() {
        // W（ふつうに閉じた）・L（遅れて届いた）・X（遅れが届いて途中で閉じた）・Y（X の続き）・Z（離れた会話）
        let pieces = [piece(0, 600), piece(660, 720), piece(3600, 4200), piece(4260, 4800), piece(9000, 9100)]
        let plan = S79Stitch.plan(pieces, gap: 300, marked: mark(660, 3600), apart: [])
        XCTAssertEqual(plan, [t0.addingTimeInterval(660), t0.addingTimeInterval(4260)])
        // 上限
        XCTAssertEqual(S79Stitch.plan(pieces, gap: 300, marked: mark(660, 3600), apart: [], limit: 1), [t0.addingTimeInterval(660)])
        // 印が無ければ何もしない（ふつうに分かれた会話はつながない）
        XCTAssertEqual(S79Stitch.plan(pieces, gap: 300, marked: [], apart: []), [])
        // 3 つに割れた会話も 1 つに戻る
        let three = [piece(0, 100), piece(160, 200), piece(260, 300)]
        XCTAssertEqual(S79Stitch.plan(three, gap: 300, marked: mark(0), apart: []),
                       [t0.addingTimeInterval(160), t0.addingTimeInterval(260)])
    }

    func testStitchNeverJoinsTheseOnes() {
        let marked = mark(660)
        func joins(_ prev: S79Stitch.Piece, _ cur: S79Stitch.Piece, apart: Set<Double> = []) -> Bool {
            S79Stitch.joins(prev: prev, cur: cur, gap: 300, marked: marked, apart: apart)
        }
        XCTAssertTrue(joins(piece(0, 600), piece(660, 720)))
        XCTAssertFalse(joins(piece(0, 600), piece(660, 720), apart: mark(660)), "本人が分けた所")
        XCTAssertFalse(joins(piece(0, 600, media: true), piece(660, 720)), "番組・動画")
        XCTAssertFalse(joins(piece(0, 600), piece(660, 720, other: true)), "ほかの端末の声の番号のある会話")
        XCTAssertFalse(joins(piece(0, 600, work: true), piece(660, 720)), "職場と職場以外")
        XCTAssertFalse(joins(piece(0, 300), piece(660, 720)), "間が会話の切れ目より長い")
        XCTAssertFalse(joins(piece(-3300, 600), piece(660, 720)), "つなぐと 60 分（仮）を超える")
        XCTAssertFalse(joins(piece(0, 600), piece(700, 720)), "印の無い会話")
    }

    func testStitchMarksArePruned() {
        var marks: [String: [Double]] = [:]
        for d in 1...9 { marks[String(format: "2026-12-%02d", d)] = [Double(d)] }
        let kept = S79Stitch.pruned(marks)
        XCTAssertEqual(kept.keys.sorted().first, "2026-12-03")
        XCTAssertEqual(kept.count, 7)
    }

    // MARK: - 自己点検に出す数

    func testReportRowsOnlyWhenThereAreNumbers() {
        XCTAssertTrue(S79Report.rows([:]).isEmpty)
        XCTAssertTrue(S79Report.rows(["notice.shown.tasks": 5]).isEmpty)
        let rows = S79Report.rows(["s79.ask.inApp.s23count": 3, "s79.ask.inApp.knowYesNo": 1, "s79.autoQuiet.held.night-mood": 2,
                                   "s79.wake.asked": 2, "s79.wake.ok": 2, "s79.wake.recovered": 1,
                                   "s79.riskStandby.min": 95, "s79.riskStandby.dropPct": 4])
        XCTAssertEqual(rows.map { $0.label }, ["出さなかった知らせ", "時計を iPhone から起こす（試し）", "電池優先のまま待機させた（危ない時間）"])
        XCTAssertEqual(rows[0].value, "問い 4 件・便りへ下げた 2 件・時計の電池 0 件")
        XCTAssertEqual(rows[1].value, "起こした 2 回・頼めた 2 回・頼めなかった 0 回・録音に戻った 1 回")
        XCTAssertEqual(rows[2].value, "95 分・そのあいだの iPhone の電池の減り 4%")
        // 効き目の一覧（Tally.report）にも出る
        XCTAssertTrue(Tally.report(["s79.long.split": 3, "s79.long.pieceFailed": 1]).contains { $0.label == "長い会話を分けて頼んだ" })
    }

    // MARK: - 33-42 長い会話は分けて頼む

    func testPieceLimitFitsTheHomePC() {
        XCTAssertEqual(S79LongTalk.pieceLimit(base: 4000, pcMax: nil, on: true), 4000, "まだ断られていなければ前のとおり")
        XCTAssertEqual(S79LongTalk.pieceLimit(base: 4000, pcMax: 3000, on: true), 2100)
        XCTAssertEqual(S79LongTalk.pieceLimit(base: 4000, pcMax: 8000, on: true), 4000)
        XCTAssertEqual(S79LongTalk.pieceLimit(base: 4000, pcMax: 1700, on: true), 800, "PC の上限から余白を引いた長さ")
        XCTAssertEqual(S79LongTalk.pieceLimit(base: 4000, pcMax: 1000, on: true), 100,
                       "PC の上限が下限より小さいときは、PC の上限に合わせる（下限に戻すと毎回断られる）")
        XCTAssertEqual(S79LongTalk.pieceLimit(base: 600, pcMax: 2000, on: true), 600, "もとの長さより長くはしない")
        XCTAssertEqual(S79LongTalk.pieceLimit(base: 4000, pcMax: 3000, on: false), 4000, "設定を切れば前のとおり")
    }

    func testLongTalkHelpers() {
        XCTAssertEqual(S79LongTalk.hardSplit(["abc", "abcdefgh"], limit: 3), ["abc", "abc", "def", "gh"])
        XCTAssertEqual(S79LongTalk.hardSplit(["abc"], limit: 0), ["abc"])
        XCTAssertTrue(S79LongTalk.enough(total: 4, failed: 2))
        XCTAssertFalse(S79LongTalk.enough(total: 4, failed: 3))
        XCTAssertTrue(S79LongTalk.enough(total: 3, failed: 0))
        XCTAssertFalse(S79LongTalk.enough(total: 1, failed: 1))
        XCTAssertFalse(S79LongTalk.enough(total: 0, failed: 0))
        let notes = (0..<10).map { "note-00\($0)" }
        XCTAssertEqual(S79LongTalk.thin(notes, limit: 1000), notes)
        let thinned = S79LongTalk.thin(notes, limit: 55)
        XCTAssertEqual(thinned, [notes[0], notes[2], notes[4], notes[6], notes[9]])
    }
}
