import SwiftUI

/// 時計の画面。上下にめくる7枚（2026-11-07）:
/// 録音 / 頼まれごと / 次の予定 / さっきの会話 / 聞く / 昨日と今日 / 様子。
/// 録音の画面は前と同じ。ほかの画面の中身は iPhone から届く（iPhone が離れていても、前に届いた分を出す）。
/// 2026-11-12 から、録音より下の6枚は、この時計でよく見るものから並べる（WatchPages。回数がたまるまでは上の順のまま）。
struct WatchContentView: View {
    @Environment(WatchRecorder.self) private var recorder
    @Environment(\.scenePhase) private var scenePhase
    /// 常時表示で暗いまま（手首を下ろしている）か（画面の段階の記録に添える。2026-11-29。s41 の 4）
    @Environment(\.isLuminanceReduced) private var isLuminanceReduced
    /// 並びは開いたときに決め、見ている間は動かさない
    @State private var pages: [WatchPages.Page] = WatchPages.order(WatchPages.counts())
    @State private var current: WatchPages.Page = .record
    /// 手首を下ろした（前面でなくなった）時刻。しばらく下ろしていたら、次に見たとき時刻に戻す（2026-11-30。s43）
    @State private var leftAt: Date?
    /// 増えたら、録音の画面をいちばん上（大きな時刻）まで戻す（s43）
    @State private var homeToken = 0

    var body: some View {
        TabView(selection: $current) {
            ForEach(pages, id: \.self) { page in
                pageView(page).tag(page)
            }
        }
        .tabViewStyle(.verticalPage)
        // しばらく手首を下ろしていたら、暗い画面のうちに録音の画面（大きな時刻）へ戻しておく（2026-11-30。s43）
        .task(id: scenePhase) {
            guard scenePhase != .active else { return }
            try? await Task.sleep(for: .seconds(S43WatchClock.homeAfter))
            if !Task.isCancelled, scenePhase != .active, recorder.isRecording { goHome() }
        }
        // 2秒以上見ていたら1回と数える（めくって通り過ぎただけのものは数えない）
        .task(id: current) {
            try? await Task.sleep(for: .seconds(2))
            if !Task.isCancelled { WatchPages.add(current) }
        }
        .onChange(of: scenePhase) { _, phase in
            // 画面が出ているか（外出中・画面が消えているあいだだけ様子の知らせを間引く。2026-11-29。s39 の 5）
            S39WatchPowerSide.setScreen(phase == .active)
            // 録音中は、しばらく下ろしたあとに見たら大きな時刻から（裏で眠って上の待ちが動かなかったときの分。s43）
            if phase == .active {
                if S43WatchClock.goHome(leftAt: leftAt, now: .now, recording: recorder.isRecording) { goHome() }
                leftAt = nil
            } else if leftAt == nil {
                leftAt = .now
            }
            // 前面に出た・裏に回った時刻を残す（だれがアプリを前に戻しているかを後で分ける。2026-11-29。s41 の 4）
            S41WatchGapSide.phaseChanged(S41GapTrail.phaseCode(active: phase == .active, inactive: phase == .inactive),
                                         recording: recorder.isRecording, dimmed: isLuminanceReduced,
                                         guarding: recorder.isGuarding)
            if phase == .active {
                recorder.refreshStatus()
                // 止めるボタンを押さずに止まっていた録音を始め直す（アラームのあとなど。2026-11-20）
                Task { await recorder.resumeIfWanted() }
                // 朝に戻す道の試しの用意がオンのときだけ、ヘルスケアの許可を 1 回聞く（2026-12-12。s74。S74WatchSide.swift）
                Task { await S74WakeBridge.shared.prepareIfArmed() }
            }
        }
        .onAppear {
            S39WatchPowerSide.setScreen(scenePhase == .active)
            S41WatchGapSide.phaseChanged("open", recording: recorder.isRecording, dimmed: isLuminanceReduced,
                                         guarding: recorder.isGuarding)
            recorder.refreshStatus()
        }
    }

    /// 録音の画面のいちばん上（大きな時刻）へ戻す（s43）
    private func goHome() {
        current = .record
        homeToken += 1
    }

