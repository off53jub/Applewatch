import SwiftUI
import WatchKit

/// 録音中に出す文字盤（2026-11-30。s43「静かな文字盤」→ 2026-12-04。s52「細針」）。
/// 決まりは Shared/Design/S43WatchClock.swift（日付・電池・様子）と Shared/Design/S52WatchHands.swift（針）。
/// 手首を上げるたびに LifeLog が出てきても、ふつうの時計と同じように時刻が読めるようにする。
/// - 手首を上げているあいだ: 日付（左上）・電池（右上・小さく）・細い時針と分針・青い秒針。
/// - 手首を下ろしているあいだ（常時表示）: 日付と時針・分針だけ（秒針と電池は出さない）。
/// - 録音の様子は真ん中の点の色だけ（水色＝順調・琥珀＝届いていない分が多い・赤＝止まっている）。
struct WatchClockFace: View {
    let status: S43WatchClock.Status
    /// 常時表示で暗いあいだ
    @Environment(\.isLuminanceReduced) private var dimmed

    var body: some View {
        if dimmed {
            // 暗いあいだは 1 分ごとに描き直すだけ（秒針を出さない）
            TimelineView(.everyMinute) { context in face(context.date, seconds: false) }
        } else {
            TimelineView(.periodic(from: .now, by: 1)) { context in face(context.date, seconds: true) }
        }
    }

    private var statusColor: Color {
        let color: Color = switch status {
        case .ok: LL.accent
        case .late: LL.warn
        case .stopped: LL.danger
        }
        return dimmed ? color.opacity(0.7) : color
    }

    private func face(_ date: Date, seconds: Bool) -> some View {
        ZStack {
            dial(date, seconds: seconds)
                .padding(4)
            // 丸い文字盤の外（上の角）に日付と電池
            VStack(spacing: 0) {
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
            }
            .padding(.horizontal, 8)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(S43WatchClock.dateLine(date) + " " + S43WatchClock.timeText(date)))
    }

    private func dial(_ date: Date, seconds: Bool) -> some View {
        let a = S52WatchHands.angles(date, seconds: seconds)
        let hands = dimmed ? LL.dim : LL.text
        let ticks = LL.dim.opacity(dimmed ? 0.5 : 0.8)
        let dot = statusColor
        let second = LL.accent
        return Canvas { context, size in
            let radius = min(size.width, size.height) / 2
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            func at(_ angle: Double, _ length: Double) -> CGPoint {
                let p = S52WatchHands.point(angle: angle, length: length * radius)
                return CGPoint(x: center.x + p.x, y: center.y + p.y)
            }
            func line(_ from: CGPoint, _ to: CGPoint, _ color: Color, _ width: CGFloat) {
                var path = Path()
                path.move(to: from)
                path.addLine(to: to)
                context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: width, lineCap: .round))
            }
            // 目盛り（数字は出さない）
            for tick in S52WatchHands.ticks {
                let inner = S52WatchHands.tickOuter - (tick.long ? S52WatchHands.tickLong : S52WatchHands.tickShort)
                line(at(tick.angle, inner), at(tick.angle, S52WatchHands.tickOuter), ticks, tick.long ? 2 : 1)
            }
            // 時針・分針（細く）
            line(center, at(a.hour, S52WatchHands.hourLength), hands, 3)
            line(center, at(a.minute, S52WatchHands.minuteLength), hands, 2)
            // 秒針（青・手首を上げているあいだだけ）
            if seconds {
                line(at(a.second + 180, S52WatchHands.secondTail), at(a.second, S52WatchHands.secondLength), second, 1)
            }
            // 真ん中の点＝録音の様子
            let r: CGFloat = 3.5
            context.fill(Path(ellipseIn: CGRect(x: center.x - r, y: center.y - r, width: r * 2, height: r * 2)),
                         with: .color(dot))
        }
    }
}
