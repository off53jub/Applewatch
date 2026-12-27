import Foundation

/// s84（2026-12-27）: 家では iPad、外では時計。家の iPad が録れているあいだ、時計は書くのを休む。
///
/// 時計には「休め」ではなく「この時刻まで休む」を送る。iPhone が裏で眠る・iPad が止まる・通信が切れるなど、
/// 延長が届かなくなったら、時計は自分で書き始める（家の録音がまるごと抜けないように）。
/// マイクは握ったまま（SilenceGate.held と同じ）なので、録音を始め直す必要が無い。
enum S84HomeRest {
    /// iPhone → 時計の設定の名前（1970 年からの秒。0 か過ぎた時刻なら休まない）
    static let contextKey = "homeRestUntil"
    /// 時計だけが書く置き場（iPhone では使わない）
    static let watchKey = "s84.watch.restUntil"
    /// 1 回に頼む長さ（仮）と、残りがこれを切ったら延ばす長さ（仮）
    static let span: TimeInterval = 30 * 60
    static let renewBelow: TimeInterval = 15 * 60
    /// 時計が信じる長さの上限（おかしな時刻で長く休まないように。仮）
    static let maxAhead: TimeInterval = 45 * 60

    /// この時刻まで休む、と言われているとき、いま休むか
    static func resting(until: Double, now: Double) -> Bool {
        let left = until - now
        return left > 0 && left <= maxAhead
    }

    /// 時計: いま休んでいるか（録音の裏の糸から読む）
    static var watchResting: Bool {
        let until = UserDefaults.standard.double(forKey: watchKey)
        return until > 0 && resting(until: until, now: Date().timeIntervalSince1970)
    }

    /// 時計: iPhone からの設定を写す（古い iPhone は送ってこない＝何もしない）
    static func readSettings(_ context: [String: Any], defaults: UserDefaults = .standard) {
        if let until = context[contextKey] as? Double { defaults.set(until, forKey: watchKey) }
    }

    /// iPhone: 次に送る期限。休ませないなら 0、まだ十分残っていれば今のまま（時計を何度も起こさないため）
    static func nextUntil(current: Double, rest: Bool, now: Double) -> Double {
        guard rest else { return 0 }
        let left = current - now
        return left >= renewBelow && left <= maxAhead ? current : now + span
    }
}
