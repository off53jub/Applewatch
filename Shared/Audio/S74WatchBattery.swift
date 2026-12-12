import Foundation

/// s74（2026-12-12）時計の電池の点を、録音していない時にも残す（下書き）。docs/s74-watch-battery-points.md。
///
/// 前からの 1 時間ごとの見本（watchBatteryAt）は、区切り・休みの知らせのたびに足すので、録音中にしか残らない。
/// それは変えずに、別の並び（時計の様子の `s74BattEv` → 家の PC の `watchBatteryEv`）へ、
/// 録音を始めた時・止めた時・録音していない間の点を残す。前からの並びを読む所（減りの計算・切れる時刻の見込み）には混ぜない。
///
/// 1 つの点: `[時刻(1970 からの秒), 電池 0〜1, 種類, 充電中なら 1, 低電力モードなら 1]`
/// 種類: 1 録音を始めた・2 録音を止めた・3 録音していない間（裏の更新・アプリを開いた時）
enum S74WatchBattery {
    /// 時計 → iPhone の様子の名前
    static let eventsKey = "s74BattEv"
    /// iPhone → 家の PC の様子（watchDetail）の名前
    static let detailKey = "watchBatteryEv"
    /// 時計の裏の更新（WKApplicationRefreshBackgroundTask）の名前
    static let refreshID = "s74.idleBattery"

    enum Kind: Double {
        case started = 1
        case stopped = 2
        case idle = 3
    }

    /// 残す数（前からの見本と同じ 48 個）
    static let limit = 48
    /// 録音していない間の点の間（1 時間。仮）
    static let idleEvery: TimeInterval = 3600
    /// 裏の更新は頼んだ時刻より少し前後するので、これだけ早くても足す
    static let idleSlack: TimeInterval = 120

    /// 点を足して、古いものを捨てる
    static func adding(_ events: [[Double]], time: Date, level: Double, kind: Kind, charging: Bool, lowPower: Bool,
                       limit: Int = limit) -> [[Double]] {
        var out = events.filter { $0.count >= 3 }
        out.append([time.timeIntervalSince1970.rounded(), (level * 100).rounded() / 100, kind.rawValue,
                    charging ? 1 : 0, lowPower ? 1 : 0])
        return Array(out.suffix(max(0, limit)))
    }

    /// 録音していない間の点を足すか（最後の点から 1 時間ほどたった。点がまだ無ければ足す）
    static func idleDue(_ events: [[Double]], now: Date, every: TimeInterval = idleEvery, slack: TimeInterval = idleSlack) -> Bool {
        guard let last = events.last?.first else { return true }
        return now.timeIntervalSince1970 - last >= every - slack
    }

    /// 録音していなかった間の、1 時間あたりの電池の減り（%）。
    /// 「止めた・録音していない間」の点から「始めた・録音していない間」の点までの区間だけを数える
    /// （3 時間以内・どちらも充電中でない・残りが増えていない）。合わせて 1 時間に満たなければ nil
    static func idleDrainPerHour(_ events: [[Double]]) -> Double? {
        var drop = 0.0, hours = 0.0
        let sorted = events.filter { $0.count >= 4 }.sorted { $0[0] < $1[0] }
        for (a, b) in zip(sorted, sorted.dropFirst()) {
            let span = (b[0] - a[0]) / 3600
            let fromIdle = a[2] == Kind.stopped.rawValue || a[2] == Kind.idle.rawValue
            let toIdle = b[2] == Kind.started.rawValue || b[2] == Kind.idle.rawValue
            guard span > 0, span <= 3, fromIdle, toIdle, a[3] < 0.5, b[3] < 0.5, b[1] <= a[1] else { continue }
            drop += (a[1] - b[1]) * 100
            hours += span
        }
        guard hours >= 1 else { return nil }
        return (drop / hours * 10).rounded() / 10
    }

    /// iPhone が家の PC に渡す時計の様子（PCDiag の watchDetail）に、s74 の分を写す（無ければ足さない）
    static func phoneDetail(_ context: [String: Any]) -> [String: Any] {
        var out: [String: Any] = [:]
        let events = (context[eventsKey] as? [[Double]])
            ?? (context[eventsKey] as? [[NSNumber]])?.map { $0.map(\.doubleValue) }
        if let events, !events.isEmpty { out[detailKey] = events }
        return out
    }
}
