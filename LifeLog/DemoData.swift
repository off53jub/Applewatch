#if DEBUG && targetEnvironment(simulator)
import Foundation

/// 画面の自動確認（CI の UI テスト）用の見本の記録（2026-11-06）。
/// シミュレーターで、起動の引数に -screenshotDemo があるときだけ、アプリの中に作り物の記録を書く。
/// 配る IPA（Release・実機）にはこのファイルごと入らない。人の名前・会話・頼まれごとは、すべて作り物。
enum DemoData {
    static var isOn: Bool { ProcessInfo.processInfo.arguments.contains("-screenshotDemo") }

    private struct People: Encodable {
        let people: [SpeakerLabeler.Person]
        let nextID: Int
    }

    /// 長い名前・長い文の見本（2026-11-23。s23 の 試3。全部作り物）。文字最大ではみ出す・つぶれるかを、画面の自動撮影で確かめる
    static let longPersonName = "見本 とても長い名前の人物 見本 見本 見本 見本 見本 見本 見本 見本"
    static let longPlaceName = "見本の とても長い名前の場所 見本の駅前の見本の商業ビルの見本の階の見本の店"
    static let longTaskText = "見本の長い文: 来月の見本の打ち合わせの前に、見本の資料の三つの章を見直して、見本の担当の人に確かめてから、見本の宛先へ送る"

