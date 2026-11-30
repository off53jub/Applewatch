import AppIntents

// s45（2026-12-01）時計のショートカット「録音を始める」「録音を止める」。docs/s45-watch-shortcuts.md。
// 時計のショートカット App・時計の Siri から呼べる。iPhone のショートカット（Shared/Intents/LifeLogIntents.swift）とは別で、
// iPhone で動いた自動化はこちらに届かない。
// Apple の決まりで、名前と説明に機種の名前は書かない（ITMS-90626）。

/// 録音を始める。時計が裏でアプリを起こしたときは録音を始めさせてもらえないことがあるので、アプリを開いてから始める。
struct WatchStartRecordingIntent: AppIntent {
    static let title: LocalizedStringResource = "録音を始める（録音中なら何もしない）"
    static let description: IntentDescription? = IntentDescription("LifeLog を開いて録音を始めます。すでに録音中なら何もしません。")
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        await WatchRecorder.shared.startFromShortcut()
        return .result()
    }
}

/// 録音を止める。止めるボタンと同じ扱い（勝手に再開しない）。止めるのは開かなくてもできる。
struct WatchStopRecordingIntent: AppIntent {
    static let title: LocalizedStringResource = "録音を止める（録音中でなければ何もしない）"
    static let description: IntentDescription? = IntentDescription("LifeLog の録音を止めます。録音中でなければ何もしません。")

    @MainActor
    func perform() async throws -> some IntentResult {
        await WatchRecorder.shared.stopFromShortcut()
        return .result()
    }
}

struct LifeLogWatchShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: WatchStartRecordingIntent(),
                    phrases: ["\(.applicationName)の録音をオンにする", "\(.applicationName)の録音を始める"],
                    shortTitle: "録音を始める",
                    systemImageName: "record.circle.fill")
        AppShortcut(intent: WatchStopRecordingIntent(),
                    phrases: ["\(.applicationName)の録音をオフにする", "\(.applicationName)の録音を止める"],
                    shortTitle: "録音を止める",
                    systemImageName: "stop.circle")
    }
}
