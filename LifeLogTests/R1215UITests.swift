import XCTest
@testable import LifeLog

/// 2026-12-14 外部レビュー 2 回目のその 3（R1215UIRules.swift）: 設定と点検の並び・「今日」の 3 つの枠・探す（画面とスイッチ）。
/// 項目を消していないか・同じものが 2 回出ていないか・前の名前で探せるかを見る。
@MainActor
final class R1215UITests: XCTestCase {
    private let parts: [DayPart] = [.morning, .day, .night]

    private func plans() -> [R1215TodayPlan] {
        var out: [R1215TodayPlan] = []
        for part in parts {
            let base = S24Today.layout(fold: true, part: part)
            out.append(R1215Today.plan(top: base.top, more: base.more))
            // 本人が上に出したカードと、よく使うカード（S33AOrder）が入ったとき
            let uses: [S24Today.Card: Int] = [.promises: 5, .replies: 2]
            let moved = S33AOrder.apply(top: base.top, more: base.more, uses: uses, pinned: [.s22, .prep],
                                        hidden: [], countedDays: 40)
            out.append(R1215Today.plan(top: moved.top, more: moved.more))
        }
        return out
    }

    // MARK: - 今日

    /// 「上の 3 枚だけ」のときは、枠はいつも 3 つ（録音の状態・次にやること・本人の対応が要ること の順）
    func testFoldGivesExactlyThreeFrames() {
        for plan in plans() {
            XCTAssertEqual(plan.frames.count, 3)
            XCTAssertEqual(plan.frames.map(\.frame), [.recording, .next, .action])
        }
        XCTAssertEqual(R1215TodayFrame.allCases.map(\.title), ["録音の状態", "次にやること", "本人の対応が要ること"])
    }

    /// 同じものが 2 回出ない（入りの並びに重なりがあっても）
    func testNoItemTwiceOnToday() {
        for plan in plans() {
            XCTAssertEqual(Set(plan.all).count, plan.all.count, "\(plan.all)")
        }
        let doubled = R1215Today.plan(top: [.hero, .answer, .prep, .alerts, .prep], more: [.prep, .promises, .promises, .pcFeature])
        XCTAssertEqual(Set(doubled.all).count, doubled.all.count, "\(doubled.all)")
        XCTAssertEqual(doubled.all.filter { $0 == .card(.prep) }.count, 1)
    }

    /// 前に「今日」にあったものは全部、枠か「ほかのカード」のどれかに残っている（消していない）
    func testEverythingStaysOnToday() {
        let extras: [R1215TodayItem] = [.work, .gap, .waiting, .stopped, .quickSettings, .lookBack, .ramen, .card(.record)]
        for part in parts {
            let base = S24Today.layout(fold: true, part: part)
            let plan = R1215Today.plan(top: base.top, more: base.more)
            let all = Set(plan.all)
            for card in base.top + base.more {
                XCTAssertTrue(all.contains(.card(card)), "\(card) が無い")
            }
            for item in extras {
                XCTAssertTrue(all.contains(item), "\(item) が無い")
            }
            // 畳んだものがあれば、次にやることの最後に「ほかのカード」の行
            XCTAssertFalse(plan.more.isEmpty)
            XCTAssertEqual(plan.items(.next).last, .more)
            XCTAssertFalse(plan.more.contains(.more))
        }
    }

    /// 録音の状態がいちばん上で、その頭は「録れているか」。今日の記録も録音の状態の中。下の録音の帯は変わらない
    func testRecordingStaysPutAndBarUnchanged() {
        for plan in plans() {
            let rec = plan.items(.recording)
            XCTAssertEqual(rec.first, .card(.hero))
            XCTAssertEqual(rec.last, .card(.record))
            XCTAssertEqual(plan.frames.first?.frame, .recording)
        }
        XCTAssertEqual(R1215Today.bar(fold: true), R1215Today.bar(fold: false))
        XCTAssertEqual(R1215Today.bar(fold: true), [.record, .mark, .meeting, .live])
        // 今日の三つ・今日の 1 問は次にやることの頭（録れているか → 今日の三つ → 今日の 1 問 の上下は前と同じ）
        let base = S24Today.layout(fold: true, part: .day)
        let plan = R1215Today.plan(top: base.top, more: base.more)
        XCTAssertEqual(Array(plan.items(.next).prefix(2)), [.card(.answer), .card(.ask)])
    }

    /// 本人が動くもの（気をつけること・家の PC を新しく・操作待ち・止まっているもの）は「本人の対応が要ること」に
    func testActionFrameHoldsWhatNeedsTheUser() {
        for plan in plans() {
            let act = plan.items(.action)
            XCTAssertEqual(act.first, .card(.alerts))
            for item in [R1215TodayItem.waiting, .stopped, .card(.pcFeature)] {
                XCTAssertTrue(act.contains(item), "\(item)")
            }
            XCTAssertFalse(plan.more.contains(.card(.pcFeature)), "畳まずに枠に出す")
        }
        // 本人が畳んだ（隠した）カードは、枠にも出さない
        let hidden = R1215Today.plan(top: [.hero, .answer, .ask, .alerts], more: [.prep])
        XCTAssertFalse(hidden.all.contains(.card(.pcFeature)))
        XCTAssertTrue(R1215Today.actionEmpty(alerts: false, pcOld: false, waiting: 0, stopped: false))
        XCTAssertFalse(R1215Today.actionEmpty(alerts: false, pcOld: false, waiting: 1, stopped: false))
        XCTAssertFalse(R1215Today.actionEmpty(alerts: true, pcOld: false, waiting: 0, stopped: false))
        XCTAssertFalse(R1215Today.actionEmpty(alerts: false, pcOld: true, waiting: 0, stopped: false))
        XCTAssertFalse(R1215Today.actionEmpty(alerts: false, pcOld: false, waiting: 0, stopped: true))
    }

