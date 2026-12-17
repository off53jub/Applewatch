import Foundation

// 2026-12-17（続きE）: 使っていない画面の裏の仕事を止める ― 「朝のまとめ 比べる」。
// 2 本目の朝のまとめ（Claude 版）を作る母艦の仕事は 11/18 に止まっていて（3 日作ったら止める決まり）、写し（家の PC の
// GET /brief-compare・約 122KB）の中身は 11/16 の分のまま変わらない。それでもアプリは開くたびに 30 分に 1 回取りに行き、
// 母艦の写し 5 つのうち 8 割ほどがこの 1 つだった。画面は 11/12 から 1 回も開かれていない。
// ここでは、裏（アプリを開いたとき）で取りに行くのをやめ、画面を開いたときだけ取りに行く。
// 画面は消さない。ふり返りの入口は端末に残っている前の写しで今までどおり出る。票（こっちがいい）の送り方も変えない。
// 前の形に戻すには、画面のいちばん下の「裏でも取りに行く」を入れる（初めは切）。テストは LifeLogTests/R1217EBriefCompareTests.swift。

enum R1217EBriefCompare {
    /// 「裏でも取りに行く」（入れると前の形。初めは切）
    static let backgroundKey = "r1217e.briefCompare.background"

    static var inBackground: Bool { UserDefaults.standard.object(forKey: backgroundKey) as? Bool ?? false }

    /// 写しを取りに行くか。画面を開いたときはいつも、裏はスイッチが入っているときだけ
    static func shouldFetch(onScreen: Bool, background: Bool) -> Bool { onScreen || background }

    /// 前に取ってから間があいたか（force なら間を見ない）
    static func due(last: Date?, now: Date, every: TimeInterval, force: Bool) -> Bool {
        if force { return true }
        guard let last else { return true }
        return now.timeIntervalSince(last) >= every
    }

    /// 画面の下の一文
    static let footer = "2 本目のまとめを作る仕事は 11/18 に止まっています。この写しは、この画面を開いたときだけ家の PC から取り直します。入れると、前のようにアプリを開くたび（30 分に 1 回まで）取りに行きます。"
}
