import AppIntents
import WatchConnectivity

// s46（2026-12-01）iPhone のショートカットから、時計の録音をオン・オフする。docs/s46-shortcuts-trim.md。
// 時計のアプリを開かずに頼む。オフは録音中の時計に届けばすぐ効く。オンは、時計のアプリが眠っていると
// 時計の決まりで始めさせてもらえないことがあり、そのときは時計に「LifeLog を開くと録音を始めます」と知らせる（仮説・実機で未確認）。
// Apple の決まりで、名前と説明に機種の名前は書かない（ITMS-90626）。

/// 時計の録音をオンにする
struct WatchRecordOnIntent: AppIntent {
    static let title: LocalizedStringResource = "時計の録音をオンにする"
    static let description: IntentDescription? = IntentDescription("LifeLog を開かずに、時計に録音を始めるよう頼みます。時計が始められなかったときは、時計に知らせが出ます。")
    static let openAppWhenRun = false

    @MainActor
    func perform() async throws -> some IntentResult {
        await S46WatchSend.send(on: true)
        return .result()
    }
}

/// 時計の録音をオフにする
struct WatchRecordOffIntent: AppIntent {
    static let title: LocalizedStringResource = "時計の録音をオフにする"
    static let description: IntentDescription? = IntentDescription("LifeLog を開かずに、時計に録音を止めるよう頼みます。止めるボタンと同じ扱いで、勝手に再開しません。")
    static let openAppWhenRun = false

    @MainActor
    func perform() async throws -> some IntentResult {
        await S46WatchSend.send(on: false)
        return .result()
    }
}

enum S46WatchSend {
    /// 時計に頼む。アプリが裏で起こされたばかりで時計とのつながりがまだなら、3 秒まで待つ。
    /// 時計のアプリが起きていればすぐ届き（sendMessage）、だめなら届くときに届く（transferUserInfo）
    @MainActor static func send(on: Bool) async {
        guard WCSession.isSupported() else { return }
        let session = WCSession.default
        // つながりを始めるのはアプリの起動のとき（Pipeline の PhoneReceiver）。ここでは待つだけ
        for _ in 0..<12 where session.activationState != .activated {
            try? await Task.sleep(for: .milliseconds(250))
        }
        guard session.activationState == .activated, session.isPaired, session.isWatchAppInstalled else { return }
        let info = S46WatchCommand.message(on: on)
        Tally.add(on ? "s46.watch.on" : "s46.watch.off")
        if session.isReachable {
            session.sendMessage(info, replyHandler: nil) { _ in WCSession.default.transferUserInfo(S46WatchCommand.message(on: on)) }
        } else {
            session.transferUserInfo(info)
        }
    }
}