    /// 本人が上に出したカードは、そのカードの枠に入る
    func testPinnedCardsGoToTheirFrame() {
        let base = S24Today.layout(fold: true, part: .day)
        let moved = S33AOrder.apply(top: base.top, more: base.more, uses: [:], pinned: [.s22, .promises],
                                    hidden: [], countedDays: nil)
        let plan = R1215Today.plan(top: moved.top, more: moved.more)
        XCTAssertTrue(plan.items(.recording).contains(.card(.s22)))
        XCTAssertTrue(plan.items(.next).contains(.card(.promises)))
        XCTAssertFalse(plan.more.contains(.card(.promises)))
        XCTAssertEqual(R1215Today.frame(of: .hero), .recording)
        XCTAssertEqual(R1215Today.frame(of: .alerts), .action)
        XCTAssertEqual(R1215Today.frame(of: .knowMe), .next)
    }

    func testMoreDetailNamesFolded() {
        let rest: [R1215TodayItem] = [.card(.holiday), .card(.prep), .quickSettings, .lookBack, .ramen, .card(.draft)]
        let line = R1215Today.moreDetail(rest)
        XCTAssertTrue(line.hasPrefix("休日の顔・次の予定の前に・よく変える設定"), line)
        XCTAssertTrue(line.hasSuffix(" など"), line)
        XCTAssertFalse(R1215Today.moreDetail(Array(rest.prefix(2))).contains("など"))
    }

    // MARK: - 設定と点検

    /// いちばん上は「点検／設定」の切り替え。点検に設定の段（探す・よく使う・電池優先）を出さない。同じ段は 1 回
    func testPickerFirstAndNoSettingsAboveChecks() {
        for simple in [true, false] {
            let check = R1215Settings.blocks(check: true, simple: simple)
            XCTAssertEqual(check.first, .picker)
            XCTAssertEqual(check.dropFirst().first, .actNow, "点検は本人がすることが先")
            for b in [R1215Settings.Block.search, .frequent, .batteryFirst, .more] {
                XCTAssertFalse(check.contains(b), "\(b)")
            }
            let setup = R1215Settings.blocks(check: false, simple: simple)
            XCTAssertEqual(setup.first, .picker)
            XCTAssertEqual(Array(setup.prefix(3)), [.picker, .search, .frequent], "探す 1 つと、よく使う")
            XCTAssertFalse(setup.contains(.actNow))
            for blocks in [check, setup] {
                XCTAssertEqual(Set(blocks).count, blocks.count, "\(blocks)")
            }
            XCTAssertEqual(setup.filter { $0 == .search }.count, 1)
            XCTAssertEqual(setup.filter { $0 == .more }.count, 1, "くわしい設定の入口は 1 つ")
        }
    }

    /// 点検の「いま本人がすること」は、本人が動かないと進まないものだけ・この順
    func testNeedsActionComeFirstInChecks() {
        XCTAssertEqual(R1215Check.rows(signNear: true, waiting: 2, watchLag: true, pcOld: true),
                       [.signExpiry, .waiting, .watchLag, .pcOld])
        XCTAssertEqual(R1215Check.rows(signNear: false, waiting: 0, watchLag: false, pcOld: false), [])
        XCTAssertEqual(R1215Check.rows(signNear: false, waiting: 3, watchLag: false, pcOld: true), [.waiting, .pcOld])
    }

    /// 「よく使う」に、同じページに固定で出しているスイッチ・画面を出さない
    func testFrequentSkipsWhatIsAlreadyOnThePage() {
        let simple = R1215Settings.quickExcluding(simple: true)
        XCTAssertTrue(simple.isSuperset(of: [S40BatteryFirst.key, S25USimple.key, S26UQuick.scene]))
        XCTAssertFalse(simple.contains(S26UQuick.preset), "引き算の版では録り方の組はページに無い")
        XCTAssertTrue(R1215Settings.quickExcluding(simple: false).contains(S26UQuick.preset))
        let ids: [String] = S22SettingEntry.all.map(\.id)
        let sums: [String: Int] = [S24Settings.tallyName(S40BatteryFirst.key): 9, "s20.scene.work": 4,
                                   S24Settings.tallyName(S25USimple.key): 3, S24Settings.tallyName("standbyOn"): 2]
        let pick = S26UQuick.top(switches: ids, sums: sums, count: 5, excluding: simple)
        XCTAssertTrue(pick.ids.allSatisfy { !simple.contains($0) }, "\(pick.ids)")
        XCTAssertEqual(Set(pick.ids).count, pick.ids.count)
        XCTAssertTrue(pick.ids.contains("standbyOn"))
        // 家の PC が数えた画面: くわしい設定は下の入口と重なるので外す・同じ画面は 1 回
        let top = S36ARules.settingsTop(S36ANav(settingsTop: ["detailedSettings", "diagnostics", "くわしい設定", "diagnostics"]),
                                        in: S33AWhere.entries)
        XCTAssertEqual(R1215Settings.frequentScreens(top).map(\.id), ["diagnostics"])
    }

