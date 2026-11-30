import Foundation

/// 録音中の時計の LifeLog を、文字盤の代わりにする決まり（2026-11-30。s43。docs/s43-watch-clock.md）。
///
/// watchOS は、録音しているアプリを「前に出ているアプリ」として扱い、手首を上げるたびに文字盤ではなくそのアプリを出す
/// （Apple の決まり。設定の「文字盤に戻る」より強い）。止める道は録音を止めるしかないので、出てくる画面のほうを
/// ふつうの時計に見える画面（静かな文字盤。本人が 5 つの案から 1 を選んだ）にする。
/// - 録音中は、録音の画面のいちばん上の 1 画面を文字盤にする: 細い大きな時刻・日付・小さな電池。
/// - 手首を上げているあいだだけ秒を出す（本人の希望）。手首を下ろしているあいだ（常時表示）は時刻と日付だけ。
/// - 「録音中」の文字や赤い点は出さない（周りの人に気づかれにくく）。録音の様子は時刻の「:」の色だけで分かる。
/// - 予定は出さない（本人の希望）。
/// - しばらく（2 分）手首を下ろしていたら、次に見たときは録音の画面のいちばん上（文字盤）に戻す。
enum S43WatchClock {
    /// これより長く手首を下ろしていたら、次に見たとき録音の画面のいちばん上へ戻す（仮）
    static let homeAfter: TimeInterval = 120

    /// 文字盤と輪のあいだのすき間。画面の下の角（安全域の外）に輪の頭がのぞかないようにする（11/30 の実機で見えていた）
    static let belowGap: CGFloat = 48

    /// 録音の画面のいちばん上の印（ScrollViewReader で戻すため）
    static let topID = "s43.clock.top"

    /// 「:」の色で見せる録音の様子
    enum Status: String {
        /// 順調（水色）
        case ok
        /// 届いていない分が多い（琥珀）
        case late
        /// 止まっていて、自動で試し直している（赤）
        case stopped
    }

    /// 録音の様子。外出モード・電池優先で、わざと溜めているあいだは「届いていない」にしない（いつも琥珀になってしまうので）
    static func status(stalled: Bool, unsent: Int, lateAt: Int, holding: Bool) -> Status {
        if stalled { return .stopped }
        if !holding, unsent >= lateAt { return .late }
        return .ok
    }

    /// 次に見たとき、録音の画面のいちばん上へ戻すか
    static func goHome(leftAt: Date?, now: Date, recording: Bool) -> Bool {
        guard recording, let leftAt else { return false }
        return now.timeIntervalSince(leftAt) >= homeAfter
    }

    /// 時・分・秒の文字（24 時間。時は 1 桁のまま、分と秒は 2 桁）
    static func parts(_ date: Date, calendar: Calendar = .current) -> (hour: String, minute: String, second: String) {
        let c = calendar.dateComponents([.hour, .minute, .second], from: date)
        return (String(c.hour ?? 0), String(format: "%02d", c.minute ?? 0), String(format: "%02d", c.second ?? 0))
    }

    /// 大きく出す時刻（24 時間。「9:05」「14:30」）
    static func timeText(_ date: Date, calendar: Calendar = .current) -> String {
        let p = parts(date, calendar: calendar)
        return "\(p.hour):\(p.minute)"
    }

    private static let weekdays = ["日", "月", "火", "水", "木", "金", "土"]

    /// 左上に出す日付（「11/30 月」）
    static func dateLine(_ date: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.month, .day, .weekday], from: date)
        let weekday = weekdays[min(max((parts.weekday ?? 1) - 1, 0), weekdays.count - 1)]
        return "\(parts.month ?? 0)/\(parts.day ?? 0) \(weekday)"
    }

    /// 右上に小さく出す電池（「72%」）。読めないとき（-1）は出さない
    static func batteryText(_ level: Float) -> String? {
        guard level >= 0 else { return nil }
        return "\(Int((min(level, 1) * 100).rounded()))%"
    }
}
