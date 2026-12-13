import Foundation

/// s79（2026-12-13。追記 33 の時計の分。決まりは Shared/Audio/S79PCHandoff.swift・docs/s79-pc.md）: 時計の中に置く小さな覚え。
/// - 充電中に録った区切りの名前（33-24。2 日で忘れる）
/// - 家の PC がもう持っていたので送らなかった数・小分けで次の見回りに回した回数（33-21。今日の分だけ）
/// - 小分けの数（家の PC の「生きている」の答えで変わる。家の PC の config.json の "watch_batch"。0 で小分けにしない）
enum S79WatchSide {
    private static let lock = NSLock()
    private static let batchedKey = "s79.batchedCounts"

    /// 一度に受け渡しの列へ入れておく数（家の PC から届いていなければ 30・仮）
    static var window: Int {
        UserDefaults.standard.object(forKey: S79PCHandoff.windowKey) as? Int ?? S79PCHandoff.window
    }

    // MARK: - 33-24

    static func noteCharging(_ name: String, now: Date = .now) {
        lock.withLock {
            let defaults = UserDefaults.standard
            let list = defaults.dictionary(forKey: S79PCHandoff.chargeNamesKey) as? [String: Double] ?? [:]
            defaults.set(S79PCHandoff.addingCharge(list, name: name, now: now), forKey: S79PCHandoff.chargeNamesKey)
        }
    }

    static func wasCharging(_ name: String) -> Bool {
        (UserDefaults.standard.dictionary(forKey: S79PCHandoff.chargeNamesKey) as? [String: Double])?[name] != nil
    }

    /// iPhone への受け渡しに添える印（充電中に録った区切りだけ）
    static func withCharge(_ metadata: [String: Any], name: String) -> [String: Any] {
        guard wasCharging(name) else { return metadata }
        var out = metadata
        out[S79PCHandoff.chargeKey] = true
        return out
    }

    // MARK: - 33-21

    static func countHave(_ count: Int, now: Date = .now) { add(S79PCHandoff.haveCountsKey, count, now: now) }

    static func countBatched(now: Date = .now) { add(batchedKey, 1, now: now) }

    private static func add(_ key: String, _ count: Int, now: Date) {
        lock.withLock {
            let defaults = UserDefaults.standard
            let counts = defaults.dictionary(forKey: key) as? [String: Int] ?? [:]
            defaults.set(S79PCHandoff.addingCount(counts, day: HolidayRules.dayKey(now), by: count), forKey: key)
        }
    }

    /// 時計の様子に足す（今日の数。無ければ足さない）
    static func extraState(now: Date) -> [String: Any] {
        let defaults = UserDefaults.standard
        let day = HolidayRules.dayKey(now)
        var out: [String: Any] = [:]
        if let n = (defaults.dictionary(forKey: S79PCHandoff.haveCountsKey) as? [String: Int])?[day], n > 0 { out["pcHave"] = n }
        if let n = (defaults.dictionary(forKey: batchedKey) as? [String: Int])?[day], n > 0 { out["s79Batched"] = n }
        return out
    }
}
