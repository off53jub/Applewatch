import SwiftUI
import UserNotifications
import WatchKit

@main
struct LifeLogWatchApp: App {
    // iPhone が時計を起こしたとき（HKHealthStore.startWatchApp）の受け口（2026-12-12。s74 の試し。S74WatchSide.swift）
    @WKApplicationDelegateAdaptor(S74AppDelegate.self) private var s74Delegate
    // ショートカット（S45WatchShortcuts.swift）と同じ 1 つを使う（2026-12-01。s45）
    @State private var recorder = WatchRecorder.shared

    init() {
        // 前面にいるあいだに届いた知らせも出す（s42。WatchNoticePresenter.swift）
        UNUserNotificationCenter.current().delegate = WatchNoticePresenter.shared
    }

    var body: some Scene {
        WindowGroup {
            WatchContentView()
                .environment(recorder)
        }
        // 録音していない間の電池の点（1 時間ほどごとの裏の更新。来るかどうかは watchOS が決める。2026-12-12。s74）
        .backgroundTask(.appRefresh(S74WatchBattery.refreshID)) {
            await S74WatchBatterySide.refreshFired()
        }
    }
}
