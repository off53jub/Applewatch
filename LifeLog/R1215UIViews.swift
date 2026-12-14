import SwiftUI

// 2026-12-15（外部レビュー 2 回目のその 3）の画面。決まりは R1215UIRules.swift。
// - 今日の枠の見出し（R1215FrameTitle）と「本人の対応が要ること」が空のときの 1 行
// - 点検の「いま本人がすること」（R1215ActNowSection）・機械がしたこと（R1215MachineSection）
// - 設定の「よく使う」（R1215FrequentSection）・くわしい設定の入口（R1215MoreSection）
// - 探すの「スイッチ」の結果（R1215SwitchResultsSection）
// 新しい知らせ・問いは足さない。保存のキーは前のまま。

// MARK: - 今日の枠

/// 枠の見出し（行の背景なし）
struct R1215FrameTitle: View {
    let frame: R1215TodayFrame

    var body: some View {
        Section {
            Label(frame.title, systemImage: frame.symbol)
                .font(.headline)
                .foregroundStyle(LL.text)
                .accessibilityAddTraits(.isHeader)
        }
        .listRowBackground(Color.clear)
        .listRowInsets(EdgeInsets(top: 12, leading: 4, bottom: 0, trailing: 4))
    }
}

/// 「本人の対応が要ること」に何も無いとき
struct R1215NothingRow: View {
    var body: some View {
        Section {
            Label("いま本人がすることはありません", systemImage: "checkmark.circle")
                .font(.callout)
                .foregroundStyle(LL.dim)
        }
    }
}

/// 家の PC の LifeLog PC が古いか（「家の PC を新しく」のカードと同じ読み方）
@MainActor
enum R1215PC {
    static func isOld(_ pipeline: Pipeline) -> Bool {
        let pc = pipeline.homePC
        guard pc.isConfigured else { return false }
        return !FeatureProof.missingOnPC(version: pc.version, features: pc.features).isEmpty
    }
}

// MARK: - 点検

/// 点検のいちばん上: 本人が動かないと進まないものだけ（無ければ「ありません」の 1 行）
struct R1215ActNowSection: View {
    @Environment(Pipeline.self) private var pipeline

    var body: some View {
        let waiting: Int = S26UBook.shared.waitingOpen
        let sign: String? = Provisioning.isNear() ? Provisioning.expiryText() : nil
        let lag: String? = S25UBook.watchLagLine()
        let rows: [R1215Check.Row] = R1215Check.rows(signNear: sign != nil, waiting: waiting, watchLag: lag != nil,
                                                    pcOld: R1215PC.isOld(pipeline))
        Section {
            if rows.isEmpty {
                Label("いま本人がすることはありません", systemImage: "checkmark.circle")
                    .foregroundStyle(LL.dim)
            }
            ForEach(rows, id: \.self) { row in
                rowView(row, waiting: waiting, sign: sign, lag: lag)
            }
        } header: {
            LLHeader(title: "いま本人がすること", symbol: "hand.point.up.left")
        } footer: {
            Text("本人が動かないと進まないものだけを先に出します。ほかの点検は下にあります。")
        }
    }

    @ViewBuilder
    private func rowView(_ row: R1215Check.Row, waiting: Int, sign: String?, lag: String?) -> some View {
        switch row {
        case .signExpiry:
            S24RoleLabel(text: "署名の期限 " + (sign ?? "") + "。切れる前に Sideloadly で入れ直してください（記録は消えません）",
                         role: S24Alerts.role(.signExpiry))
        case .waiting:
            NavigationLink {
                S26UWaitingView()
            } label: {
                LabeledContent {
                    Text("\(waiting) 件").foregroundStyle(LL.danger)
                } label: {
                    Label("本人の操作待ち", systemImage: "hand.point.up.left")
                }
            }
        case .watchLag:
            S25UWatchLagRow(text: lag ?? "")
        case .pcOld:
            NavigationLink {
                HomePCView()
            } label: {
                S24RoleLabel(text: "家の PC の LifeLog PC が古いようです（新しくすると使える働きがあります）", role: .act)
            }
        }
    }
}

/// 点検の下: 済んだ操作待ち・機械がしたこと（あるときだけ。前は設定・点検のいちばん上にあった）
struct R1215MachineSection: View {
    var body: some View {
        let book = S26UBook.shared
        let doneWaiting: Bool = book.waitingOpen == 0 && !book.waiting.isEmpty
        if doneWaiting || !book.machine.isEmpty {
            Section {
                if doneWaiting {
                    NavigationLink {
                        S26UWaitingView()
                    } label: {
                        LabeledContent {
                            Text("なし").foregroundStyle(LL.dim)
                        } label: {
                            Label("本人の操作待ち", systemImage: "hand.point.up.left")
                        }
                    }
                }
                if !book.machine.isEmpty {
                    NavigationLink {
                        S26UMachineView()
                    } label: {
                        LabeledContent {
                            Text("\(book.machine.count) 件")
                        } label: {
                            Label("機械がしたこと（戻せる）", systemImage: "gearshape.2")
                        }
                    }
                }
            } header: {
                Text("機械がしたこと")
            }
        }
    }
}