    @ViewBuilder
    private func pageView(_ page: WatchPages.Page) -> some View {
        switch page {
        case .record: RecordPage(homeToken: homeToken)
        case .tasks: TasksPage()
        case .next: NextEventPage()
        case .last: LastTalkPage()
        case .ask: AskPage()
        case .morning: MorningPage()
        case .status: StatusPage()
        }
    }
}

/// めくる画面の並び（2026-11-12）。録音はいつもいちばん上。ほかは、この時計で見た回数の多い順（同じなら前からの順）。
/// 回数は時計の中だけに数える。合わせて30回見るまでは、前からの順のまま（少ない回数で並びが揺れないように）。
enum WatchPages {
    enum Page: String, CaseIterable, Hashable {
        case record, tasks, next, last, ask, morning, status
    }

    static let key = "watchPageViews"
    /// これだけ見るまでは並べ替えない
    static let minimumViews = 30

    static func counts() -> [String: Int] {
        UserDefaults.standard.dictionary(forKey: key) as? [String: Int] ?? [:]
    }

    static func add(_ page: Page) {
        var all = counts()
        all[page.rawValue, default: 0] += 1
        UserDefaults.standard.set(all, forKey: key)
    }

    /// 並び。録音がいちばん上で、残りは回数の多い順
    static func order(_ counts: [String: Int]) -> [Page] {
        let rest = Array(Page.allCases.dropFirst())
        let total = rest.reduce(0) { $0 + (counts[$1.rawValue] ?? 0) }
        guard total >= minimumViews else { return Page.allCases }
        let sorted = rest.enumerated().sorted { a, b in
            let ca = counts[a.element.rawValue] ?? 0
            let cb = counts[b.element.rawValue] ?? 0
            return ca != cb ? ca > cb : a.offset < b.offset
        }.map(\.element)
        return [.record] + sorted
    }
}

/// 時刻の言い方（「10:30」）
private func clock(_ seconds: Double) -> String {
    Date(timeIntervalSince1970: seconds).formatted(date: .omitted, time: .shortened)
}

/// 日付つきの時刻（今日なら時刻だけ）
private func when(_ seconds: Double) -> String {
    let date = Date(timeIntervalSince1970: seconds)
    return Calendar.current.isDateInToday(date)
        ? date.formatted(date: .omitted, time: .shortened)
        : date.formatted(.dateTime.month().day().hour().minute())
}

/// 画面の見出し
private struct PageTitle: View {
    let text: String
    let symbol: String

