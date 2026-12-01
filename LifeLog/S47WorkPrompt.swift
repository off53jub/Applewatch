import SwiftUI

/// s47（2026-12-01）職場の Claude への頼み方（置く文・毎日の 1 語・その日の貼る文）の置き場所。
/// 本人の頼み: 一回だけの設定は仕事の画面のいちばん上に置かず、今どう見えているかを先に見たい。
/// 中身は前と同じ部品（S36APromptSection・S34APromptSection）。設定の「仕事の画面」から押して開く。docs/s47-work-top.md
struct S47WorkPromptScreen: View {
    var body: some View {
        LLList {
            S36APromptSection()
            S34APromptSection()
            if !S36ABook.shared.hasPromptPlace && !S34ABook.shared.usesFeedPrompt(day: ReviewRules.dayKey(.now)) {
                Section {
                    LLEmpty(title: "家の PC からまだ届いていません", symbol: "tray",
                            detail: "届くまでは、仕事のまとめを取り込む画面（＋）の「職場の Claude への頼み方をコピー」を使ってください。")
                }
            }
        }
        .navigationTitle("職場の Claude への頼み方")
        .navigationBarTitleDisplayMode(.inline)
    }
}
