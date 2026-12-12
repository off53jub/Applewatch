import Foundation
import WatchKit

// s74（2026-12-12）の時計の分（下書き・実機で未確認）。決まりは Shared/Audio/S74WatchBattery.swift。docs/s74-watch-battery-points.md。
// - 電池の点: 録音を始めた時・止めた時・録音していない間（1 時間に 1 回ほどの裏の更新と、アプリを開いた時）
// 録音の道・音質・区切りの長さは変えない。

/// 電池の点（時計の中に 48 個まで覚え、iPhone への様子に載せる）
enum S74WatchBatterySide {
    private static let storeKey = "s74.battEvents"
    private static let lock = NSLock()

    static func events() -> [[Double]] {
        lock.withLock { UserDefaults.standard.array(forKey: storeKey) as? [[Double]] ?? [] }
    }

    /// いまの電池の残りを点に残す（画面の糸から）
    @MainActor static func note(_ kind: S74WatchBattery.Kind, now: Date = .now) {
        let device = WKInterfaceDevice.current()
        device.isBatteryMonitoringEnabled = true
        let level = Double(device.batteryLevel)
        guard level >= 0 else { return }
        let charging = device.batteryState == .charging || device.batteryState == .full
        let lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
        lock.withLock {
            let saved = UserDefaults.standard.array(forKey: storeKey) as? [[Double]] ?? []
            UserDefaults.standard.set(S74WatchBattery.adding(saved, time: now, level: level, kind: kind, charging: charging,
                                                             lowPower: lowPower), forKey: storeKey)
        }
    }

    /// 録音していない間の点を、前の点から 1 時間ほどたっていれば残す。残したら true
    @MainActor @discardableResult
    static func idleIfDue(now: Date = .now) -> Bool {
        guard S74WatchBattery.idleDue(events(), now: now) else { return false }
        note(.idle, now: now)
        return true
    }

    /// 1 時間ほど後に、裏の更新を頼む（来るかどうか・いつ来るかは watchOS が決める。文字盤に LifeLog の部品が無いと来ない）
    @MainActor static func scheduleIdle(after: TimeInterval = S74WatchBattery.idleEvery) {
        WKApplication.shared().scheduleBackgroundRefresh(
            withPreferredDate: Date(timeIntervalSinceNow: after),
            userInfo: S74WatchBattery.refreshID as NSString) { _ in }
    }

    /// 裏の更新が来た（LifeLogWatchApp の backgroundTask から）。録音していなければ点を残して iPhone に知らせ、次を頼む。
    /// 次を頼むのは本人が止めているあいだだけ（録音しているつもりのまま終わっていたときは、前からの見張りに任せる）
    @MainActor static func refreshFired() {
        let recorder = WatchRecorder.shared
        guard !recorder.isRecording else { return }
        if idleIfDue() { recorder.s22Sender.s74Publish() }
        if !UserDefaults.standard.bool(forKey: "wasRecording") { scheduleIdle() }
    }

    /// iPhone への様子に足す（WatchSender.deliveryState から。どれも省ける）
    static func extraState() -> [String: Any] {
        var out: [String: Any] = [:]
        let saved = events()
        if !saved.isEmpty { out[S74WatchBattery.eventsKey] = saved }
        return out
    }
}
