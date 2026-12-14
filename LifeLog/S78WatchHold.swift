import Foundation
import WatchConnectivity

/// s78（2026-12-13）時計が区切りを溜めているあいだ（外出モード・電池優先）は、「時計の録音が届いていません」を 10 分では出さない。
///
/// 本人の言葉: 「時計があとで送るってなった時は出ないようにできないの？」（2026-12-13 13:15 に知らせが出た）。
/// - 溜めているあいだ、時計が iPhone を起こすのは 10 分（`S39WatchPower.wakeGapAway`）に 1 回まで。
///   知らせの 10 分（`S21Rules.watchQuiet`）と同じ長さなので、録れていても便りが少し遅れるだけで出ていた。
///   2026-12-13 は 0 時からずっと溜めていて（`watchAwayHolding` が true）、録音も続いていた。
/// - 溜めているあいだは、便りが 30 分（仮）無いときだけ出す（iPhone で録り始める「守4」も同じ）。
///   まったく出さないと、時計のアプリが落ちて便りそのものが無くなったときに気づけないため、長い待ちとして残す。
/// - 時計が「録音していない」と言ってきたとき（`watch-not-recording`。12/12 夕方の止まりはこちらで出た）は変えない。
/// - 溜めているかは、時計から最後に届いた様子（applicationContext の `awayHolding`）で見る。古い時計は送らないので、そのときは 10 分のまま。
/// テストは LifeLogTests/S78Tests.swift。docs/s78-quiet-while-holding.md。
enum S78WatchHold {
    /// 溜めているあいだの待ち（仮）
    static let holdingQuiet: TimeInterval = 30 * 60

    /// 便りが途切れてから知らせる（iPhone で録り始める）までの待ち
    static func silence(holding: Bool?) -> TimeInterval {
        holding == true ? holdingQuiet : S21Rules.watchQuiet
    }

    /// 知らせの本文（待ちの分を入れる）。溜めているあいだは、わざと送っていないことを踏まえた文にする（2026-12-14 のレビュー）
    static func body(wait: TimeInterval, holding: Bool? = nil) -> String {
        let m = Int((wait / 60).rounded())
        if holding == true {
            return "\(m)分以上、時計から何も届いていません。時計はあとでまとめて送るあいだですが、長すぎます。時計で LifeLog が録音中かを見てください。"
        }
        return "\(m)分以上、時計の LifeLog から知らせがありません。時計の電池や LifeLog を確かめてください（iPhone から離れているだけなら、そのままで大丈夫です）。"
    }

    /// いま届いた様子の「溜めている」を覚える鍵（2026-12-14 のレビュー）。
    /// 守4 は届いた様子（PhoneReceiver の state.awayHolding）を、知らせの予約は applicationContext を読んでいて、
    /// 外出中に context が間引かれると 2 つの待ちがずれた。届いた様子を覚えて、どちらもそれを読む。
    static let lastKey = "s78.holding.last"

    /// 届いた様子を覚える（PhoneReceiver.readContext から。鍵が無い古い時計は false＝前と同じ 10 分）
    static func note(_ holding: Bool?, defaults: UserDefaults = .standard) {
        defaults.set(holding ?? false, forKey: lastKey)
    }

    /// 時計から最後に届いた様子で、いま溜めているか（分からなければ nil）
    static func holdingNow(defaults: UserDefaults = .standard) -> Bool? {
        if let saved = defaults.object(forKey: lastKey) as? Bool { return saved }
        guard WCSession.isSupported() else { return nil }
        return WCSession.default.receivedApplicationContext[HolidayRules.awayHoldingKey] as? Bool
    }

    /// いまの待ち
    static func silenceNow() -> TimeInterval { silence(holding: holdingNow()) }
}
