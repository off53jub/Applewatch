import SwiftUI

// s79（2026-12-13）設定の画面に足す分。決まりは S79Rules.swift、動きは S79Book.swift。docs/s79-app.md。

/// 知らせの履歴の画面の 1 節（33-1・33-2・33-3・33-5・33-6）。ほかの s79 の設定は「設定を探す」の一覧から
struct S79NoticeSection: View {
    @AppStorage(S79Settings.autoQuietKey) private var autoQuiet = S79Settings.defaultOn(S79Settings.autoQuietKey)
    @AppStorage(S79Settings.morningOneKey) private var morningOne = S79Settings.defaultOn(S79Settings.morningOneKey)
    @AppStorage(S79Settings.askInAppKey) private var askInApp = S79Settings.defaultOn(S79Settings.askInAppKey)
    @AppStorage(S79Settings.gapKindsKey) private var gapKinds = S79Settings.defaultOn(S79Settings.gapKindsKey)
    @AppStorage(S79Settings.watchBatteryNoticeKey) private var watchBattery = S79Settings.defaultOn(S79Settings.watchBatteryNoticeKey)
    /// 機械が便りへ下げた種類（戻すと、ここから消える）
    @State private var demoted: [String] = []

    var body: some View {
        Section {
            Toggle(isOn: $autoQuiet) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("開かれない知らせは機械が便りへ下げる")
                    Text("\(S79AutoQuiet.days) 日で \(S79AutoQuiet.minShown) 通以上出て、開いたのが \(S79AutoQuiet.maxOpened) 通以下の種類（仮）を、朝の便りの 1 行に下げます。録音が止まった・期限・急ぎは下げません。")
                        .font(.caption).foregroundStyle(LL.dim)
                }
            }
            .accessibilityIdentifier("s79.autoQuiet")
            .onAppear { demoted = S79AutoQuietBook.demoted.sorted() }
            ForEach(demoted, id: \.self) { kind in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(NoticeHistoryRules.kindLabel(kind))
                        Text("機械が便りへ下げました").font(.caption).foregroundStyle(LL.dim)
                    }
                    Spacer()
                    Button("戻す") {
                        S79AutoQuietBook.restore(kind)
                        demoted = S79AutoQuietBook.demoted.sorted()
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel("\(NoticeHistoryRules.kindLabel(kind))を、すぐ出す知らせに戻す")
                }
            }
            Toggle(isOn: $morningOne) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("朝の便りを「昨日と今日」に混ぜて 1 通に")
                    Text("朝のまとめの題に件数、文の終わりに題を足し、朝の便りの 1 通は出しません。朝のまとめが出ない日は、前のとおり朝の便りが出ます。")
                        .font(.caption).foregroundStyle(LL.dim)
                }
            }
            .onChange(of: morningOne) {
                Task { await S23Book.pipeline?.scheduleMorningBriefNotice() }
            }
            Toggle(isOn: $askInApp) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("問いは知らせで出さず、アプリの中の 1 問に")
                    Text("何人でしたか・自分を知る問いなどは知らせにせず、アプリを開いたときの 1 問と「答えそびれた質問」に出します。")
                        .font(.caption).foregroundStyle(LL.dim)
                }
            }
            Toggle(isOn: $gapKinds) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("「時計の録音が届いていません」は、録れていないらしいときだけすぐ知らせる")
                    Text("時計があとでまとめて送るあいだは \(Int(S79WatchGap.holdingWait / 60)) 分（仮）、アプリの入れ替えのあとは \(Int(S79WatchGap.swappingWait / 60)) 分（仮）、時計から何も届かないときだけ知らせます。")
                        .font(.caption).foregroundStyle(LL.dim)
                }
            }
            Toggle(isOn: $watchBattery) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("「時計の電池が切れそう」を知らせる")
                    Text("初めはオフです（出しても開かれていなかったため）。時計の文字盤の表示と、20% 未満の守りは変わりません。")
                        .font(.caption).foregroundStyle(LL.dim)
                }
            }
        } header: {
            LLHeader(title: "知らせを減らす", symbol: "bell.slash")
        }
    }
}