    static func install() {
        let base = URL.applicationSupportDirectory
        let days = base.appendingPathComponent("days", isDirectory: true)
        try? FileManager.default.createDirectory(at: days, withIntermediateDirectories: true)
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        let now = Date()
        let midnight = Calendar.current.startOfDay(for: now)
        let first = max(midnight.addingTimeInterval(120), now.addingTimeInterval(-3 * 3600))
        let encoder = JSONEncoder()

        typealias Line = ConversationLog.Line
        func line(_ t: Date, _ who: String, _ id: String, _ text: String, confidence: Double? = 0.9) -> Line {
            var l = Line(time: t, speaker: who, text: text)
            l.speakerID = id
            l.confidence = confidence
            return l
        }
        let a = first, b = first.addingTimeInterval(3600), c = now.addingTimeInterval(-120)
        var talk1 = ConversationLog.Conversation(start: a, end: a.addingTimeInterval(240), docIndex: 1)
        talk1.lines = [
            line(a, "自分", "me", "おはようございます。今日の見本の資料はできていますか。"),
            line(a.addingTimeInterval(8), "見本 花子", "3", "はい、お昼までに送ります。"),
            line(a.addingTimeInterval(20), "自分", "me", "ありがとうございます。会議は3時からです。"),
            line(a.addingTimeInterval(31), "見本 花子", "3", "会議室も取っておきますね。", confidence: 0.3),
        ]
        talk1.title = "朝の打ち合わせ（見本）"
        talk1.points = ["資料はお昼までに送る", "会議は15時から"]
        talk1.place = "見本の職場"
        talk1.closed = true
        talk1.rev = 1
        talk1.scene = "職場"
        var talk2 = ConversationLog.Conversation(start: b, end: b.addingTimeInterval(180), docIndex: 2)
        var noisy = line(b.addingTimeInterval(5), "人物12", "12", "次の駅で降ります。", confidence: 0.4)
        noisy.noisy = true
        noisy.votes = ["haas": "次の駅で降ります。", "reazon": "次の駅で振ります。"]
        talk2.lines = [line(b, "自分", "me", "今どこですか。"), noisy]
        talk2.title = "電車で（見本）"
        talk2.closed = true
        talk2.rev = 1
        talk2.scene = "電車"
        var talk3 = ConversationLog.Conversation(start: c, end: c.addingTimeInterval(60), docIndex: 3)
        talk3.lines = [line(c, "自分", "me", "これは今続いている会話の見本です。")]
        let day = ConversationLog.Day(conversations: [talk1, talk2, talk3])
        if let data = try? encoder.encode(day) {
            try? data.write(to: days.appendingPathComponent(f.string(from: now) + ".json"), options: .atomic)
        }

        let people = People(people: [
            SpeakerLabeler.Person(id: SpeakerLabeler.selfID, name: nil, context: nil, voices: [], seconds: 600, lastHeard: now,
                                  samples: [], updated: nil, hidden: nil),
            SpeakerLabeler.Person(id: "3", name: "見本 花子", context: .work, voices: [], seconds: 300, lastHeard: a,
                                  samples: [], updated: now, hidden: nil),
            SpeakerLabeler.Person(id: "12", name: nil, context: nil, voices: [], seconds: 40, lastHeard: b,
                                  samples: [], updated: nil, hidden: nil),
            SpeakerLabeler.Person(id: "15", name: nil, context: nil, voices: [], seconds: 20, lastHeard: b,
                                  samples: [], updated: nil, hidden: nil),
            // 長い名前の見本（2026-11-23。s23 の 試3。はみ出し・「…」の確かめ。名前は作り物）
            SpeakerLabeler.Person(id: "21", name: DemoData.longPersonName, context: .work, voices: [], seconds: 90, lastHeard: b,
                                  samples: [], updated: now, hidden: nil),
        ], nextID: 22)
        if let data = try? encoder.encode(people) {
            try? data.write(to: base.appendingPathComponent("people.json"), options: .atomic)
        }

        var t1 = TaskBook.Item(what: "見本の資料を送る", said: a, source: .conversation, state: .candidate, work: true)
        t1.agreed = true
        t1.quote = "お昼までに送ります"
        var t2 = TaskBook.Item(what: "会議室を取る", said: a, source: .conversation, state: .candidate, work: true)
        t2.agreed = false
        var t3 = TaskBook.Item(what: "見積もりを確かめる（見本）", said: a, source: .manual, state: .open, work: true)
        t3.due = midnight.addingTimeInterval(86400 + 17 * 3600)
        // 長い文の見本（s23 の 試3）
        var t4 = TaskBook.Item(what: DemoData.longTaskText, said: a, source: .manual, state: .open, work: true)
        t4.due = midnight.addingTimeInterval(86400 + 9 * 3600)
        // 仕事以外の見本（2026-11-27。s30 からタスクタブは仕事以外だけ。仕事の 4 つは仕事タブに出る）
        var t5 = TaskBook.Item(what: "見本の本を返す", said: a, source: .manual, state: .open, work: false)
        t5.due = midnight.addingTimeInterval(86400 + 19 * 3600)
        let t6 = TaskBook.Item(what: "見本の写真を整理する", said: a, source: .manual, state: .open, work: false)
        if let data = try? encoder.encode([t1, t2, t3, t4, t5, t6]) {
            try? data.write(to: base.appendingPathComponent("tasks.json"), options: .atomic)
        }
        installHomeFeeds(base: base, now: now, day: f.string(from: now),
                         yesterday: f.string(from: now.addingTimeInterval(-86400)), talk: talk1, talkEnd: b)
        installPromises(base: base, now: now, day: f.string(from: now), talkStart: a)  // 会話のあとの約束（Promises.swift）
        installAccuracy(base: base, now: now, day: f.string(from: now), talk: talk1, noisyLine: noisy)
        installMothershipFeeds(base: base, now: now, day: f.string(from: now),
                               yesterday: f.string(from: now.addingTimeInterval(-86400)))
        installOneTimeline(base: base, now: now, day: f.string(from: now),
                           yesterday: f.string(from: now.addingTimeInterval(-86400)), first: a)
        installSettle(base: base, now: now, day: f.string(from: now), yesterday: f.string(from: now.addingTimeInterval(-86400)))
        installActions(base: base, now: now, day: f.string(from: now))  // 返事の下書き・時間の家計簿（DraftActions.swift）
        installPages(base: base, now: now, day: f.string(from: now), yesterday: f.string(from: now.addingTimeInterval(-86400)),
                     tomorrow: f.string(from: now.addingTimeInterval(86400)))
        installS20(base: base, now: now)  // s20 の確かめ待ち・検品表・知らせの履歴など（DemoDataS20.swift）
        installS30W(base: base, now: now)  // s30 の仕事タブの写し（DemoDataS30W.swift）
        installS31A(base: base, now: now, talkStart: a)  // s31 の文字と声の結び（DemoDataS31A.swift。S30W の写しのあと）
        installS32A(base: base, now: now)  // s32 の AI の理解（DemoDataS32A.swift。S30W の写しのあと）
        installS48(base: base, now: now)  // s48 案件の地図（DemoDataS48.swift。S32A のあと）
        installS33A(base: base, now: now)  // s33 の K33-1 の見本（DemoDataS33A.swift）
        installS34A(base: base, now: now)  // s34 の K34-1 の見本（DemoDataS34A.swift）
        installS36A(base: base, now: now)  // s36 の K36-1 の見本（DemoDataS36A.swift）
        S87Demo.install(today: f.string(from: now), yesterday: f.string(from: now.addingTimeInterval(-86400)))  // 1 日のページ（S87Book.swift）
        // 効き目の数の見本
        Tally.add("fix.proposed", 6)
        Tally.add("fix.kept", 4)
        Tally.add("fix.dropped", 2)
        Tally.add("second.ran", 3)
        Tally.add("task.agreed", 1)
        Tally.add("task.alone", 1)
    }