// MARK: - 設定

/// 設定の「よく使う」: 前の「よく変える設定」（端末で数えたスイッチ・録り方の組）と「よく使う設定」（家の PC が数えた画面）を 1 つに。
/// 同じページに固定で出しているスイッチと画面は外す（R1215Settings）
struct R1215FrequentSection: View {
    let simple: Bool

    var body: some View {
        let book = S36ABook.shared
        let top: [S33AWhereEntry] = book.offered ? S36ARules.settingsTop(book.feed?.nav, in: S33AWhere.entries) : []
        S26UQuickSection(limit: 5, pinned: R1215Settings.quickExcluding(simple: simple),
                         screens: R1215Settings.frequentScreens(top), title: "よく使う")
    }
}

/// 探すから開く「よく使う設定」（前の名前「よく変える設定」「よく使う設定」でも探せる）
struct R1215FrequentView: View {
    @AppStorage(S25USimple.key) private var simple = true

    var body: some View {
        LLList {
            R1215FrequentSection(simple: simple)
            S40BatteryFirstSection()
        }
        .navigationTitle("よく使う設定")
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// 設定のいちばん下: くわしい設定（前の「ほかの設定」の中身も入れた）と、引き算の版のスイッチ
struct R1215MoreSection: View {
    @Binding var simple: Bool

    var body: some View {
        Section {
            NavigationLink {
                DetailedSettingsView()
            } label: {
                Label("くわしい設定", systemImage: "slider.horizontal.3")
            }
            Toggle("設定を少なく見せる（引き算の版）", isOn: $simple)
                .onChange(of: simple) { _, on in Tally.add(on ? "s25u.simple.on" : "s25u.simple.off") }
        } footer: {
            Text(footer)
        }
    }

    private var footer: String {
        let rest: String = "Google ドライブ・同期・Apple Watch・文字起こし・話者・言語モデル・音声・ほかのアプリとつなぐ、など。"
        if simple {
            return "くわしい設定には、見た目・知らせ・説明・録り方の組・休日（前の「ほかの設定」）と、" + rest
                + "前の名前でも上の「探す」で出ます。スイッチを切ると前の並びに戻ります。"
        }
        return "くわしい設定には、" + rest + "スイッチをオンにすると、設定・点検・ふり返りを主なものだけにします。"
    }
}

// MARK: - 探すの「スイッチ」

/// 設定の一覧のスイッチを、探す形にした写し
@MainActor
enum R1215SwitchList {
    static func infos() -> [R1215SwitchInfo] {
        S22SettingEntry.all.map { R1215SwitchInfo(id: $0.id, label: $0.label, group: $0.group) }
    }
}

/// 探した結果のスイッチ（その場で切り替えられる。電池と速さに効くものは見込みを出してから）
struct R1215SwitchResultsSection: View {
    @Environment(Pipeline.self) private var pipeline
    let ids: [String]
    @State private var version = 0
    @State private var pending: (id: String, on: Bool)?

    var body: some View {
        let entries: [S22SettingEntry] = S22SettingEntry.all
        Section {
            ForEach(ids, id: \.self) { id in
                row(id, entries: entries)
            }
        } header: {
            Text("スイッチ \(ids.count) 件")
        } footer: {
            Text("全部の一覧・変えた所だけ・初めに戻すは「スイッチの一覧」から（「設定を探す」でも出ます）。")
        }
        .id(version)
        .confirmationDialog(pendingTitle, isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } }),
                            titleVisibility: .visible) {
            Button(pending?.on == true ? "オンにする" : "オフにする") {
                if let pending, let entry = entries.first(where: { $0.id == pending.id }) { apply(entry, pending.on) }
                pending = nil
            }
            Button("やめる", role: .cancel) { pending = nil }
        }
    }

    @ViewBuilder
    private func row(_ id: String, entries: [S22SettingEntry]) -> some View {
        if let entry = entries.first(where: { $0.id == id }) {
            let on: Bool = entry.get(pipeline)
            VStack(alignment: .leading, spacing: 2) {
                Toggle(entry.label, isOn: Binding(get: { on }, set: { ask(entry, $0) }))
                Text(entry.group).font(.caption2).foregroundStyle(LL.dim)
            }
        }
    }

    private var pendingTitle: String {
        guard let pending, let entry = S22SettingEntry.all.first(where: { $0.id == pending.id }) else { return "" }
        return entry.label + "\n" + (S22Rules.switchImpact(entry.id, turningOn: pending.on) ?? "")
    }

    private func ask(_ entry: S22SettingEntry, _ on: Bool) {
        if S22Rules.switchImpact(entry.id, turningOn: on) != nil {
            pending = (entry.id, on)
        } else {
            apply(entry, on)
        }
    }

    private func apply(_ entry: S22SettingEntry, _ on: Bool) {
        entry.set(pipeline, on)
        Tally.add("s22.settings.changed")
        Tally.add(S24Settings.tallyName(entry.id))
        version += 1
    }
}
