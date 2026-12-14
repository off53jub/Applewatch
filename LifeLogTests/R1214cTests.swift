import XCTest
@testable import LifeLog

/// 2026-12-14 外部レビュー 2 回目のうち、iPhone アプリだけで直せる分（R1214cRules.swift・Merger.swift・S22Views.swift・S33ARules.swift・
/// S64Rules.swift・S26URules.swift）。文・時刻・数はどれも作りもの。
@MainActor
final class R1214cTests: XCTestCase {
    private func suite(_ name: String) -> UserDefaults {
        let d = UserDefaults(suiteName: name)!
        d.removePersistentDomain(forName: name)
        return d
    }

    // MARK: - 1. 設定の初めの値（画面と処理）

    private let s79Keys: [String] = [
        S79Settings.autoQuietKey, S79Settings.morningOneKey, S79Settings.askInAppKey, S79Settings.watchBatteryNoticeKey,
        S79Settings.gapKindsKey, S79Settings.wakeWatchKey, S79Settings.riskStandbyKey, S79Settings.lateSummaryKey,
        S79Settings.openProbeKey, S79Settings.peerMergePhoneKey, S79Settings.stitchLateKey, S79Settings.longSplitKey,
    ]

    /// 「危ない時間だけ待機」: 未設定・オン・オフ・初めに戻す の 4 つで、画面の表示と処理の判定が同じ
    func testRiskStandbySameOnScreenAndInWork() throws {
        let key = S79Settings.riskStandbyKey
        let entry = try XCTUnwrap(S22SettingEntry.all.first { $0.id == key })
        let d = suite("r1214c.riskStandby")
        defer { d.removePersistentDomain(forName: "r1214c.riskStandby") }
        func check(_ label: String) -> Bool {
            let shown = S22SettingEntry.shown(stored: d.object(forKey: key), defaultOn: entry.defaultOn)
            let work = S79Settings.isOn(key, defaults: d)
            XCTAssertEqual(shown, work, label)
            return work
        }
        // 未設定: どちらもオフ（処理の側の初めの値）
        XCTAssertFalse(entry.defaultOn, "画面の初めの値も処理と同じオフ")
        XCTAssertFalse(check("未設定"))
        d.set(true, forKey: key)
        XCTAssertTrue(check("オン"))
        d.set(false, forKey: key)
        XCTAssertFalse(check("オフ"))
        // 初めに戻す（画面の一括リセットと同じく entry.defaultOn を書く）: オンにしてあっても、戻すとオフ
        d.set(true, forKey: key)
        d.set(entry.defaultOn, forKey: key)
        XCTAssertFalse(check("初めに戻す"))
        XCTAssertEqual(S22SettingEntry.shown(stored: d.object(forKey: key), defaultOn: entry.defaultOn), entry.defaultOn,
                       "戻したあとは「変えた所」に数えない")
    }

    /// 画面の一覧の初めの値と、処理の側の初めの値を機械的に突き合わせる（初めの値を 1 か所に持つ設定の全部）
    func testSettingDefaultsMatchProcessing() {
        var readers: [String: (UserDefaults) -> Bool] = [:]
        for key in s79Keys { readers[key] = { S79Settings.isOn(key, defaults: $0) } }
        for key in [S58PeerVoices.onKey, S58PeerVoices.mergeKey] { readers[key] = { S58PeerVoices.isOn(key, defaults: $0) } }
        for key in [S39WatchPower.onKey, S39WatchPower.quietKey] { readers[key] = { S39WatchPower.isOn(key, defaults: $0) } }
        readers[S40BatteryFirst.key] = { S40BatteryFirst.isOn(defaults: $0) }
        let empty = suite("r1214c.defaults")
        defer { empty.removePersistentDomain(forName: "r1214c.defaults") }
        var checked: Set<String> = []
        for entry in S22SettingEntry.all {
            guard let read = readers[entry.id] else { continue }
            XCTAssertEqual(entry.defaultOn, read(empty), "画面と処理で初めの値が違う: " + entry.id)
            checked.insert(entry.id)
        }
        // s79 の 12 個は全部、設定の一覧に載っていて照合された
        XCTAssertEqual(checked.intersection(s79Keys), Set(s79Keys))
        XCTAssertEqual(checked.count, readers.count, "照合できなかった設定: \(Set(readers.keys).subtracting(checked).sorted())")
        // 同じ id の行が 2 つあると、片方だけ直して食い違う
        let ids = S22SettingEntry.all.map(\.id)
        XCTAssertEqual(Set(ids).count, ids.count)
    }

