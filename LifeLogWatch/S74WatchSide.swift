import Foundation
import HealthKit
import SwiftUI
import WatchKit

// s74（2026-12-12）の時計の分（下書き・実機で未確認）。決まりは Shared/Audio/S74WatchBattery.swift。docs/s74-watch-battery-points.md・docs/s74-watch-sleep-stop.md。
// - 電池の点: 録音を始めた時・止めた時・録音していない間（1 時間に 1 回ほどの裏の更新と、アプリを開いた時）
// - 朝に戻す道の試し: iPhone に起こされたら短いワークアウト（橋）を始め、録音を始められるかを試して記録する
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
        let trial = S74WakeTrial.log()
        if !trial.isEmpty { out[S74Wake.trialKey] = trial }
        return out
    }
}

/// iPhone が `HKHealthStore.startWatchApp(with:)` で時計を起こしたときの受け口
final class S74AppDelegate: NSObject, WKApplicationDelegate {
    func handle(_ workoutConfiguration: HKWorkoutConfiguration) {
        Task { @MainActor in await S74WakeBridge.shared.woken(workoutConfiguration) }
    }
}

/// 試しの用意と記録（どの糸からでも読む）
enum S74WakeTrial {
    private static let armedKey = "s74.armed"
    private static let logKey = "s74.trialLog"

    /// 試しの用意がオンか（iPhone から届く。初めはオフ）
    static var armed: Bool { UserDefaults.standard.bool(forKey: armedKey) }
    /// 試しの記録
    static func log() -> [String] { UserDefaults.standard.stringArray(forKey: logKey) ?? [] }

    /// iPhone からの「試しの用意」（WatchSender の didReceiveUserInfo から）
    static func received(_ info: [String: Any]) {
        guard let on = info[S74Wake.armKey] as? Bool else { return }
        UserDefaults.standard.set(on, forKey: armedKey)
        // LifeLog が前に出ているときに届いたら、その場でヘルスケアの許可を聞く（裏のときは、次に開いたときに聞く）
        guard on else { return }
        Task { @MainActor in
            guard WKApplication.shared().applicationState == .active else { return }
            await S74WakeBridge.shared.prepareIfArmed()
        }
    }

    static func note(_ code: String, _ detail: String = "", now: Date = .now) {
        UserDefaults.standard.set(S74Wake.adding(log(), S74Wake.entry(code, detail, now: now)), forKey: logKey)
    }
}

/// 朝に戻す道の試し（短いワークアウトを橋にして、録音を始められるかを見る）。
/// 試しの用意（iPhone の設定のスイッチ。初めはオフ）がオンのときだけ動く
@MainActor
final class S74WakeBridge: NSObject {
    static let shared = S74WakeBridge()

    private let store = HKHealthStore()
    private var session: HKWorkoutSession?
    private var running = false
    private var began: Date?
    private var watcher: Task<Void, Never>?

    private func note(_ code: String, _ detail: String = "") { S74WakeTrial.note(code, detail) }

    private func publish() { WatchRecorder.shared.s22Sender.s74Publish() }

    /// ヘルスケアの「ワークアウト」の許可の様子（画面に出す）
    var authText: String {
        guard HKHealthStore.isHealthDataAvailable() else { return "使えません" }
        switch store.authorizationStatus(for: HKObjectType.workoutType()) {
        case .sharingAuthorized: return "あり"
        case .sharingDenied: return "なし（断った）"
        default: return "まだ聞いていない"
        }
    }

    /// 用意: 前に出ているときに、ヘルスケアの「ワークアウト」の許可を聞く（試しの用意がオンで、まだ聞いていないときだけ）
    func prepareIfArmed() async {
        guard S74WakeTrial.armed, HKHealthStore.isHealthDataAvailable() else { return }
        let type = HKObjectType.workoutType()
        guard store.authorizationStatus(for: type) == .notDetermined else { return }
        try? await store.requestAuthorization(toShare: [type], read: [])
    }

