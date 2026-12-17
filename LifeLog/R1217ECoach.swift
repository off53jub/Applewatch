import Foundation

// 2026-12-17（続きE）: 使っていない画面の裏の仕事を止める ― 「話し方の振り返り」の今夜のコーチ。
// 画面は 11/13 を最後に 30 日開かれていないのに、アプリは開くたびに 30 分に 1 回、今夜のコーチの写し（家の PC の GET /coach）を取りに行く。
// ここでは、裏（アプリを開いたとき）では取りに行かず、話し方の振り返りを開いたときだけ取りに行く。
// 緊張した場面（GET /tension）は前のまま裏でも取る（ほかの画面が読むので変えない）。画面は消さない。
// 前の形に戻すには、今夜のコーチの「裏でも取りに行く」を入れる（初めは切）。テストは LifeLogTests/R1217ECoachTests.swift。
// ※ お金（Claude の API）がかかっているのは母艦の毎晩の仕事（Build-SpeakingCoach.py）で、アプリの直しでは減らない。
//   それを止めるのは、奥の「止める候補」にもう出ている「Claude の頼み（話し方の振り返りの材料）: speaking-coach」。

enum R1217ECoach {
    /// 「裏でも取りに行く」（入れると前の形。初めは切）
    static let backgroundKey = "r1217e.coach.background"

    static var inBackground: Bool { UserDefaults.standard.object(forKey: backgroundKey) as? Bool ?? false }

    /// 前に取ってから間があいたか（force なら間を見ない）
    static func due(last: Date?, now: Date, every: TimeInterval, force: Bool) -> Bool {
        if force { return true }
        guard let last else { return true }
        return now.timeIntervalSince(last) >= every
    }

    /// 今夜のコーチを取りに行くか。話し方の振り返りを開いたときはいつも、裏はスイッチが入っているときだけ
    static func wantsCoach(onScreen: Bool, background: Bool) -> Bool { onScreen || background }

    /// 今夜のコーチの下の一文
    static let footer = "この写しは、この画面を開いたときだけ家の PC から取り直します。入れると、前のようにアプリを開くたび（30 分に 1 回まで）取りに行きます。"
}
