import SwiftUI

/// 録音中に出す大きな時刻（2026-11-30。s43。決まりは Shared/Design/S43WatchClock.swift）。
/// 手首を上げるたびに LifeLog が出てきても、文字盤と同じように時刻がすぐ読めるようにする。
struct WatchClockFace: View {
    let recording: Bool
    /// 常時表示で暗いあいだは、明るさを落とす
    @Environment(\.isLuminanceReduced) private var dimmed

    var body: some View {
        TimelineView(.everyMinute) { context in
            VStack(spacing: 0) {
                Text(S43WatchClock.timeText(context.date))
                    .font(.system(size: 54, weight: .semibold, design: .rounded))
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.6)
                    .foregroundStyle(dimmed ? LL.dim : LL.text)
                HStack(spacing: 4) {
                    Text(S43WatchClock.dateLine(context.date))
                    if recording {
                        Circle()
                            .fill(LL.danger.opacity(dimmed ? 0.6 : 1))
                            .frame(width: 6, height: 6)
                        Text("録音中")
                    }
                }
                .font(.caption2)
                .foregroundStyle(LL.dim)
            }
            .frame(maxWidth: .infinity)
            .accessibilityElement(children: .combine)
        }
    }
}
