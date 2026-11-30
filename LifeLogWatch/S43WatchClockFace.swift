import SwiftUI
import WatchKit

/// 録音中に出す「静かな文字盤」（2026-11-30。s43。決まりは Shared/Design/S43WatchClock.swift）。
/// 手首を上げるたびに LifeLog が出てきても、ふつうの時計と同じように時刻が読めるようにする。
/// - 手首を上げているあいだ: 日付（左上）・電池（右上・小さく）・細い大きな時刻と小さな秒。
/// - 手首を下ろしているあいだ（常時表示）: 日付と時刻だけ（秒と電池は出さない）。
/// - 録音の様子は「:」の色だけ（水色＝順調・琥珀＝届いていない分が多い・赤＝止まっている）。
struct WatchClockFace: View {
    let status: S43WatchClock.Status
    /// 常時表示で暗いあいだ
    @Environment(\.isLuminanceReduced) private var dimmed

    var body: some View {
        if dimmed {
            // 暗いあいだは 1 分ごとに描き直すだけ（秒を出さない）
            TimelineView(.everyMinute) { context in face(context.date, seconds: false) }
        } else {
            TimelineView(.periodic(from: .now, by: 1)) { context in face(context.date, seconds: true) }
        }
    }

    private var colonColor: Color {
        let color: Color = switch status {
        case .ok: LL.accent
        case .late: LL.warn
        case .stopped: LL.danger
        }
        return dimmed ? color.opacity(0.7) : color
    }

    private func face(_ date: Date, seconds: Bool) -> some View {
        let p = S43WatchClock.parts(date)
        let digits = dimmed ? LL.dim : LL.text
        return VStack(spacing: 0) {
            HStack {
                Text(S43WatchClock.dateLine(date))
                Spacer(minLength: 4)
                if seconds, let battery = S43WatchClock.batteryText(WKInterfaceDevice.current().batteryLevel) {
                    Text(battery)
                }
            }
            .font(.footnote)
            .foregroundStyle(LL.dim)
            Spacer(minLength: 0)
            HStack(alignment: .lastTextBaseline, spacing: 2) {
                HStack(spacing: 0) {
                    Text(p.hour)
                    Text(":").foregroundStyle(colonColor)
                    Text(p.minute)
                }
                .font(.system(size: 54, weight: .thin))
                .foregroundStyle(digits)
                if seconds {
                    Text(p.second)
                        .font(.system(size: 18, weight: .light))
                        .foregroundStyle(LL.dim)
                }
            }
            .monospacedDigit()
            .lineLimit(1)
            .minimumScaleFactor(0.5)
            // 秒が画面の端にあふれていた（11/30 の実機。64pt）。54pt にして、はみ出しそうなら縮める
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 8)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(S43WatchClock.dateLine(date) + " " + S43WatchClock.timeText(date)))
    }
}
