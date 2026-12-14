import SwiftUI

/// 設定のいちばん上の「届くのは後でいい（電池優先）」（2026-11-29。s40。決まりは Shared/Audio/S40BatteryFirst.swift）。
/// 押すと、届く速さにしか効かない設定（待機モード・時計から PC に直接送る・小さい区切りはすぐ送る・外出モード・外出中の省電力）を
/// まとめて電池の側に倒す。個々の設定は書き換えないので、切ると元どおり。文字の中身（音質 48kbps・区切り・声の扱い）は変わらない。
struct S40BatteryFirstSection: View {
    @Environment(Pipeline.self) private var pipeline

    var body: some View {
        Section {
            Toggle(S40BatteryFirst.label, isOn: Binding(
                get: { pipeline.batteryFirst },
                set: { pipeline.setBatteryFirst($0) }))
            Text(S40BatteryFirst.note)
                .font(.caption)
                .foregroundStyle(LL.dim)
            // 代わりの録音が裏から始まらなくなることを 1 行で（2026-12-13。s79 の 33-30。S79Rules.swift）
            Text(S79BatteryFirstNote.text)
                .font(.caption)
                .foregroundStyle(LL.dim)
            // 電池優先のまま、危ない時間なので待機させているとき（s79 の 33-15）
            if let line = S79RiskBook.statusLine(batteryFirst: pipeline.batteryFirst) {
                Text(line)
                    .font(.caption)
                    .foregroundStyle(LL.warn)
            }
        }
    }
}