    // MARK: - 探す

    /// 前の名前で探しても、まとめた先が出る（見つからなくなるものが無い）
    func testOldNamesStillFound() {
        let old: [(String, String)] = [
            ("どこ？", "r1215.toc"), ("どこ", "r1215.toc"),
            ("設定を探す", "r1215.switches"), ("変えた所だけ", "r1215.switches"), ("初めに戻す", "r1215.switches"),
            ("よく変える設定", "r1215.frequent"), ("よく使う設定", "r1215.frequent"),
            ("ほかの設定", "detailedSettings"), ("くわしい設定", "detailedSettings"),
            ("ほかの点検", "r1215.moreCheck"),
        ]
        for (name, id) in old {
            let hits = R1215Search.screens(name).map(\.id)
            XCTAssertTrue(hits.contains(id), name + " → \(hits)")
        }
        // まとめた入口は、前からある画面を開く
        let keys: [String] = R1215Search.extraEntries.compactMap { e in
            if case .view(let key) = e.target { return key }
            return nil
        }
        XCTAssertEqual(keys, ["s22SettingsSearch", "r1215Frequent", "s25uMoreCheck", "r1215Toc"])
    }

    /// どこ？の目次にあった画面は、全部その名前で探せる（まとめた行も、同じ行き先で出る）
    func testEveryOldScreenEntryStillReachable() {
        let ids = Set(R1215Search.entries.map(\.id))
        for e in S33AWhere.shown {
            XCTAssertTrue(ids.contains(e.id), e.id)
        }
        for e in S33AWhere.entries {
            let hits = R1215Search.screens(e.name)
            XCTAssertTrue(hits.contains { $0.target == e.target }, e.name)
        }
    }

    /// 探す画面の行・目次・結果に、同じ行が 2 回出ない
    func testSearchListsHaveNoDuplicates() {
        let ids: [String] = R1215Search.entries.map(\.id)
        XCTAssertEqual(Set(ids).count, ids.count)
        var tocIDs: [String] = []
        for group in R1215Search.toc() { tocIDs += group.entries.map(\.id) }
        XCTAssertEqual(Set(tocIDs).count, tocIDs.count)
        XCTAssertFalse(tocIDs.contains("r1215.toc"), "目次の中に目次そのものの行は出さない")
        XCTAssertTrue(tocIDs.contains("r1215.switches"))
        let infos = R1215SwitchList.infos()
        for q in ["設定", "電池", "時計", "知らせ", "くわしい", "仕事"] {
            let screens = R1215Search.screens(q).map(\.id)
            XCTAssertEqual(Set(screens).count, screens.count, q)
            let switches = R1215Search.switches(q, in: infos)
            XCTAssertEqual(Set(switches).count, switches.count, q)
        }
        let doubled = infos + infos
        XCTAssertEqual(R1215Search.switches("時計", in: doubled), R1215Search.switches("時計", in: infos))
    }

    /// スイッチは名前・組・言い換えで探せる。どのスイッチも自分の名前で出る
    func testSwitchesFoundByName() {
        let infos = R1215SwitchList.infos()
        XCTAssertTrue(R1215Search.switches("電池優先", in: infos).contains(S40BatteryFirst.key))
        XCTAssertTrue(R1215Search.switches("待機", in: infos).contains("standbyOn"))
        XCTAssertTrue(R1215Search.switches("上の 3 枚", in: infos).contains(S24Today.foldKey))
        XCTAssertEqual(R1215Search.switches("", in: infos), [])
        XCTAssertEqual(R1215Search.switches("   ", in: infos), [])
        for info in infos {
            XCTAssertTrue(R1215Search.switches(info.label, in: infos).contains(info.id), info.label)
        }
    }

    /// 保存のキーと値は前のまま
    func testSavedKeysUnchanged() {
        XCTAssertEqual(S24Today.foldKey, "s24.todayFold")
        XCTAssertEqual(S25USimple.key, "s25u.simple")
        XCTAssertEqual(S26UQuick.key, "s26u.quick")
        XCTAssertEqual(S40BatteryFirst.key, "s40.batteryFirst")
        XCTAssertEqual(S33AOrder.tallyPrefix, "s33a.card.")
        XCTAssertEqual(S24Today.Card.allCases.map(\.rawValue),
                       ["hero", "holiday", "answer", "ask", "alerts", "pcFeature", "s22", "s23", "prep", "morningBrief",
                        "oneYearAgo", "nightMood", "knowMe", "promises", "checkups", "replies", "draft", "record"])
    }
}