    var body: some View {
        Label(text, systemImage: symbol)
            .font(.headline)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// まだ iPhone から何も届いていないとき
private struct NothingYet: View {
    var body: some View {
        Text("まだ iPhone から届いていません。iPhone の LifeLog を開くと届きます。")
            .font(.footnote)
            .foregroundStyle(LL.dim)
    }
}

// MARK: - 録音（前と同じ）

private struct RecordPage: View {
    /// 増えたら、いちばん上（大きな時刻）まで戻す（2026-11-30。s43）
    var homeToken = 0
    @Environment(WatchRecorder.self) private var recorder
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// 常時表示で暗いまま（手首を下ろしている）か（s43）
    @Environment(\.isLuminanceReduced) private var dimmed
    /// 「違う、〇〇さん」（押すと音声入力。2026-11-19。s18）
    @State private var fix = ""
    /// 「ほか」を開いているか（2026-11-21。s20 の 体20）
    @State private var more = false
    @State private var breathe = false

    /// 「:」の色で見せる録音の様子（s43）
    private var clockStatus: S43WatchClock.Status {
        S43WatchClock.status(stalled: recorder.isStalled, unsent: recorder.unsent, lateAt: ChunkCutter.scaled(4),
                             holding: recorder.awayHolding || recorder.batteryFirst)
    }

    var body: some View {
        // 表に出すのは、よく使う 3 つ（使った回数で並べ替え。2026-11-21。s20 の 体20）。ほかは「ほか」の中
        let split = WatchAction.split(recording: recorder.isRecording)
        // 録音中で手首を下ろしているあいだは、時刻だけ（文字盤の代わり。押すところを出さない。2026-11-30。s43）
        if recorder.isRecording && dimmed {
            WatchClockFace(status: clockStatus)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
        ScrollViewReader { proxy in
        ScrollView {
            VStack(spacing: 8) {
                // 録音中は、いちばん上に大きな時刻（手首を上げるたびに LifeLog が出ても時刻が読める。2026-11-30。s43）
                // 1 画面ぶんの高さにして、輪とボタンは竜頭を回した下に置く（本人が選んだ「静かな文字盤」）
                if recorder.isRecording {
                    WatchClockFace(status: clockStatus)
                        .containerRelativeFrame(.vertical)
                        .id(S43WatchClock.topID)
                    // 下の角に輪の頭がのぞいていた（11/30 の実機）。文字盤のあいだは輪が見えないよう、すき間をあける
                    Color.clear.frame(height: S43WatchClock.belowGap)
                }
                // 輪＋大きな数字 1 つ（輪＝今日録れた時間・数字は切り替え。2026-11-22。s22 の 見16。WatchRing.swift）
                WatchRing(recording: recorder.isRecording, recorded: recorder.recordedToday, unsent: recorder.unsent,
                          waiting: recorder.board.info?.reviewWaiting) {
                    Task { await recorder.toggle() }
                }
                Text(recorder.isRecording ? "録音中" : "停止中")
                    .font(.headline)
                    .foregroundStyle(recorder.isRecording ? LL.text : LL.dim)
                ForEach(split.top) { action in actionView(action) }
                // 届くのは後でいい（電池優先）。外出の前に 1 回押すだけ（いつも表に出す。2026-11-29。s40）
                Button {
                    recorder.toggleBatteryFirst()
                } label: {
                    Label(recorder.batteryFirst ? "電池優先: オン" : "電池優先: オフ", systemImage: "battery.100percent.bolt")
                        .font(.caption2)
                }
                .tint(recorder.batteryFirst ? LL.warn : LL.dim)
                if !split.rest.isEmpty {
                    Button {
                        withAnimation(LL.Motion.fade) { more.toggle() }
                    } label: {
                        Label(more ? "畳む" : "ほか（\(split.rest.count)）", systemImage: more ? "chevron.up" : "ellipsis")
                            .font(.caption2)
                    }
                    .tint(LL.dim)
                    if more {
                        ForEach(split.rest) { action in actionView(action) }
                    }
                }
                if let answer = recorder.recentAnswer {
                    Text(answer)
                        .font(.caption2)
                        .multilineTextAlignment(.leading)
                        .onTapGesture { recorder.clearAnswer() }
                }
                if !recorder.message.isEmpty {
                    Text(recorder.message)
                        .font(.footnote)
                        .foregroundStyle(LL.dim)
                        .multilineTextAlignment(.center)
                }
                // iPhone とのつながりと、送れていない録音
                VStack(spacing: 2) {
                    // 今日録れた時間と、最後に届いた時刻（2026-11-22。s21 の 使5）
                    Text(S21Watch.todayLine(recorded: recorder.recordedToday, delivered: recorder.lastDelivered))
                        .foregroundStyle(LL.text)
                    Text(recorder.link)
                    if recorder.unsent > 0 {
                        Text("iPhone に送っていない録音 \(recorder.unsent) 個")
                            .foregroundStyle(recorder.unsent >= ChunkCutter.scaled(4) ? LL.warn : LL.dim)
                    }
                    // 家の PC に届いていて、iPhone が PC から受け取るのを待っている（失われない。2026-11-18）
                    if recorder.relayWaiting > 0 {
                        Text("家の PC に届いた録音 \(recorder.relayWaiting) 個（iPhone は PC から受け取ります）")
                    }
                    if recorder.lowPower {
                        Text("低電力モード: 15分ほどごとにまとめて送ります")
                    }
                    // 電池優先（2026-11-29。s40）
                    if recorder.batteryFirst && !recorder.awayHolding {
                        Text("電池優先: 届くのは後になります（文字の中身は同じ）")
                    }
                    // 外出モード（2026-11-21。s19 の 休8）
                    if recorder.awayHolding {
                        Text("外出モード: 家に戻るか充電を始めたら、まとめて送ります")
                    }
                    // 電池が少ないので、区切りを自動で5分にしている（2026-11-07）
                    if recorder.batterySaving {
                        Text("電池が少ないので、5分ごとに区切っています")
                    }
                    // 寝ている時間なので 5 分に（2026-11-22。s21 の 電3）
                    if recorder.sleepSaving {
                        Text("寝ている時間なので、5分ごとに区切っています")
                    }
                }
                .font(.caption2)
                .foregroundStyle(LL.dim)
                .multilineTextAlignment(.center)
            }
        }
        .onChange(of: homeToken) { _, _ in proxy.scrollTo(S43WatchClock.topID, anchor: .top) }
        }
        .onAppear { recorder.refreshDrinks() }
        }
    }

    /// ボタン 1 つ（押した回数を数えて、よく使う順に並べる）
    @ViewBuilder
    private func actionView(_ action: WatchAction) -> some View {
        switch action {
        case .mark:
            // 指のダブルタップでも押せる
            Button {
                WatchAction.used(.mark)
                recorder.mark()
            } label: {
                Label("印", systemImage: "star.fill")
            }
            .tint(LL.warn)
            .handGestureShortcut(.primaryAction)
        case .newPerson:
            // 初めての人と話しているときの印（2026-11-06）
            Button {
                WatchAction.used(.newPerson)
                recorder.markNewPerson()
            } label: {
                Label("初めての人", systemImage: "person.badge.plus").font(.caption2)
            }
        case .meeting:
            Button {
                WatchAction.used(.meeting)
                recorder.toggleMeeting()
            } label: {
                Label(recorder.meetingOn ? "会議を終える" : "会議", systemImage: "person.3").font(.caption2)
            }
            .tint(recorder.meetingOn ? LL.warn : nil)
        case .crowd:
            // 初めての人が多い日（飲み会・イベント。区切りごとに印。2026-11-21。s19 の 休17）
            Button {
                WatchAction.used(.crowd)
                recorder.toggleCrowd()
            } label: {
                Label(recorder.crowdOn ? "初めての人が多い: 終える" : "初めての人が多い", systemImage: "person.3.sequence")
                    .font(.caption2)
            }
            .tint(recorder.crowdOn ? LL.warn : nil)
        case .drink:
            // お酒を 1 杯（2026-11-21。s19 の 休30。翌日の体調と並べるのは母艦）
            Button {
                WatchAction.used(.drink)
                recorder.drink()
            } label: {
                Label(recorder.drinksToday > 0 ? "お酒 +1（今日 \(recorder.drinksToday) 杯）" : "お酒 +1", systemImage: "wineglass")
                    .font(.caption2)
            }
        case .ask:
            // さっき何て言った？（iPhone の記録の直近の3行。2026-11-06）
            Button {
                WatchAction.used(.ask)
                recorder.askRecent()
            } label: {
                if recorder.asking {
                    ProgressView()
                } else {
                    Label("さっき何て言った？", systemImage: "text.bubble").font(.caption2)
                }
            }
        case .fix:
            // 声で直す（「違う、〇〇さん」。押すと話して入れられる。2026-11-19。s18）
            TextField("違う、〇〇さん", text: $fix)
                .font(.caption2)
                .onSubmit {
                    WatchAction.used(.fix)
                    recorder.voiceFix(fix)
                    fix = ""
                }
        }
    }
}

// MARK: - 頼まれごと

private struct TasksPage: View {
    @Environment(WatchRecorder.self) private var recorder

    var body: some View {
        let board = recorder.board
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                PageTitle(text: "頼まれごと（\(board.openCount)）", symbol: "checklist")
                if board.info == nil {
                    NothingYet()
                } else if board.tasks.isEmpty {
                    Text("まだのものはありません。").font(.footnote).foregroundStyle(LL.dim)
                }
                ForEach(board.tasks) { item in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(item.what)
                            .font(.footnote)
                        let sub = [item.due, item.from].compactMap { $0 }.joined(separator: "・")
                        if !sub.isEmpty {
                            Text(sub)
                                .font(.caption2)
                                .foregroundStyle(item.late == true ? LL.warn : LL.dim)
                        }
                        Button {
                            board.markDone(item.id)
                        } label: {
                            Label("済み", systemImage: "checkmark")
                                .font(.caption2)
                        }
                        .tint(LL.good)
                    }
                    .padding(.vertical, 2)
                    Divider()
                }
            }
        }
    }
}

