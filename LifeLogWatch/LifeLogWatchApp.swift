import SwiftUI
import UserNotifications

@main
struct LifeLogWatchApp: App {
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