    /// iPad の人物を寄せる 2 つの設定は、どの端末で動くかが文で分かる
    func testPeerMergeLabelsNameTheDevice() throws {
        let pad = try XCTUnwrap(S22SettingEntry.all.first { $0.id == S58PeerVoices.mergeKey })
        let phone = try XCTUnwrap(S22SettingEntry.all.first { $0.id == S79Settings.peerMergePhoneKey })
        XCTAssertNotEqual(pad.label, phone.label)
        XCTAssertTrue(pad.label.contains("iPad で"), pad.label)
        XCTAssertTrue(phone.label.contains("iPhone で"), phone.label)
    }

    // MARK: - 2. 書き出し済みの枠に遅れて届いた行

    private let t0 = Date(timeIntervalSince1970: 1_800_000_000)  // 30 秒枠のちょうど頭

    private func heard(_ text: String, at offset: TimeInterval, watch: Bool, audio: String, weight: Double = 5) -> Merger.Heard {
        let line = ConversationLog.Line(time: t0.addingTimeInterval(offset), speaker: "自分", text: text,
                                        audio: audio, offset: offset, speakerID: SpeakerLabeler.selfID, confidence: 0.9)
        return Merger.Heard(line: line, end: t0.addingTimeInterval(offset + 4), fromWatch: watch, weight: weight)
    }

    func testLateLineKeepsDifferentUtteranceOnly() {
        let written = [MergerLate.Span(start: t0.addingTimeInterval(1), end: t0.addingTimeInterval(3), text: "今日は会議があります")]
        let items = [
            heard("きょうは会議があります。", at: 1.5, watch: true, audio: "w"),  // 同じ発言の聞き取り違い
            heard("資料は明日までに送ります", at: 25, watch: true, audio: "w"),  // 同じ枠の別の発言
            heard("今日は会議があります", at: 20, watch: true, audio: "w"),  // 同じ文でも時刻が離れていれば別の発言
            heard("駅の前で待っています", at: 2, watch: true, audio: "w"),  // 時刻が重なっても中身が違えば別の発言
        ]
        let kept = MergerLate.keep(items, written: written, spokenEnd: Merger.spokenEnd).map(\.line.text)
        XCTAssertEqual(kept, ["資料は明日までに送ります", "今日は会議があります", "駅の前で待っています"])
        XCTAssertTrue(MergerLate.same("今日は会議があります", "きょうは会議があります"))
        XCTAssertFalse(MergerLate.same("今日は会議があります", "資料は明日までに送ります"))
        XCTAssertTrue(MergerLate.keep(items, written: [], spokenEnd: Merger.spokenEnd).count == items.count, "書いた行が無ければ全部足す")
    }

    func testMergerAddsLateLineInWrittenWindow() throws {
        let mergeFile = URL.applicationSupportDirectory.appendingPathComponent("merge.json")
        let saved = try? Data(contentsOf: mergeFile)
        try? FileManager.default.removeItem(at: mergeFile)
        defer {
            try? FileManager.default.removeItem(at: mergeFile)
            if let saved { try? saved.write(to: mergeFile) }
        }
        let merger = Merger()
        // iPhone が先に冒頭 2 秒だけ書いた
        merger.add([heard("今日は会議があります", at: 1, watch: false, audio: "20270115-080000.m4a")])
        merger.release(before: t0.addingTimeInterval(600))
        XCTAssertEqual(merger.outbox.map(\.text), ["今日は会議があります"])
        merger.sent(merger.outbox.count)
        // 同じ 30 秒枠の時計の分が遅れて届いた: 同じ発言は足さず、25 秒の別の発言は足す
        merger.add([heard("今日は会議があります。", at: 1.5, watch: true, audio: "20270115-080000-w.m4a"),
                    heard("資料は明日までに送ります", at: 25, watch: true, audio: "20270115-080000-w.m4a")])
        let late = merger.release(before: t0.addingTimeInterval(600))
        XCTAssertEqual(merger.outbox.map(\.text), ["資料は明日までに送ります"])
        XCTAssertTrue(late.isEmpty, "使った時計の区切りは「使わなかった」に数えない: \(late)")
        merger.sent(merger.outbox.count)
        // 同じ発言だけの区切りは、前のとおり使わない
        merger.add([heard("今日は会議があります", at: 2, watch: true, audio: "20270115-080000-w2.m4a")])
        XCTAssertEqual(merger.release(before: t0.addingTimeInterval(600)), ["20270115-080000-w2.m4a"])
        XCTAssertTrue(merger.outbox.isEmpty)
    }