// MARK: - 次の予定

private struct NextEventPage: View {
    @Environment(WatchRecorder.self) private var recorder

    var body: some View {
        let board = recorder.board
        ScrollView {
            VStack(alignment: .leading, spacing: 6) {
                PageTitle(text: "次の予定", symbol: "calendar")
                if board.info == nil {
                    NothingYet()
                } else if let event = board.info?.next {
                    Text(event.title).font(.footnote).bold()
                    Text(clock(event.start) + (event.end.map { "〜" + clock($0) } ?? ""))
                        .font(.caption2)
                    if let place = event.place {
                        Text(place).font(.caption2).foregroundStyle(LL.dim)
                    }
                    if let people = event.people, !people.isEmpty {
                        Text("会う人: " + people.joined(separator: "、")).font(.caption2)
                    }
                    if let brief = event.brief {
                        Text(brief)
                            .font(.caption2)
                            .foregroundStyle(LL.dim)
                    }
                } else {
                    Text("12時間以内の予定はありません。").font(.footnote).foregroundStyle(LL.dim)
                }
            }
        }
    }
}

// MARK: - さっきの会話

private struct LastTalkPage: View {
    @Environment(WatchRecorder.self) private var recorder

    var body: some View {
        let board = recorder.board
        ScrollView {
            VStack(alignment: .leading, spacing: 6) {
                PageTitle(text: "さっきの会話", symbol: "text.bubble")
                // その場の耳打ち（いま話している相手。震わせない。10 分で消える。2026-11-24。s25 の 大10）
                if let whisper = board.info?.whisper, Date().timeIntervalSince1970 - whisper.at < 600 {
                    S25TWhisperGlance(whisper: whisper)
                    Divider()
                }
                // 会議の相棒（会議モードのあいだの宿題・聞き忘れ・決まったこと。2026-11-15）
                if let meeting = board.info?.meeting {
                    MeetingGlance(meeting: meeting)
                    Divider()
                }
                // 家の PC が書いている途中の下書き（仮。30分より前のものは出さない。2026-11-07）
                if let draft = board.info?.draft, let lines = draft.lines, !lines.isEmpty,
                   Date().timeIntervalSince1970 - draft.start < 30 * 60 {
                    Text("仮（\(clock(draft.start))〜・書いている途中）")
                        .font(.caption2)
                        .foregroundStyle(LL.warn)
                    ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                        Text(line).font(.caption2).foregroundStyle(LL.dim)
                    }
                    Divider()
                }
                if board.info == nil {
                    NothingYet()
                } else if let talk = board.info?.last {
                    Text(when(talk.start) + (talk.end.map { "〜" + clock($0) } ?? ""))
                        .font(.caption2)
                    if let title = talk.title {
                        Text(title).font(.footnote).bold()
                    }
                    if let people = talk.people, !people.isEmpty {
                        Text(people.joined(separator: "、")).font(.caption2).foregroundStyle(LL.dim)
                    }
                    ForEach(Array((talk.points ?? []).enumerated()), id: \.offset) { _, point in
                        Text("・" + point).font(.caption2)
                    }
                } else {
                    Text("まだ閉じた会話はありません。").font(.footnote).foregroundStyle(LL.dim)
                }
            }
        }
    }
}