    /// 家の PC から読んだことにする写し（提案・PLAUD で埋めた所・話し手の疑い・職場の自分の声の候補。2026-11-13）。
    /// 名前・お店・言葉はすべて作り物。ファイルの名前は HomeFeedsBook・AppFeedsBook と同じ
    private static func installHomeFeeds(base: URL, now: Date, day: String, yesterday: String,
                                         talk: ConversationLog.Conversation, talkEnd: Date) {
        let iso = ISO8601DateFormatter()
        let encoder = JSONEncoder()
        func write<T: Encodable>(_ value: T, _ name: String) {
            if let data = try? encoder.encode(value) { try? data.write(to: base.appendingPathComponent(name), options: .atomic) }
        }
        let a = talk.start
        let proposals = ProposalFeed(generated_at: iso.string(from: now), items: [
            Proposal(id: "demo-p1", kind: "followup", title: "見本の資料の返事を確かめる",
                     body: "朝の打ち合わせで「お昼までに送ります」と言われた資料が、まだ届いていないかもしれません。",
                     evidence: [Proposal.Evidence(text: "はい、お昼までに送ります。", when: iso.string(from: a.addingTimeInterval(8)), source: "conversation")],
                     action: Proposal.Action(type: "task", text: "見本の資料が届いたか確かめる"),
                     created: iso.string(from: now.addingTimeInterval(-600))),
            Proposal(id: "demo-p2", kind: "place", title: "この時間のお店は「見本の餃子屋」かも",
                     body: "LINE で決めていたお店と、会話の中身から、行ったお店はこちらかもしれません。",
                     evidence: [Proposal.Evidence(text: "見本の餃子屋に7時で", when: iso.string(from: a.addingTimeInterval(-86400)), source: "line")],
                     action: Proposal.Action(type: "place", text: "見本の餃子屋", day: day, conversation_start: iso.string(from: a)),
                     created: iso.string(from: now.addingTimeInterval(-1200))),
            Proposal(id: "demo-p3", kind: "vocab", title: "「見本商事」を言葉の登録に",
                     body: "この1週間に何度も出てきましたが、まだ登録していない言葉です。",
                     evidence: [Proposal.Evidence(text: "7日で5回", source: "stats")],
                     action: Proposal.Action(type: "vocab", text: "見本商事", reading: "みほんしょうじ"),
                     created: iso.string(from: now.addingTimeInterval(-1800))),
        ])
        write(proposals, "app-feed-proposals.json")
        let gapStart = talk.end.addingTimeInterval(300)
        func span(_ start: Date, _ texts: [String]) -> PlaudFillDay.Span {
            let lines = texts.enumerated().map { i, t in
                PlaudFillDay.Line(time: iso.string(from: start.addingTimeInterval(Double(i) * 12)), speaker: i % 2 == 0 ? "話者1" : "話者2", text: t)
            }
            return PlaudFillDay.Span(start: iso.string(from: start), end: iso.string(from: start.addingTimeInterval(600)), lines: lines)
        }
        let fill = PlaudFillFeed(generated_at: iso.string(from: now), days: [
            PlaudFillDay(day: day, ranges: [span(gapStart, ["これは PLAUD の文字の見本です。", "アプリの記録が無い時間の分です。",
                                                             "読むだけで、記録には入りません。", "四つ目の行の見本です。"])]),
            PlaudFillDay(day: yesterday, ranges: [span(now.addingTimeInterval(-86400 - 3600), ["きのうの PLAUD だけの見本です。"])]),
        ])
        write(fill, "app-feed-plaudfill.json")
        var doubts = SpeakerDoubtFeed(generated_at: iso.string(from: now), items: [
            SpeakerDoubt(day: day, conversation_start: iso.string(from: a), line_time: iso.string(from: a.addingTimeInterval(8)),
                         text_head: "はい、お昼までに送ります。", current: "見本 花子", suggest: "self", why: "plaud-turn", score: 0.8),
            SpeakerDoubt(day: day, conversation_start: iso.string(from: talkEnd), line_time: iso.string(from: talkEnd),
                         text_head: "今どこですか。", current: "自分", suggest: "other", why: "text", score: 0.5),
            SpeakerDoubt(day: day, conversation_start: iso.string(from: a), line_time: iso.string(from: a.addingTimeInterval(31)),
                         text_head: "会議室も取っておきますね。", current: "見本 花子", suggest: "self", why: "night", score: 0.55),
        ])
        // まとめて OK の見本（施策 14）: 1つ目の疑いに母艦の印
        doubts.items[0].sure = true
        doubts.items[0].sure_why = "PLAUD の区切りと声が両方合う"
        write(doubts, "app-feed-spkdoubt.json")
        var candidates: [SelfCandidate] = []
        for i in 1...12 {
            let start: Double = Double(i * 20)
            let score: Double = 1.0 - Double(i) / 20.0
            let why: String = i % 3 == 0 ? "plaud-most-talk" : "plaud-match"
            var candidate = SelfCandidate(id: "demo-c\(i)", day: day, audio: "demo.m4a", start: start, end: start + 6,
                                          text: "職場の見本の発言 \(i)", score: score, why: why)
            if i <= 3 {
                candidate.sure = true
                candidate.sure_why = "PLAUD の文とよく合う"
            }
            candidates.append(candidate)
        }
        write(SelfCandidateFeed(available: true, generated_at: iso.string(from: now), items: candidates), "app-feed-selfcand.json")
    }

    private struct DemoMisheard: Encodable {
        let suspects: [MisheardBox.Suspect]
        let checked: [String: Date]
        let kept: [String]
    }