    /// iPhone に起こされた。録音していなければ、橋を始めて録音を始めてみる
    func woken(_ configuration: HKWorkoutConfiguration) async {
        let recorder = WatchRecorder.shared
        let state = WKApplication.shared().applicationState
        note("woke", state == .active ? "active" : state == .inactive ? "inactive" : "background")
        guard S74WakeTrial.armed else {
            note("skip", "unarmed")
            publish()
            return
        }
        guard !recorder.isRecording else {
            note("skip", "recording")
            publish()
            return
        }
        let type = HKObjectType.workoutType()
        let authorized: Bool = HKHealthStore.isHealthDataAvailable() && store.authorizationStatus(for: type) == .sharingAuthorized
        note("auth", authorized ? "ok" : "none")
        var bridged = false
        if authorized, session == nil {
            do {
                let next = try HKWorkoutSession(healthStore: store, configuration: configuration)
                next.delegate = self
                next.startActivity(with: .now)
                session = next
                began = .now
                bridged = true
                // 橋が動き出すのを少し待つ（動き出さなくても先へ進む）
                var waited = 0.0
                while !running, waited < S74Wake.runningWait {
                    try? await Task.sleep(for: .milliseconds(250))
                    waited += 0.25
                }
                note("bridge", running ? "ok" : "slow")
            } catch {
                note("bridge", "fail:" + String(error.localizedDescription.prefix(60)))
            }
        }
        // 道 1: その場で録音を始めてみる
        let started = await recorder.startFromBridge()
        note("bg", started ? "ok" : "ng:" + String(recorder.message.prefix(60)))
        if started {
            end()
            publish()
            return
        }
        guard bridged else {
            // 橋が無い（許可がない・始められなかった）: 今ある知らせ（道 3）
            note("giveup", "nobridge")
            recorder.bridgeGaveUp()
            publish()
            return
        }
        // 道 2: 橋のあいだに手首を上げると LifeLog が前に出て、前からの resumeIfWanted が録音を始める。始まったら橋を終える。
        // 時間切れなら橋を終えて、今ある知らせ（道 3）
        watcher?.cancel()
        watcher = Task { @MainActor [weak self] in
            let from = Date.now
            while !Task.isCancelled, Date.now.timeIntervalSince(from) < S74Wake.bridgeLimit {
                try? await Task.sleep(for: .seconds(1))
                guard let self, self.session != nil else { return }
                if recorder.isRecording {
                    self.note("fg", "ok:\(Int(Date.now.timeIntervalSince(from)))")
                    self.end()
                    self.publish()
                    return
                }
            }
            guard let self, !Task.isCancelled, self.session != nil else { return }
            self.note("giveup", "timeout")
            self.end()
            recorder.bridgeGaveUp()
            self.publish()
        }
    }

    /// 橋を終える（こちらから）
    private func end() {
        guard let current = session else { return }
        session = nil
        running = false
        current.end()
        if let began { note("end", "\(Int(Date.now.timeIntervalSince(began)))") }
        began = nil
    }

    /// 橋が動き出した・思いがけず終わった
    fileprivate func changed(running now: Bool, ended: Bool) {
        if now { running = true }
        guard ended, session != nil else { return }
        // こちらから終えたとき（end）は先に session を消しているので、残っていれば思いがけず切れた
        session = nil
        running = false
        if let began { note("end", "\(Int(Date.now.timeIntervalSince(began)))") }
        began = nil
        watcher?.cancel()
        watcher = nil
        note("giveup", "bridgeEnded")
        WatchRecorder.shared.bridgeGaveUp()
        publish()
    }
}

extension S74WakeBridge: HKWorkoutSessionDelegate {
    nonisolated func workoutSession(_ workoutSession: HKWorkoutSession, didChangeTo toState: HKWorkoutSessionState,
                                    from fromState: HKWorkoutSessionState, date: Date) {
        let running = toState == .running
        let ended = toState == .ended || toState == .stopped
        guard running || ended else { return }
        Task { @MainActor in self.changed(running: running, ended: ended) }
    }

    nonisolated func workoutSession(_ workoutSession: HKWorkoutSession, didFailWithError error: Error) {
        Task { @MainActor in self.changed(running: false, ended: true) }
    }
}

/// 時計の「様子」の画面の下に出す 1 かたまり（試しの用意がオンのときだけ出る）
struct S74TrialRow: View {
    var body: some View {
        if S74WakeTrial.armed {
            VStack(alignment: .leading, spacing: 4) {
                Divider()
                Text("朝に戻す試し（用意ができています）").font(.caption2).foregroundStyle(LL.dim)
                Text("ヘルスケアの許可: " + S74WakeBridge.shared.authText).font(.caption2)
                if let line = S74Wake.summary(S74WakeTrial.log()) {
                    Text("前の試し: " + line).font(.caption2)
                }
            }
        }
    }
}
