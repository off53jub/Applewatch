import Foundation

/// 録音中の時計の文字盤を「細針」にする決まり（2026-12-04。s52。docs/s43-watch-clock.md の「s52」）。
///
/// 本人が 12/1 の 4 案（縦積み・細針・雑誌風・一日の輪）から「2 細針」を選んだ。
/// - 数字は使わない。細い時針・分針と、青い秒針だけ。目盛りは 12 本の細い線（3・6・9・12 だけ少し長い）。
/// - 手首を上げているあいだだけ秒針を出す（s43 の本人の希望のまま）。手首を下ろしているあいだは時針と分針だけ。
/// - 日付（左上）と小さな電池（右上）は s43 のまま。
/// - 録音の様子は真ん中の点の色だけ（水色＝順調・琥珀＝届いていない分が多い・赤＝止まっている。s43 の「:」の代わり）。
enum S52WatchHands {
    /// 針の角度（度。12 時が 0 で時計回り）
    struct Angles: Equatable {
        var hour: Double
        var minute: Double
        var second: Double
    }

    /// 長さ（文字盤の半径に対する割合）
    static let hourLength = 0.50
    static let minuteLength = 0.80
    static let secondLength = 0.86
    /// 秒針の反対側に少し出す尾
    static let secondTail = 0.14
    /// 目盛り: 外側の位置と長さ（半径に対する割合）
    static let tickOuter = 0.97
    static let tickShort = 0.05
    static let tickLong = 0.10

    /// 針の角度。秒を出さないとき（手首を下ろしているあいだ）は、分針も時針も分の頭で止める（1 分ごとに描き直すだけなので）
    static func angles(_ date: Date, seconds: Bool, calendar: Calendar = .current) -> Angles {
        let c = calendar.dateComponents([.hour, .minute, .second], from: date)
        let h = Double((c.hour ?? 0) % 12)
        let m = Double(c.minute ?? 0)
        let s = seconds ? Double(c.second ?? 0) : 0
        return Angles(hour: (h + m / 60 + s / 3600) * 30, minute: (m + s / 60) * 6, second: s * 6)
    }

    /// 目盛り 12 本: 角度と、長い線か（3・6・9・12）
    static let ticks: [(angle: Double, long: Bool)] = (0..<12).map { (Double($0) * 30, $0 % 3 == 0) }

    /// 角度と長さから、真ん中を原点にした点（上がマイナス）
    static func point(angle: Double, length: Double) -> (x: Double, y: Double) {
        let r = angle * .pi / 180
        return (sin(r) * length, -cos(r) * length)
    }
}