// MARK: - 聞く

private struct AskPage: View {
    @Environment(WatchRecorder.self) private var recorder
    @State private var text = ""

    var body: some View {
        let board = recorder.board
        ScrollView {
            VStack(alignment: .leading, spacing: 6) {
                PageTitle(text: "記録に聞く", symbol: "questionmark.bubble")
                // 押すと、音声入力（話して入れる）か文字で入れられる
                TextField("聞きたいこと", text: $text)
                    .onSubmit { send() }
                Button {
                    send()
                } label: {
                    Label("聞く", systemImage: "paperplane")
                }
                .disabled(text.trimmingCharacters(in: .whitespaces).isEmpty)
                if let question = board.question {
                    Text("質問: " + question).font(.caption2).foregroundStyle(LL.dim)
                }
                if !board.askState.isEmpty, board.answer == nil {
                    HStack(spacing: 4) {
                        if board.asking { ProgressView().frame(width: 16, height: 16) }
                        Text(board.askState).font(.caption2)
                    }
                }
                if let answer = board.answer {
                    Text(answer).font(.footnote)
                }
            }
        }
    }

    private func send() {
        recorder.board.ask(text)
        text = ""
    }
}

// MARK: - 昨日と今日（2026-11-09。前の「朝の読み上げ」。声で読むのはやめた）

