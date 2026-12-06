import SwiftUI

// s64（2026-12-06）の画面の部品。規則は S64Rules.swift。

// MARK: - 1. 奥

enum S64Deep {
    /// 目次の行が初めて奥に出た日（id → yyyy-MM-dd）。「ほか」に畳むのは 14 日たってから
    static let seenKey = "s64.deep.firstSeen"

    static var firstSeen: [String: String] {
        (UserDefaults.standard.dictionary(forKey: seenKey) as? [String: String]) ?? [:]
    }

    /// 奥を開いたとき: まだ帳に無い目次の行を今日で足す
    static func noteSeen(now: Date = .now) {
        let before = firstSeen
        // この版より前から使っている端末（帳がまだ空で、数えた日が 14 日以上ある）では、いまある行は前からあった行。
        // 14 日前に見えたことにして、更新したその日から畳めるようにする。新しく入れた端末と、あとから足した行は今日から数える
        let counted = S64Layout.screenSums(Tally.days(S64Layout.window, now: now), today: now).counted
        let stamp = before.isEmpty && counted >= S64Layout.graceDays ? S64Layout.daysBefore(S64Layout.graceDays, from: now) : now
        let after = S64Layout.noteSeen(S33AWhere.entries.map(\.id), in: before, today: stamp)
        if after != before { UserDefaults.standard.set(after, forKey: seenKey) }
    }

    /// いまの奥の並び（数は端末の 30 日）
    static func plan(now: Date = .now) -> S64DeepPlan {
        S64Layout.plan(days: Tally.days(S64Layout.window, now: now), toc: S33AWhere.toc(), firstSeen: firstSeen, today: now)
    }
}

/// よく開くものの、目次の 1 行（押したら s64.deep.top.<id> を数える）
struct S64TopRow: View {
    let entry: S33AWhereEntry

    var body: some View {
        S36AWhereRow(entry: entry)
            .simultaneousGesture(TapGesture().onEnded { Tally.add("s64.deep.top." + entry.id) })
    }
}

/// 目次のいちばん下の「ほか（あまり開いていないもの）」。初めは畳む
struct S64RestSection: View {
    let entries: [S33AWhereEntry]
    @State private var open = false

    var body: some View {
        Section {
            DisclosureGroup(isExpanded: $open) {
                ForEach(entries) { S36AWhereRow(entry: $0) }
            } label: {
                LLRow(title: "ほか（あまり開いていないもの）", value: "\(entries.count)")
            }
            .accessibilityIdentifier("s64.deep.rest")
            .onChange(of: open) { _, now in
                if now { Tally.add("s64.deep.rest.open") }
            }
        } footer: {
            Text("30 日で 2 回以下しか開いていない画面です。消していません。上の「探す」でも出ます。")
        }
    }
}

// MARK: - 2. 今日のふり返りの 1 行

struct S64TodayLookBackRow: View {
    @Environment(Pipeline.self) private var pipeline

    var body: some View {
        Section {
            Button {
                Tally.add("s64.today.lookBack")
                pipeline.openRoute(.tab(.lookBack))
            } label: {
                HStack {
                    LLRow(title: "ふり返り", detail: "数の小さなグラフ・物語・月の 1 枚", symbol: "clock.arrow.circlepath")
                    Image(systemName: "chevron.forward").foregroundStyle(LL.dim)
                }
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("s64.today.lookBack")
        }
    }
}

// MARK: - 3. 設定の中で押したもの

enum S64Settings {
    /// 設定を開いたときの日ごとの数（閉じたときと比べる。画面の出入りからだけ触る）
    nonisolated(unsafe) private static var before: [String: [String: Int]]?

    static func opened(now: Date = .now) {
        before = Tally.days(2, now: now)
    }

    /// 閉じたとき: 開いているあいだに何も押していなければ s64.settings.lookOnly
    static func closed(now: Date = .now) {
        guard let before else { return }
        self.before = nil
        if S64Layout.lookedOnly(before: before, after: Tally.days(2, now: now)) { Tally.add(S64Layout.lookOnlyKey) }
    }
}

extension View {
    /// 設定の段・行を押したら s64.settings.<name> を数える（行き先に countsOpen があるものには付けない）
    func s64SettingsTap(_ name: String) -> some View {
        simultaneousGesture(TapGesture().onEnded { Tally.add("s64.settings." + name) })
    }

    /// 設定の画面ぜんたい（NavigationStack）に付ける。何も押さずに閉じた回数を数える
    func s64SettingsWatch() -> some View {
        onAppear { S64Settings.opened() }
            .onDisappear { S64Settings.closed() }
    }
}
