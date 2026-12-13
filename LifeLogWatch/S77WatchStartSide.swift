import Foundation
import WatchKit

// s77（2026-12-13）の時計の分（下書き・実機で未確認）。決まりは Shared/Audio/S77WatchStart.swift。
// 「録音を始める」の試みごとに、道・結果・失敗の番号・前に出ていたかを時計の中に残し、iPhone への様子に載せる。
// 中身の音・文字は残さない。知らせ・問い・設定は足していない。

/// 「始める」の試みの記録（時計の中に 12 個まで覚える）
enum S77WatchStartSide {
    private static let storeKey = "s77.startTries"
    private static let lock = NSLock()
    /// 時計のアプリが起きた時刻（WatchRecorder を作るときに 1 回読んで決める）
    static let launchedAt = Date.now

    /// 試みを 1 つ残す（画面の糸から）。seconds は始めてから結果までの秒
    @MainActor static func note(way: String, result: S77WatchStart.Outcome, step: S77WatchStart.Step? = nil,
                                error: Error? = nil, seconds: TimeInterval = 0, now: Date = .now) {
        let front: Int
        switch WKApplication.shared().applicationState {
        case .active: front = 2
        case .inactive: front = 1
        case .background: front = 0
        @unknown default: front = 0
        }
        let failure: NSError? = error.map { $0 as NSError }
        let entry = S77WatchStart.entry(time: now, way: way, result: result, step: step, code: failure?.code,
                                        domain: failure?.domain, front: front,
                                        uptime: now.timeIntervalSince(launchedAt), seconds: seconds)
        lock.withLock {
            let saved = UserDefaults.standard.array(forKey: storeKey) as? [[String: Any]] ?? []
            UserDefaults.standard.set(S77WatchStart.adding(saved, entry), forKey: storeKey)
        }
    }

    /// iPhone への様子に足す（WatchSender.deliveryState から。省ける）
    static func extraState() -> [String: Any] {
        let saved = lock.withLock { UserDefaults.standard.array(forKey: storeKey) as? [[String: Any]] ?? [] }
        return saved.isEmpty ? [:] : [S77WatchStart.stateKey: saved]
    }
}
