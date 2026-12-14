import Foundation

/// s79（2026-12-13）の 33-12: 時計のアプリが終わっていたら、iPhone から時計のアプリを起こして録音に戻す（iPhone と時計の両方で使う決まり）。
///
/// わけ: 2026-12-12 に、時計の LifeLog が終わって（exit）377 分録れていなかった。iPhone の代わりの録音は、裏からは始められなかった。
/// - iPhone: `HKHealthStore.startWatchApp(with:)` で時計のアプリを起こす（LifeLog/S79Book.swift）。
/// - 時計: 起こされたら（`WKApplicationDelegate.handle(_:)`）、録音しているつもりだったときだけ録音を始め直す（LifeLogWatch/S79WatchWakeSide.swift）。
/// 仮説が 2 つ重なっている（起こせるか・起こされた時計が裏から録音を始められるか）ので、設定は初めはオフ。
/// 実機で試す手順は docs/s79-app.md。数はどれも仮。
enum S79WatchWake {
    /// iPhone の設定（初めはオフ）
    static let onKey = "s79.wakeWatch"
    /// 録音の始め方の印（時計の s77 の記録に残る）
    static let way = "wake"
    /// 起こされた時計が、ワークアウト扱いを続ける長さ（秒・仮）。録音が始まれば、あとは録音が時計を起こしておく（仮説）
    static let holdSeconds: Double = 60
    /// 次に起こすまでの間（仮）
    static let minGap: TimeInterval = 10 * 60
    /// 1 日の上限（仮）
    static let dailyCap = 6
    /// 時計の便りがこれだけ無ければ、終わっているかもしれないとみなす（仮）
    static let quietAfter: TimeInterval = 10 * 60

    /// iPhone が時計のアプリを起こしてよいか。
    /// wanted は時計が最後に言ってきた「録音しているつもり」、recording は「録音している」、lastSeen は最後に便りが来た時刻。
    /// - 時計が「つもりなのに録音していない」と言っている、または、録音しているつもりのまま便りが quiet のあいだ無いとき
    /// - 録音を休む場所にいるとき・前に起こしてから minGap たっていないとき・今日もう dailyCap 回起こしたときは起こさない
    static func shouldWake(on: Bool, paired: Bool, held: Bool, wanted: Bool?, recording: Bool?, lastSeen: Date?,
                           lastAsked: Date?, askedToday: Int, now: Date, quiet: TimeInterval = quietAfter) -> Bool {
        guard on, paired, !held, askedToday < dailyCap else { return false }
        if let lastAsked, now.timeIntervalSince(lastAsked) < minGap { return false }
        let meant = wanted ?? recording ?? false
        guard meant else { return false }
        if wanted == true, recording == false { return true }
        guard let lastSeen else { return false }
        return now.timeIntervalSince(lastSeen) >= quiet
    }

    /// 起こしたあと、時計が録音に戻ったか（起こしてから within のうちに「録音している」と言ってきた）
    static func recovered(askedAt: Date?, recording: Bool, at: Date, within: TimeInterval = 5 * 60) -> Bool {
        guard recording, let askedAt else { return false }
        let waited = at.timeIntervalSince(askedAt)
        return waited >= 0 && waited <= within
    }
}