private struct MorningPage: View {
    @Environment(WatchRecorder.self) private var recorder

    var body: some View {
        let board = recorder.board
        ScrollView {
            VStack(alignment: .leading, spacing: 6) {
                PageTitle(text: "昨日と今日", symbol: "sun.max")
                if board.info == nil {
                    NothingYet()
                } else if let brief = board.info?.morning {
                    Text(brief.text).font(.footnote)
                } else {
                    Text("まだ今日の分がありません。iPhone の LifeLog を開くと作ります。")
                        .font(.footnote).foregroundStyle(LL.dim)
                }
            }
        }
    }
}

// MARK: - 様子

private struct StatusPage: View {
    @Environment(WatchRecorder.self) private var recorder

    var body: some View {
        let board = recorder.board
        ScrollView {
            VStack(alignment: .leading, spacing: 6) {
                PageTitle(text: "様子", symbol: "waveform.path.ecg")
                // 今日録れた時間と、最後に届いた時刻（2026-11-22。s21 の 使5）
                Text("今日録れた " + S21Watch.durationText(recorder.recordedToday)).font(.caption2)
                Text("最後に届いた " + (recorder.lastDelivered.map { when($0.timeIntervalSince1970) } ?? "まだ")).font(.caption2)
                Text(recorder.link).font(.caption2)
                Text("時計から送っていない録音 \(recorder.unsent) 個")
                    .font(.caption2)
                    .foregroundStyle(recorder.unsent >= ChunkCutter.scaled(4) ? LL.warn : LL.text)
                if recorder.relayWaiting > 0 {
                    Text("家の PC に届いて iPhone の受け取り待ち \(recorder.relayWaiting) 個").font(.caption2)
                }
                if let status = board.info?.status {
                    if let pending = status.pending {
                        Text("iPhone の文字起こし待ち \(pending) 件").font(.caption2)
                    }
                    if let processed = status.processed {
                        Text("最後に文字にした " + when(processed)).font(.caption2)
                    }
                }
                if let made = board.info?.made {
                    Text("iPhone から届いた " + when(made))
                        .font(.caption2)
                        .foregroundStyle(LL.dim)
                }
                if recorder.lowPower {
                    Text("低電力モード: 15分ほどごとにまとめて送ります").font(.caption2).foregroundStyle(LL.dim)
                }
                if recorder.batterySaving {
                    Text("電池が少ないので、5分ごとに区切っています（電池が戻れば短めに戻します）")
                        .font(.caption2).foregroundStyle(LL.dim)
                }
                // あと何個・約何分・いま送り直す・電池の先回り・確かめ待ちの ○×（2026-11-22。s22 の 楽6・楽13・楽19）
                S22WatchStatusExtras()
                // 朝に戻す道の試し（試しの用意がオンのときだけ出る。2026-12-12。s74。S74WatchSide.swift）
                S74TrialRow()
            }
        }
    }
}

// MARK: - 耳打ち（2026-11-24。s25 の 大10）

private struct S25TWhisperGlance: View {
    let whisper: WatchInfo.Whisper

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Label(whisper.person, systemImage: "person.wave.2").font(.caption.bold())
            if let last = whisper.lastTalk {
                Text("前回: " + last).font(.caption2).foregroundStyle(LL.dim)
            }
            ForEach(Array((whisper.promises ?? []).enumerated()), id: \.offset) { _, p in
                Text("約束: " + p).font(.caption2)
            }
        }
    }
}
