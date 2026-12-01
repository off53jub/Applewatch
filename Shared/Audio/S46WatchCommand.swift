import Foundation

/// s46（2026-12-01）iPhone のショートカットから時計の録音をオン・オフする頼み（iPhone と時計の両方で使う決まり）。
/// docs/s46-shortcuts-trim.md。iPhone は transferUserInfo（届かなければ時計が起きたときに届く）で送る。
/// 古い頼みが遅れて届いて、あとから勝手に録音が始まる・止まることがないよう、送った時刻から 10 分を過ぎた頼みは捨てる。
enum S46WatchCommand {
    /// true で「録音をオン」、false で「録音をオフ」
    static let recordKey = "s46.watchRecord"
    /// 送った時刻（1970 年からの秒）
    static let sentAtKey = "s46.watchRecordAt"
    /// これより古い頼みは捨てる（秒）
    static let maxAge: TimeInterval = 600

    static func message(on: Bool, now: Date = .now) -> [String: Any] {
        [recordKey: on, sentAtKey: now.timeIntervalSince1970]
    }

    /// 届いた中身から頼みを読む。頼みが無い・時刻が無い・古い（10 分より前）・未来すぎる（時計のずれを 1 分まで許す）なら nil
    static func decide(_ info: [String: Any], now: Date = .now) -> Bool? {
        guard let on = info[recordKey] as? Bool, let at = info[sentAtKey] as? Double else { return nil }
        let age = now.timeIntervalSince1970 - at
        guard age <= maxAge, age >= -60 else { return nil }
        return on
    }
}
