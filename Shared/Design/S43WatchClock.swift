import Foundation

/// 録音中の時計の LifeLog を、文字盤の代わりにする決まり（2026-11-30。s43。docs/s43-watch-clock.md）。
///
/// watchOS は、録音しているアプリを「前に出ているアプリ」として扱い、手首を上げるたびに文字盤ではなくそのアプリを出す
/// （Apple の決まり。設定の「文字盤に戻る」より強い）。止める道は録音を止めるしかないので、出てくる画面のほうを
/// 時刻が大きく読める画面にする。
/// - 録音中は、録音の画面のいちばん上に大きな時刻と日付を出す。
/// - 常時表示で暗いあいだ（手首を下ろしている）は、時刻だけを出す（輪や押すところを出さない）。
/// - しばらく（2 分）手首を下ろしていたら、次に見たときは録音の画面のいちばん上（時刻）に戻す。
///   ほかの画面を開いたまま下ろしても、次に見たときに時刻が出る。
enum S43WatchClock {
    /// これより長く手首を下ろしていたら、次に見たとき録音の画面のいちばん上へ戻す（仮）
    static let homeAfter: TimeInterval = 120

    /// 録音の画面のいちばん上の印（ScrollViewReader で戻すため）
    static let topID = "s43.clock.top"

    /// 次に見たとき、録音の画面のいちばん上へ戻すか
    static func goHome(leftAt: Date?, now: Date, recording: Bool) -> Bool {
        guard recording, let leftAt else { return false }
        return now.timeIntervalSince(leftAt) >= homeAfter
    }

    /// 大きく出す時刻（24 時間。「9:05」「14:30」）
    static func timeText(_ date: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.hour, .minute], from: date)
        return String(format: "%d:%02d", parts.hour ?? 0, parts.minute ?? 0)
    }

    private static let weekdays = ["日", "月", "火", "水", "木", "金", "土"]

    /// 時刻の下に出す日付（「11/30(日)」）
    static func dateLine(_ date: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.month, .day, .weekday], from: date)
        let weekday = weekdays[min(max((parts.weekday ?? 1) - 1, 0), weekdays.count - 1)]
        return "\(parts.month ?? 0)/\(parts.day ?? 0)(\(weekday))"
    }
}
