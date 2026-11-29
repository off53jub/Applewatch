import SwiftUI
import UserNotifications

@main
struct LifeLogWatchApp: App {
    @State private var recorder = WatchRecorder()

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