    // MARK: - 3. 奥の目次・よく開くもの

    func testWhereCollapsesRowsThatOpenTheWorkTab() throws {
        let workRows = S33AWhere.shown.filter { $0.target == .tab(.work) }
        XCTAssertEqual(workRows.map(\.id), ["work"], "仕事タブへ飛ぶだけの行は 1 行")
        let head = try XCTUnwrap(workRows.first)
        // まとめた行の名前は探す語に残る
        for e in S33AWhere.entries where e.target == .tab(.work) && e.id != "work" {
            XCTAssertTrue(head.aliases.contains(e.name), "探す語に残す: " + e.name)
            XCTAssertEqual(S33AWhere.search(e.name).first?.id, "work", e.name)
        }
        // 件数は仕事タブへ直接、頼み方は画面のまま（設定の頼み方の画面を開く）
        XCTAssertEqual(S33AWhere.entries.first { $0.id == "s36Numbers" }?.target, .tab(.work))
        XCTAssertEqual(S33AWhere.entries.first { $0.id == "s36Prompt" }?.target, .view("s36Prompt"))
        // 仕事タブ以外は前のまま（今日とラーメンの印は別の行）
        XCTAssertNotNil(S33AWhere.shown.first { $0.id == "ramen" })
        // 目次に出る行の id は 1 つずつ・どれも entries にある
        let ids = S33AWhere.shown.map(\.id)
        XCTAssertEqual(Set(ids).count, ids.count)
        XCTAssertTrue(Set(ids).isSubset(of: Set(S33AWhere.entries.map(\.id))))
    }

    private let today = Date(timeIntervalSince1970: 1_796_600_000)

    private func tally(days: Int, screens: [String: Int]) -> [String: [String: Int]] {
        var out: [String: [String: Int]] = [:]
        for back in 0..<days { out[S64Layout.dayKey(S64Layout.daysBefore(back, from: today))] = ["s20.review.answered": 1] }
        for (name, n) in screens { out[S64Layout.dayKey(today), default: [:]]["screen." + name] = n }
        return out
    }

    func testDeepPlanShowsEachRowOnce() {
        let seen = Dictionary(uniqueKeysWithValues: S33AWhere.entries.map { ($0.id, S64Layout.dayKey(S64Layout.daysBefore(20, from: today))) })
        for screens in [["lookBack": 9, "workDigest": 8, "vocabulary": 7, "accuracy": 6, "money": 5], [:]] {
            let plan = S64Layout.plan(days: tally(days: 10, screens: screens), toc: S33AWhere.toc(), firstSeen: seen, today: today)
            let above = Set(plan.top.map(\.id)).union(plan.fronts.map(\.tocId))
            for g in plan.groups {
                XCTAssertFalse(g.entries.isEmpty, "空の組は出さない")
                for e in g.entries { XCTAssertFalse(above.contains(e.id), "目次に 2 回: " + e.id) }
            }
            for e in plan.rest { XCTAssertFalse(above.contains(e.id), "「ほか」に 2 回: " + e.id) }
            // 消してはいない: 上・前の入口・目次・ほか を合わせると目次の全部
            let all = above.union(plan.groups.flatMap(\.entries).map(\.id)).union(plan.rest.map(\.id))
            XCTAssertTrue(Set(S33AWhere.shown.map(\.id)).isSubset(of: all))
        }
    }

