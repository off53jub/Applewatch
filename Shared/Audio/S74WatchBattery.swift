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
        if let trial = context[S74Wake.trialKey] as? [String], !trial.isEmpty { out[S74Wake.trialDetailKey] = trial }
        return out
    }
}

/// s74（2026-12-12）止まっている時計の録音を、iPhone から起こして戻す道の試し（下書き）。docs/s74-watch-sleep-stop.md。
///
/// iPhone が `HKHealthStore.startWatchApp(with:)` で時計の LifeLog を起こす → 時計は短いワークアウト（橋）を始め、
/// 1) その場で録音を始めてみる。2) だめなら、橋のあいだに手首を上げると LifeLog が前に出るので、そこで始まるのを待つ。
/// 3) どちらもだめなら、今ある知らせ（LifeLog を開くと録音を始めます）。
/// 試しの用意（iPhone の設定のスイッチ。初めはオフ）がオンのときだけ動く。本番の録音の道は変えない。
///
/// 試しの記録は 1 行ずつ `"時刻(秒)|名前|中身"`:
/// woke（起きた。中身は active・inactive・background）/ skip（何もしなかった理由）/ auth（ヘルスケアの許可 ok・none）/
/// bridge（橋 ok・slow・fail:…）/ bg（その場で録音 ok・ng:…）/ fg（前に出て録音 ok:秒）/ end（橋の長さ・秒）/ giveup（あきらめた理由）
enum S74Wake {
    /// 時計 → iPhone の様子の名前（試しの記録）
    static let trialKey = "s74Trial"
    /// iPhone → 家の PC の様子の名前
    static let trialDetailKey = "watchS74Trial"
    /// iPhone → 時計: 試しの用意（true で用意・false でやめる）
    static let armKey = "s74.arm"
    /// 橋のワークアウトを続ける長さの上限（秒。仮。試しは 3 分）
    static let bridgeLimit: TimeInterval = 180
    /// 橋が動き出すのを待つ長さ（秒。仮）
    static let runningWait: TimeInterval = 3
    /// 残す行の数
    static let logLimit = 24

    typealias Entry = (at: Double, code: String, detail: String)

    static func entry(_ code: String, _ detail: String, now: Date) -> String {
        "\(Int(now.timeIntervalSince1970))|\(code)|\(detail)"
    }

    static func adding(_ log: [String], _ entry: String, limit: Int = logLimit) -> [String] {
        Array((log + [entry]).suffix(max(0, limit)))
    }

    static func parse(_ entry: String) -> Entry? {
        let parts = entry.split(separator: "|", maxSplits: 2, omittingEmptySubsequences: false)
        guard parts.count >= 2, let at = Double(parts[0]) else { return nil }
        return (at, String(parts[1]), parts.count > 2 ? String(parts[2]) : "")
    }

    /// 最後の試し（最後の woke から後ろ）
    static func lastTrial(_ log: [String]) -> [Entry] {
        let entries = log.compactMap(parse)
        guard let start = entries.lastIndex(where: { $0.code == "woke" }) else { return [] }
        return Array(entries[start...])
    }

    /// 最後の試しの結果: "bg"（その場で始められた＝道 1）・"fg"（手首を上げて始まった＝道 2）・
    /// "none"（どちらもだめ＝道 3 の知らせ）・"skip"（何もしなかった）・"running"（まだ途中）。試しが無ければ nil
    static func outcome(_ log: [String]) -> String? {
        let trial = lastTrial(log)
        guard !trial.isEmpty else { return nil }
        if trial.contains(where: { $0.code == "bg" && $0.detail == "ok" }) { return "bg" }
        if trial.contains(where: { $0.code == "fg" && $0.detail.hasPrefix("ok") }) { return "fg" }
        if trial.contains(where: { $0.code == "giveup" }) { return "none" }
        if trial.contains(where: { $0.code == "skip" }) { return "skip" }
        return "running"
    }

    /// 最後の試しを 1 行の文にする（時刻は付けない。試しが無ければ nil）
    static func summary(_ log: [String]) -> String? {
        let trial = lastTrial(log)
        guard !trial.isEmpty else { return nil }
        var parts: [String] = []
        for step in trial {
            switch step.code {
            case "woke":
                let how = step.detail == "active" ? "前に出ていた" : step.detail == "inactive" ? "暗い画面" : "裏"
                parts.append("起きた（" + how + "）")
            case "skip":
                parts.append(step.detail == "recording" ? "もう録音中だったので何もしない" : "試しの用意がオフなので何もしない")
            case "auth":
                if step.detail != "ok" { parts.append("ヘルスケアの許可がない") }
            case "bridge":
                parts.append(step.detail.hasPrefix("fail") ? "橋 ×" : "橋 ○")
            case "bg":
                parts.append(step.detail == "ok" ? "その場で録音 ○" : "その場で録音 ×")
            case "fg":
                let seconds = step.detail.split(separator: ":").dropFirst().first.map { String($0) } ?? "?"
                parts.append("手首を上げて録音 ○（" + seconds + " 秒後）")
            case "end":
                parts.append("橋は " + step.detail + " 秒")
            case "giveup":
                parts.append(step.detail == "timeout" ? "時間切れ（知らせを出した）" : "橋が無いので知らせを出した")
            default:
                break
            }
        }
        return parts.joined(separator: " → ")
    }

    /// 最後の試しの時刻（1970 からの秒）
    static func lastTrialAt(_ log: [String]) -> Double? { lastTrial(log).first?.at }
}
