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
    }
}