    /// 同じ人かも・夜の読み直しの聞き間違い・言葉の候補のまとめて OK（施策 9・10・14。2026-11-13）。名前・言葉はすべて作り物
    private static func installAccuracy(base: URL, now: Date, day: String, talk: ConversationLog.Conversation,
                                        noisyLine: ConversationLog.Line) {
        let iso = ISO8601DateFormatter()
        let encoder = JSONEncoder()
        var members: [SamePersonGroup.Member] = []
        let ids: [String] = ["12", "15"]
        for (i, id) in ids.enumerated() {
            let sample = SamePersonGroup.Sample(time: iso.string(from: noisyLine.time), text: i == 0 ? "次の駅で降ります。" : "見本の短い返事です。",
                                                audio: "demo.m4a", start: Double(i * 5), end: Double(i * 5 + 3))
            let lines: Int = i == 0 ? 12 : 4
            members.append(SamePersonGroup.Member(id: id, name: "人物" + id, lines: lines, seconds: Double(lines * 3), samples: [sample]))
        }
        let groups: [SamePersonGroup] = [SamePersonGroup(id: "sp-demo-1", day: day, score: 0.74, people: members)]
        if let data = try? encoder.encode(SamePersonFeed(generated_at: iso.string(from: now), groups: groups)) {
            try? data.write(to: base.appendingPathComponent(SamePersonBook.file), options: .atomic)
        }
        // 夜の読み直しから来た聞き間違いの候補（「聞き間違いかも」に入っている形）
        guard let first = talk.lines.last else { return }
        var suspect = MisheardBox.Suspect(wrong: "会議室", guess: "第一会議室", reason: NightReviewRules.reasonHead + "：見本の理由",
                                          refs: [MisheardBox.Ref(day: day, time: first.time, text: first.text)], found: now)
        suspect.night = "nr-demo-1"
        if let data = try? encoder.encode(DemoMisheard(suspects: [suspect], checked: [:], kept: [])) {
            try? data.write(to: base.appendingPathComponent("misheard.json"), options: .atomic)
        }
        // 言葉の候補（母艦の辞書から）。2つに母艦の印
        var words: [WordCandidate] = []
        let texts: [String] = ["見本商事", "見本工業", "見本駅"]
        for (i, text) in texts.enumerated() {
            var w = WordCandidate(word: text, category: i == 2 ? "地名" : "社名", count: 5 - i, last: day)
            if i < 2 {
                w.sure = true
                w.sure_why = "何度も出て、書き方がそろっている"
            }
            words.append(w)
        }
        let saved = WordCandidateBook.Saved(items: words, generatedAt: iso.string(from: now), fetchedAt: now, dismissed: [])
        if let data = try? encoder.encode(saved) {
            try? data.write(to: base.appendingPathComponent("word-candidates.json"), options: .atomic)
        }
    }

    /// 母艦から読んだことにする写し（週のふり返り・見立ての台帳・会う前の一枚・朝のまとめの比べ・精度の通信簿・
    /// あまり開かれていない画面。2026-11-13。MothershipFeeds.swift）。人・会話・言葉はすべて作り物。
    /// 長いクロージャの式は型を決めるのに時間がかかって CI が落ちるので、明示的なループと型で書く
    private static func installMothershipFeeds(base: URL, now: Date, day: String, yesterday: String) {
        let iso = ISO8601DateFormatter()
        let encoder = JSONEncoder()
        func write<T: Encodable>(_ value: T, _ name: String) {
            if let data = try? encoder.encode(value) { try? data.write(to: base.appendingPathComponent(name), options: .atomic) }
        }
        // 週のふり返り（3つ）と見立ての台帳
        var weekly = WeeklyFeed(generated_at: iso.string(from: now))
        weekly.week = "2026-W46"
        weekly.from = yesterday
        weekly.to = day
        let kinds: [String] = ["theme", "stuck", "change"]
        let titles: [String] = ["見本の資料の話が3回出た", "会議室の予約が進んでいない", "先週より電車の会話が増えた"]
        let bodies: [String] = ["打ち合わせのたびに、見本の資料の締め切りの話になっています。",
                                "「取っておきますね」と言われたまま、まだ決まっていないようです。",
                                "移動中の短い会話が、先週の倍ほどありました。"]
        for i in 0..<3 {
            let evidence = WeeklyFeed.Evidence(day: day, source: "conversation", quote: "見本の引用 \(i + 1)")
            weekly.items.append(WeeklyFeed.Item(id: "demo-w\(i + 1)", kind: kinds[i], title: titles[i], body: bodies[i],
                                                evidence: [evidence]))
        }
        let statuses: [String] = ["alive", "weakened", "confirmed", "unknown"]
        let thoughts: [String] = ["朝に資料を作ると早く終わる（見本）", "会議は短い方が決まる（見本）",
                                  "電車では話さない方が疲れない（見本）", "週の初めは返事が遅い（見本）"]
        for i in 0..<4 {
            weekly.hypotheses.append(WeeklyFeed.Hypothesis(id: "demo-h\(i + 1)", text: thoughts[i], said_on: yesterday,
                                                           status: statuses[i], note: "見本の照らし合わせ", checked_on: day))
        }
        var feedback = WeeklyFeed.Feedback()
        feedback.today_three = WeeklyFeed.Feedback.Three(done: 4, skipped: 1, unknown: 2)
        feedback.proposal = WeeklyFeed.Feedback.Answers(accept: 2, later: 1, never: 0)
        feedback.brief_read = 5
        weekly.feedback = feedback
        write(weekly, "mfeed-weekly.json")
        // 会う前の一枚（1時間後に始まる見本の予定）
        let start: Date = now.addingTimeInterval(3600)
        var prep = PrepItem(id: "demo-e1", start: iso.string(from: start), end: iso.string(from: start.addingTimeInterval(1800)),
                            title: "見本の打ち合わせ")
        prep.people = ["見本 花子"]
        prep.last_talk = PrepItem.LastTalk(day: yesterday, summary: "資料はお昼までに送る、と話しました（見本）。")
        prep.promises = ["見本の資料を送る"]
        prep.recent = ["会議室を探している（見本）"]
        write(PrepFeed(generated_at: iso.string(from: now), items: [prep]), "mfeed-prep.json")
        // 朝のまとめの比べ（2日）
        var days: [BriefCompareDay] = []
        let compareDays: [String] = [day, yesterday]
        for d in compareDays {
            let codex: String = "昨日\n・9:00〜 朝の打ち合わせ（見本）\n今日の三つ\n1. 見本の資料を送る"
            let claude: String = "昨日は朝の打ち合わせ（見本）で、資料の締め切りが決まりました。\n今日はまず見本の資料を送りましょう。"
            days.append(BriefCompareDay(day: d, codex: codex, claude: claude))
        }
        write(BriefCompareFeed(generated_at: iso.string(from: now), days: days), "mfeed-briefcmp.json")
        // 精度の通信簿（3週。値の無い所は —）
        var weeks: [AccuracyWeek] = []
        for i in 0..<3 {
            var w = AccuracyWeek(week: "2026-W4\(6 - i)")
            w.caught_self = 0.7 - Double(i) * 0.03
            w.caught_other = i == 2 ? nil : 0.6
            w.person_n_kinds_median = 80 + i * 20
            w.fix_kept_ratio = 0.76
            w.judge_agree = i == 0 ? 0.8 : nil
            w.speaking_score = i == 1 ? nil : 62
            weeks.append(w)
        }
        write(AccuracyFeed(generated_at: iso.string(from: now), weeks: weeks), "mfeed-accuracy.json")
        // あまり開かれていない画面
        var unused = UnusedFeed(generated_at: iso.string(from: now), month: "2026-11")
        let screens: [String] = ["money", "answerKey", "unnamedVoices"]
        for (i, s) in screens.enumerated() {
            unused.items.append(UnusedScreen(screen: s, opens: i, days: 30, note: i == 0 ? "見本の覚え書き" : ""))
        }
        write(unused, "mfeed-unused.json")
    }

