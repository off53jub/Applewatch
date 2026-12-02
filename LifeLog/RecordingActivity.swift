import ActivityKit
import Foundation

/// アプリを開かずに（アクションボタンなどで）録音を始めたときに出す Live Activity。
/// （アプリの「過ごし方」の Activity と名前がぶつかるので、ActivityKit.Activity と書く）
/// iOS の決まりで、こうして始めた録音は Live Activity を出しているあいだだけ続けられる。
/// Live Activity は8時間で iOS に終わらせられるので、録音中にアプリを開いたら、古ければ出し直す。
@MainActor
enum RecordingActivity {
    private static let createdKey = "recordingActivityCreated"
    /// これより古ければ、アプリを開いたときに出し直す
    private static let renewAfter: TimeInterval = 4 * 3600

    static var isShowing: Bool { !ActivityKit.Activity<RecordingActivityAttributes>.activities.isEmpty }

    /// 最後に出せなかったわけ（出せたら nil。2026-12-02。s51: ショートカットから始めると、表示が一度も出ず iOS に録音を断られていた）
    private(set) static var lastProblem: String?

    /// 出す（出ていれば出し直す）。started は録音を始めた時刻。出せなければ false。
    @discardableResult
    static func start(started: Date = .now) -> Bool {
        guard ActivityAuthorizationInfo().areActivitiesEnabled else {
            lastProblem = "iPhone の設定で LifeLog のライブアクティビティがオフ"
            Tally.add("s51.la.disabled")
            return false
        }
        end()
        let content = ActivityContent(state: RecordingActivityAttributes.ContentState(started: started), staleDate: nil)
        do {
            _ = try ActivityKit.Activity<RecordingActivityAttributes>.request(attributes: RecordingActivityAttributes(), content: content, pushType: nil)
            UserDefaults.standard.set(Date.now.timeIntervalSince1970, forKey: createdKey)
            lastProblem = nil
            return true
        } catch {
            // iOS の答え（visibility＝裏からは出せない・denied・targetMaximumExceeded など）をそのまま短く残す
            let raw = String(describing: error)
            lastProblem = "iOS の答え: " + String(raw.prefix(80))
            Tally.add("s51.la.fail." + String(raw.prefix(24)).filter { $0.isLetter || $0.isNumber })
            return false
        }
    }

    static func end() {
        for activity in ActivityKit.Activity<RecordingActivityAttributes>.activities {
            Task { await activity.end(nil, dismissalPolicy: .immediate) }
        }
    }

    /// 録音中にアプリを開いたとき：出ていない、または古ければ出し直す（録音を始めた時刻はそのまま）
    static func renewIfNeeded(started: Date) {
        let created = Date(timeIntervalSince1970: UserDefaults.standard.double(forKey: createdKey))
        guard !isShowing || created.timeIntervalSinceNow < -renewAfter else { return }
        start(started: started)
    }
}