    // MARK: - 3. 仕事タブのテストの数

    func testWorkCountsNotShownTwice() {
        let tests = S34ATestProgress(total: 120, done: 80, ng: 2, waiting: 3, today: 6)
        let same = S36ACases(total: 120, done: 80, ng: 2, waiting: 3)
        let other = S36ACases(asOf: "2026-12-13", total: 118, done: 75)
        XCTAssertEqual(R1214cWorkCounts.overlap(tests, same), .same)
        XCTAssertEqual(R1214cWorkCounts.testsLine(tests, cases: same), "今日 +6（件数は下の「テストと不具合の数」）")
        XCTAssertNil(R1214cWorkCounts.left(tests, cases: same), "残りも下の見出しだけ")
        XCTAssertNil(R1214cWorkCounts.note(tests, cases: same))
        XCTAssertNil(R1214cWorkCounts.testsLine(S34ATestProgress(total: 120, done: 80), cases: same), "今日の分が無ければ件数の行は出さない")
        XCTAssertEqual(R1214cWorkCounts.overlap(tests, other), .differ)
        XCTAssertEqual(R1214cWorkCounts.testsLine(tests, cases: other), S34ARules.testsLine(tests))
        XCTAssertNotNil(R1214cWorkCounts.note(tests, cases: other), "違うときは並べる理由を出す")
        XCTAssertEqual(R1214cWorkCounts.overlap(tests, nil), .none)
        XCTAssertEqual(R1214cWorkCounts.testsLine(tests, cases: nil), S34ARules.testsLine(tests), "片方だけなら前のまま")
        XCTAssertEqual(R1214cWorkCounts.left(tests, cases: nil), S34ARules.left(tests))
    }

    // MARK: - 3. 使い方・省電力の名前・よく変える設定

    func testHelpFollowsCurrentTabs() {
        let now = R1214cHelp.tabLines(fourPlusDeep: true)
        for head in ["今日:", "仕事:", "タスク:", "人:", "奥:"] {
            XCTAssertTrue(now.contains { $0.hasPrefix(head) }, head)
        }
        XCTAssertFalse(now.contains { $0.hasPrefix("直す:") || $0.hasPrefix("記録:") }, "いまのタブに無い「直す」「記録」をタブとして案内しない")
        XCTAssertTrue(now.contains { $0.hasPrefix("奥 → 直す") })
        XCTAssertTrue(now.contains { $0.hasPrefix("奥 → 記録") })
        XCTAssertEqual(R1214cHelp.fixTitle(fourPlusDeep: true), "直す（奥 → 直す）")
        let old = R1214cHelp.tabLines(fourPlusDeep: false)
        XCTAssertTrue(old.contains { $0.hasPrefix("直す:") })
        XCTAssertFalse(old.contains { $0.hasPrefix("奥") })
    }

    func testPowerNamesAreDistinct() {
        XCTAssertEqual(S21Preset.battery.title, "録音設定を省電力に変更")
        XCTAssertTrue(S40BatteryFirst.label.hasPrefix("転送を一時的に遅らせる"))
        XCTAssertFalse(S40BatteryFirst.label.contains(S21Preset.battery.label), "組のボタンとスイッチが同じ名前に見えない")
        XCTAssertFalse(S21Preset.battery.label.contains("電池優先"))
    }

    func testQuickSettingsSkipPinnedSwitch() {
        let sums = [S24Settings.tallyName(S40BatteryFirst.key): 9, S24Settings.tallyName("standbyOn"): 3]
        let ids = [S40BatteryFirst.key, "standbyOn", "skipSilence"]
        XCTAssertTrue(S26UQuick.top(switches: ids, sums: sums, count: 5).ids.contains(S40BatteryFirst.key), "固定していなければ前のまま")
        let pick = S26UQuick.top(switches: ids, sums: sums, count: 5, excluding: [S40BatteryFirst.key])
        XCTAssertFalse(pick.ids.contains(S40BatteryFirst.key), "上に固定で出しているスイッチは候補から外す")
        XCTAssertTrue(pick.ids.contains("standbyOn"))
    }
}
