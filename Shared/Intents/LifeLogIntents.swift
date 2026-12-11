import ActivityKit
import AppIntents

/// ロック画面・コントロールセンター・アクションボタン・ショートカットから LifeLog を動かす。
/// 録音の開始・停止は、LifeLog を開かず、ロックしたまま（Face ID なし）で動く。
/// iOS の決まりで、こうして録音を始めたときは、録音中ずっと Live Activity（ロック画面と Dynamic Island の表示）を出す。
/// 印を付けるのは LifeLog を開いてから動かす。
/// このファイルはアプリとウィジェット（コントロール・Live Activity）の両方に入れる。動くのはアプリの中。
enum LifeLogAction: Sendable {
    case toggleRecording
    /// 録音していなければ始める（すでに録音中なら何もしない。ショートカットの自動化用）
    case startRecording
    /// 録音していれば止める（録音していなければ何もしない）
    case stopRecording
    /// アプリを開いて、録音していなければ始める（Live Activity が出せない iPad 用）
    case startRecordingInApp
    /// 開かずに始めてみる。だめでも知らせない（s71。ショートカットの「オンにする」用。このあと表に出して始め直す）
    case startRecordingQuiet
    /// 裏からも表に出してもだめだったときに、前からある知らせを出す（s71）
    case startRecordingGiveUp
    case mark
}

@MainActor
enum LifeLogActions {
    /// アプリが受け取る（LifeLogApp が起動時に入れる）
    static var handler: ((LifeLogAction) async -> Void)?
    /// アプリの準備ができる前に届いた操作
    static var pending: LifeLogAction?
    /// 今、録音しているか（LifeLogApp が起動時に入れる。s71: ショートカットが「始められたか」を見る）
    static var recording: (() -> Bool)?

    static func run(_ action: LifeLogAction) async {
        if let handler {
            await handler(action)
        } else {
            pending = action
        }
    }
}

/// 録音中に出す Live Activity の中身
struct RecordingActivityAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        /// 録音を始めた時刻（経過時間を出す）
        var started: Date
    }
}

/// 会議モードのあいだに出す Live Activity の中身（会議の相棒・その場版。2026-11-15。強化案 50。MeetingLive.swift）。
/// 家の PC が 1 分に 1 回まで作り直す「決まったこと・自分の宿題・聞き忘れ」の数と、新しく出た 1〜2 行
struct MeetingActivityAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        /// 会議モードを始めた時刻（経過時間を出す）
        var started: Date
        var decided: Int = 0
        var homework: Int = 0
        var unasked: Int = 0
        /// 新しく出た 1〜2 行（「宿 資料を金曜までに送る」のように、頭に種類の 1 文字）
        var lines: [String] = []
        /// 家の PC が最後に作り直した時刻（まだなら nil）
        var updated: Date? = nil
    }
}

/// 録音を始める・止める。録音の印として扱われるよう AudioRecordingIntent にし、
/// Live Activity のボタンから押されてもアプリの中で動くよう LiveActivityIntent にもする。
struct ToggleRecordingIntent: AudioRecordingIntent, LiveActivityIntent {
    // Apple の決まりで、ショートカットの名前と説明に機種の名前（iPhone など）は書けない（ITMS-90626）
    static let title: LocalizedStringResource = "録音を始める・止める"
    // s46（2026-12-01）: ショートカットの一覧に出さない（本人が使うのは録音のオン・オフと自動化の分だけ）。ボタン・Siri 以外の呼び出しは今までどおり
    static let isDiscoverable = false
    static let description: IntentDescription? = IntentDescription("LifeLog を開かずに、この端末の録音を始めるか止めます。ロックしたままでも動きます。")
    /// ロックを外さなくても（Face ID なしで）動く
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed

    @MainActor
    func perform() async throws -> some IntentResult {
        await LifeLogActions.run(.toggleRecording)
        return .result()
    }
}

/// 録音を始める。ショートカットの自動化（家に着いたとき・家を出たとき）に使う。すでに録音中なら何もしない。
struct StartRecordingIntent: AudioRecordingIntent, LiveActivityIntent {
    static let title: LocalizedStringResource = "この端末の録音をオンにする"
    static let description: IntentDescription? = IntentDescription("LifeLog を開かずに録音を始めます。すでに録音中なら何もしません。ショートカットの自動化に使います。")
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed

    /// s71（2026-12-11）: まず開かずに始め、iOS に断られたら LifeLog を表に出して始める（本人の頼み: iPad を家の据え置きマイクに。
    /// ゲームを閉じたら自動で録音を始めたい）。表に出すのは断られたときだけ。docs/s71-shortcut-start.md
    static let supportedModes: IntentModes = [.background, .foreground(.dynamic)]

    @MainActor
    func perform() async throws -> some IntentResult {
        await LifeLogActions.run(.startRecordingQuiet)
        guard S71ShortcutStart.needsForeground(recording: LifeLogActions.recording?()) else { return .result() }
        // 表に出せないとき（ロック中など）は iOS が断る（notAllowed）。そのときは下であきらめて知らせる
        do {
            try await continueInForeground(nil, alwaysConfirm: false)
            for attempt in 0..<S71ShortcutStart.foregroundTries {
                // 表に出た直後はまだ「裏」のことがあるので、少し待ってもう 1 回だけ試す
                if attempt > 0 { try? await Task.sleep(for: .seconds(1)) }
                await LifeLogActions.run(.startRecordingInApp)
                if LifeLogActions.recording?() == true { break }
            }
        } catch {}
        if S71ShortcutStart.needsForeground(recording: LifeLogActions.recording?()) {
            await LifeLogActions.run(.startRecordingGiveUp)
        }
        return .result()
    }
}

/// ショートカットの「この端末の録音をオンにする」の決めごと（s71）
enum S71ShortcutStart {
    /// 表に出して始め直すのは、アプリが「録音していない」とはっきり答えたときだけ。
    /// 答えが無い（アプリの準備がまだ）ときは、届いた操作をアプリが起動後に実行するので、ここでは何もしない
    static func needsForeground(recording: Bool?) -> Bool { recording == false }
    /// 表に出してから始めてみる回数
    static let foregroundTries = 2
}

/// 録音を止める。録音中でなければ何もしない。
struct StopRecordingIntent: AppIntent {
    static let title: LocalizedStringResource = "この端末の録音をオフにする"
    static let description: IntentDescription? = IntentDescription("LifeLog を開かずに録音を止めます。録音中でなければ何もしません。ショートカットの自動化に使います。")
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed

    @MainActor
    func perform() async throws -> some IntentResult {
        await LifeLogActions.run(.stopRecording)
        return .result()
    }
}

/// LifeLog を開いて録音を始める。Live Activity が出せない iPad で、上の「録音を始める」が動かないときに使う。
struct StartRecordingInAppIntent: AppIntent {
    static let title: LocalizedStringResource = "LifeLog を開いて録音を始める"
    static let description: IntentDescription? = IntentDescription("LifeLog を開いて録音を始めます。すでに録音中なら何もしません。")
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        await LifeLogActions.run(.startRecordingInApp)
        return .result()
    }
}

struct MarkIntent: AppIntent {
    static let title: LocalizedStringResource = "今のところに印を付ける"
    // s46（2026-12-01）: ショートカットの一覧に出さない（本人が使うのは録音のオン・オフと自動化の分だけ）。ボタン・Siri 以外の呼び出しは今までどおり
    static let isDiscoverable = false
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        await LifeLogActions.run(.mark)
        return .result()
    }
}