    /// 1日の年表の写し（今日と昨日）・反映の見張り・前に取り込んだ PayPay の行の印（2026-11-14。OneTimeline.swift）。
    /// 店・場所・人はすべて作り物。長いクロージャの式は CI が落ちるので、明示的なループと型で書く
    private static func installOneTimeline(base: URL, now: Date, day: String, yesterday: String, first: Date) {
        let encoder = JSONEncoder()
        let clock = DateFormatter()
        clock.locale = Locale(identifier: "en_US_POSIX")
        clock.dateFormat = "HH:mm"
        let midnight: Date = Calendar.current.startOfDay(for: now)
        let dir: URL = base.appendingPathComponent(OneTimelineBook.folder, isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        // 今日: 会話（見本）の前・あいだ・あと
        let offsets: [TimeInterval] = [-1800, 1200, 2400, 4500, 5400, -600]
        let lanes: [String] = ["位置", "決済", "LINE", "予定", "注文", "天気"]
        let texts: [String] = ["見本の駅に滞在", "見本のパン屋（かざした）", "見本 花子 と 3 件", "見本の打ち合わせ",
                               "見本の本の注文", "晴れ 18℃"]
        let amounts: [Int?] = [nil, 480, nil, nil, 1980, nil]
        let places: [String?] = ["見本の駅", nil, nil, nil, nil, nil]
        var rows: [TimelineRow] = []
        for i in 0..<offsets.count {
            var at: Date = first.addingTimeInterval(offsets[i])
            if at < midnight.addingTimeInterval(60) { at = midnight.addingTimeInterval(60 + Double(i) * 60) }
            if at > now { at = now.addingTimeInterval(-Double(i + 1) * 60) }
            var row = TimelineRow(time: clock.string(from: at), lane: lanes[i], text: texts[i])
            row.amount = amounts[i]
            row.place = places[i]
            if lanes[i] == "位置" { row.end = clock.string(from: min(now, at.addingTimeInterval(1500))) }
            rows.append(row)
        }
        let today = TimelineDay(day: day, generated_at: MothershipOutbox.isoString(now), rows: OneTimeline.sortedByTime(rows),
                                fetched: now.addingTimeInterval(-900))
        if let data = try? encoder.encode(today) { try? data.write(to: dir.appendingPathComponent(day + ".json"), options: .atomic) }
        var old: [TimelineRow] = []
        let oldTimes: [String] = ["08:10", "12:30", "19:05"]
        let oldLanes: [String] = ["位置", "決済", "LINE"]
        let oldTexts: [String] = ["見本の職場に滞在", "見本の定食屋（カードのメール）", "見本 太郎 と 5 件"]
        for i in 0..<oldTimes.count {
            var row = TimelineRow(time: oldTimes[i], lane: oldLanes[i], text: oldTexts[i])
            if oldLanes[i] == "決済" { row.amount = 850 }
            old.append(row)
        }
        let before = TimelineDay(day: yesterday, generated_at: MothershipOutbox.isoString(now), rows: old, fetched: now)
        if let data = try? encoder.encode(before) {
            try? data.write(to: dir.appendingPathComponent(yesterday + ".json"), options: .atomic)
        }
        // 反映の見張り（いくつかの所が止まっている見本）
        var table = ReflectionTable(generated_at: MothershipOutbox.isoString(now), today: day)
        table.destinations = ["取り込み", "年表", "朝のまとめ", "アプリへの配り", "ノート"]
        let elements: [String] = ["会話", "LINE", "位置", "決済", "PayPay", "予定", "注文"]
        let lags: [[Int?]] = [[0, 0, 0, 0, 0], [0, 0, 0, nil, 3], [0, 0, 1, 0, 9], [0, 0, 2, 0, nil],
                              [5, nil, nil, nil, nil], [0, 0, 0, 0, nil], [nil, nil, nil, nil, nil]]
        for i in 0..<elements.count {
            var cells: [String?] = []
            for lag in lags[i] {
                if let lag {
                    cells.append(HealthExport.dayKey(now.addingTimeInterval(-Double(lag) * 86400)))
                } else {
                    cells.append(nil)
                }
            }
            table.elements.append(ReflectionTable.Element(element: elements[i], cells: cells))
        }
        if let data = try? encoder.encode(table) {
            try? data.write(to: base.appendingPathComponent(OneTimelineBook.reflectionFile), options: .atomic)
        }
        // 前に取り込んだ PayPay の行（「もうある」の見本）
        let sent: [String] = [PayShots.knownKey(day: day, amount: 680)]
        if let data = try? encoder.encode(sent) {
            try? data.write(to: base.appendingPathComponent(PayShots.sentFile), options: .atomic)
        }
    }

    /// 入れた施策の様子・Claude の費用・正しさの抜き取り・録り方の実験の見本（2026-11-15。SettleFeeds.swift・
    /// RecordingExperimentViews.swift）。施策の名前は架空の見本、額も作り物。長いクロージャの式は CI が落ちるので、明示的なループと型で書く
    private static func installSettle(base: URL, now: Date, day: String, yesterday: String) {
        let encoder = JSONEncoder()
        let stamp: String = MothershipOutbox.isoString(now)
        // 入れた施策の様子（状態の違う見本を5つ）
        let numbers: [Int] = [36, 37, 38, 41, 47]
        let titles: [String] = ["施策の検品表（見本）", "費用の見張り（見本）", "家の PC の外からの見張り（見本）",
                                "正しさの抜き取り（見本）", "録り方の実験（見本）"]
        let statuses: [String] = ["live", "live", "not_started", "unused", "retire_candidate"]
        let uses: [Int?] = [6, 3, nil, 0, 0]
        let evidences: [String] = ["点検で 6 回開いた（見本）", "上限で止めた用途 1（見本）", "", "7 日答えなし（見本）",
                                   "7 日使われていない（見本）"]
        var rollout = RolloutFeed(generated_at: stamp)
        for i in 0..<numbers.count {
            let first: String? = statuses[i] == "not_started" ? nil : yesterday
            let last: String? = statuses[i] == "live" ? day : (statuses[i] == "not_started" ? nil : yesterday)
            rollout.items.append(RolloutItem(no: numbers[i], title: titles[i], first_live: first, last_live: last,
                                             uses_7d: uses[i], evidence: evidences[i], status: statuses[i]))
        }
        if let data = try? encoder.encode(rollout) {
            try? data.write(to: base.appendingPathComponent(SettleBook.rolloutFile), options: .atomic)
        }
        // 正しさの抜き取り（1つ）
        let check = CheckItem(id: "demo-check-1", day: yesterday, source: "digest",
                              claim: "昨日は見本の打ち合わせで、資料の締め切りが金曜に決まった（見本）",
                              evidence: "朝のまとめ「見本の資料は金曜まで」")
        if let data = try? encoder.encode(ChecksFeed(generated_at: stamp, items: [check])) {
            try? data.write(to: base.appendingPathComponent(SettleBook.checksFile), options: .atomic)
        }
        // Claude の費用（作り物の額）
        var costs = CostsFeed(month: String(day.prefix(7)), month_usd: 12.4, projected_usd: 26.57, monthly_usd: 100)
        let purposes: [String] = ["misheard", "correct", "headline", "asr-judge"]
        let spent: [Double] = [0.3, 0.12, 0.02, 0]
        let caps: [Double?] = [0.3, 0.2, 0.03, nil]
        for i in 0..<purposes.count {
            costs.today.append(CostToday(purpose: purposes[i], usd: spent[i], cap: caps[i], stopped: purposes[i] == "asr-judge"))
            costs.month_by_purpose.append(CostPurpose(purpose: purposes[i], usd: spent[i] * 10, calls: (i + 1) * 40))
        }
        if let data = try? encoder.encode(costs) {
            try? data.write(to: base.appendingPathComponent(SettleBook.costsFile), options: .atomic)
        }
        // 録り方の実験: 今日が2日目の見本
        RecordingExperiment.start = yesterday
    }

    /// 場所のノートの見本（2026-12-05。s57。S57EntityNote.swift）。すべて作り物
    private static func demoPlaceNote() -> PersonNote {
        var visits = PersonNoteSection(title: "立ち寄り", auto: true)
        visits.lines = ["- 行った日: 2 日（立ち寄り 3 回・うち名前が確か 3 回）", "| 日 | 時間 | 名前 | 決済 | 誰と |", "|---|---|---|---:|---|",
                        "| 11/14 | 12:10–12:50 | 確か | 780円 | 見本 花子 |"]
        var talks = PersonNoteSection(title: "そこでの会話", auto: true)
        talks.lines = ["- 11/14 12:10–12:50: 見本の資料の話"]
        var hand = PersonNoteSection(title: "メモ")
        hand.lines = ["- 窓ぎわの席が静か（見本）"]
        return PersonNote(name: "見本カフェ", sections: [visits, talks, hand])
    }

    /// 案件のノートの見本（2026-12-05。s57）。すべて作り物
    private static func demoProjectNote() -> PersonNote {
        var memo = PersonNoteSection(title: "メモ")
        memo.lines = ["見本案件の窓口（見本）"]
        var thread = PersonNoteSection(title: "話題の糸", auto: true)
        thread.lines = ["- いま: まだのことがある", "- 次の一手: 見本の資料を直して送る", "### 決まったこと", "- 締め切りは金曜（見本）"]
        return PersonNote(name: "見本案件", sections: [memo, thread])
    }

    /// 人物ノートの見本（2026-12-05。s55。S55PersonNote.swift）。自動の箱・字下げ・小見出し・表・たたむ長さの節。すべて作り物
    private static func demoNote() -> PersonNote {
        var now = PersonNoteSection(title: "いまの様子", auto: true)
        now.lines = ["- 見本の資料の締め切りが近い", "  - 金曜までに送ると言っていた（見本）", "- 来月に見本の旅行"]
        var basic = PersonNoteSection(title: "基本")
        basic.lines = ["- 仕事の見本の人", "### 好み", "- 甘いもの（見本）", "| 日 | こと |", "|---|---|", "| 11/14 | 見本の打ち合わせ |"]
        var memo = PersonNoteSection(title: "メモ")
        var lines: [String] = []
        for i in 1...9 {
            lines.append("- 見本のメモ \(i)")
        }
        memo.lines = lines
        return PersonNote(name: "見本 花子", sections: [now, basic, memo])
    }

    /// 人・話題の糸・場所・決めごとのページの見本（2026-11-15。PagesFeeds.swift）。名前・お店・話・決めごとはすべて作り物。
    /// 長いクロージャの式は CI が落ちるので、明示的なループと型で書く
    private static func installPages(base: URL, now: Date, day: String, yesterday: String, tomorrow: String) {
        let encoder = JSONEncoder()
        let stamp: String = MothershipOutbox.isoString(now)
        // 人のページ（「見本 花子」は話した相手の見本と同じ名前）
        var hanako = PersonPage(id: "pp-demo000000001", name: "見本 花子")
        hanako.group = "仕事"
        hanako.aliases = ["花子さん"]
        hanako.last_talk = PageTalk(day: day, summary: "朝の打ち合わせで、見本の資料を昼までに送る話", source: "app")
        hanako.last_line = yesterday
        hanako.line_7d = 4
        hanako.line_30d = 18
        hanako.talks_30d = 6
        hanako.topics = [PageDated(text: "見本の資料の締め切り", day: day), PageDated(text: "来月の見本の旅行の宿", day: yesterday)]
        hanako.promises = [PagePromise(text: "見本の資料を昼までに送る", by: "them", day: day, source: "talk"),
                           PagePromise(text: "会議室を取る", by: "me", day: day, source: "task")]
        hanako.likes = ["甘いものが好き（見本）"]
        hanako.next_line = "旅行の宿は決まりましたか（見本）"
        hanako.next_why = "来月の旅行の宿をまだ決めていない"
        hanako.upcoming = PageUpcoming(day: tomorrow, time: "15:00", title: "見本の会議")
        hanako.note = demoNote()
        var taro = PersonPage(id: "pp-demo000000002", name: "見本 太郎")
        taro.group = "友人"
        taro.last_talk = PageTalk(day: yesterday, summary: "LINE「週末どうする？」", source: "line")
        taro.line_7d = 2
        taro.line_30d = 9
        // 長い名前・長い文の見本（s23 の 試3。作り物）
        var longp = PersonPage(id: "pp-demo000000003", name: DemoData.longPersonName)
        longp.group = "とても長い名前のグループの見本（作り物）"
        longp.last_talk = PageTalk(day: day, summary: DemoData.longTaskText, source: "app")
        longp.line_7d = 1
        longp.line_30d = 3
        longp.topics = [PageDated(text: DemoData.longTaskText, day: day)]
        let people = PeoplePagesFeed(generated_at: stamp, items: [hanako, taro, longp])
        if let data = try? encoder.encode(people) {
            try? data.write(to: base.appendingPathComponent(PagesBook.peopleFile), options: .atomic)
        }
        // 話題の糸（仕事と自分の予定を1本ずつ）
        var work = ThreadPage(id: "th-demo000000001", title: "見本案件", kind: "work", status: "open", last_day: day)
        work.decided = [PageDated(text: "締め切りは金曜（見本）", day: yesterday)]
        work.open = [PageDated(text: "見積もりの確認（見本）", day: day)]
        work.next = "見本の資料を直して送る"
        work.days = [day, yesterday]
        work.source = "claude"
        work.note = demoProjectNote()
        var trip = ThreadPage(id: "th-demo000000002", title: "見本の旅行", kind: "private", status: "settled", last_day: yesterday)
        trip.decided = [PageDated(text: "宿は予約した（見本）", day: yesterday)]
        trip.days = [yesterday]
        let threads = ThreadsFeed(generated_at: stamp, items: [work, trip])
        if let data = try? encoder.encode(threads) {
            try? data.write(to: base.appendingPathComponent(PagesBook.threadsFile), options: .atomic)
        }
        // 場所のページ
        var cafe = PlacePage(id: "pl-demo000000001", name: "見本カフェ", sure: true, visit_days: 2, visits: 3, last_day: day)
        cafe.spent = 1280
        cafe.with = ["見本 花子"]
        cafe.recent = [PlaceVisit(day: day, time: "12:10–12:50", amount: 780, with: ["見本 花子"], talk: "見本の資料の話"),
                       PlaceVisit(day: yesterday, time: "09:00–09:20", amount: nil, with: [], talk: "")]
        cafe.note = demoPlaceNote()
        var longPlace = PlacePage(id: "pl-demo000000002", name: DemoData.longPlaceName, sure: true, visit_days: 1, visits: 1, last_day: yesterday)
        longPlace.recent = [PlaceVisit(day: yesterday, time: "10:00–10:30", amount: nil, with: [], talk: DemoData.longTaskText)]
        let places = PlacePagesFeed(generated_at: stamp, items: [cafe, longPlace])
        if let data = try? encoder.encode(places) {
            try? data.write(to: base.appendingPathComponent(PagesBook.placesFile), options: .atomic)
        }
        // 決めごと（1つは明日が期限＝今日の「気をつけること」に出る）
        let options: [DecisionOption] = [DecisionOption(n: 1, label: "やめる（見本）", detail: "何もしない", is_default: true),
                                         DecisionOption(n: 2, label: "続ける（見本）", detail: "月 500 円", is_default: false)]
        let soon = DecisionItem(id: "d-demo00000001", title: "見本の月額サービスを続けるか", deadline: tomorrow,
                                defaultAnswer: "やめる（見本）", options: options, background: "見本の背景の説明です。", opened: yesterday)
        let later = DecisionItem(id: "d-demo00000002", title: "見本の音声をいつまで残すか", deadline: nil,
                                 defaultAnswer: "全部残す（見本）", options: [], background: "", opened: nil)
        let decisions = DecisionsFeed(generated_at: stamp, items: [soon, later])
        if let data = try? encoder.encode(decisions) {
            try? data.write(to: base.appendingPathComponent(PagesBook.decisionsFile), options: .atomic)
        }
        installSummaries(base: base, stamp: stamp, day: day, yesterday: yesterday)
    }

    /// 月・年のまとめと会った記録の見本（2026-12-05。s60。S60Summaries.swift）。名前・お店・話はすべて作り物
    private static func installSummaries(base: URL, stamp: String, day: String, yesterday: String) {
        let month: String = String(day.prefix(7))
        let flow = SummarySection(title: "この月の流れ", lines: ["- 前半は見本の資料づくりが中心だった（見本）", "- たぶん: 週末は見本の友だちと遊ぶ日が多かった"])
        let met = SummarySection(title: "会った人", lines: ["| 人 | 会った日 | 主に |", "|---|---|---|", "| 見本 太郎 | 2 | 見本カフェで食事 |"])
        let done = SummarySection(title: "やったこと（1 行ずつ）", lines: ["- 会った: 1 人・だれかと会った日 2 日", "- 書き残した: 1 日のまとめ 20 日分"])
        let thisMonth = SummaryPage(key: month, title: "月のまとめ（見本）", sections: [flow, met, done])
        let year = SummaryPage(key: String(day.prefix(4)), title: "年のまとめ（見本）",
                               sections: [SummarySection(title: "月ごとの流れ", lines: ["### 見本の月", "- 見本の資料づくりを始めた"])])
        var log = MetLog()
        log.recent = [MetEntry(day: day, person: "見本 太郎", kind: "会った", place: "見本カフェ", what: "食事", talk: "見本の旅行の話", sure: true),
                      MetEntry(day: yesterday, person: "見本 花子", kind: "通話・オンライン", place: "", what: "通話", talk: "", sure: false)]
        log.by_month = [MetMonth(month: month, met_days: 2, online_days: 1, people: ["見本 太郎", "見本 花子"])]
        let feed = SummariesFeed(generated_at: stamp, months: [thisMonth], years: [year], met: log)
        if let data = try? JSONEncoder().encode(feed) {
            try? data.write(to: base.appendingPathComponent(SummariesBook.file), options: .atomic)
        }
    }

    /// PayPay のスクショから読めたことにする行（PayPayShotView の見本。1つは「もうある」）
    static func payShotRows() -> [PayShotRow] {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        let day: String = f.string(from: Date())
        let yesterday: String = f.string(from: Date().addingTimeInterval(-86400))
        var rows: [PayShotRow] = []
        rows.append(PayShotRow(time: day + "T12:34:00+09:00", day: day, shop: "見本の弁当屋", amount: 680, method: "PayPay残高"))
        rows.append(PayShotRow(time: nil, day: day, shop: "見本のコンビニ", amount: 248, method: "PayPay残高"))
        rows.append(PayShotRow(time: yesterday + "T19:02:00+09:00", day: yesterday, shop: "見本の居酒屋", amount: 3200,
                               method: "クレジット"))
        return rows
    }
}
#endif
