import UserNotifications

/// 時計のアプリが前面にいるあいだに届いた知らせも、画面に出して鳴らす（2026-11-29。s42）。
///
/// 本人の言葉: 「最近、時計越しに通知が来なくなってきている」。録音中は手首を上げると watchOS が LifeLog を前面に戻す（仮説）。
/// 今まで時計の LifeLog には UNUserNotificationCenterDelegate が無く、前面にいるあいだに届いた LifeLog の知らせ
/// （時計で出した「録音が止まりました」の見張りなど・iPhone から回ってきたもの）は、画面に出ず通知センターへ行くだけだった。
/// - 出し方は、前面にいないときと同じ（バナー・音・通知センター）。新しい知らせは足さない。出す・出さないの決まり
///   （iPhone の「時計を震わせるのは録音・期限・急ぎだけ」の .passive など）は、知らせを作る側のまま変えない。
/// - 押したときの動きは今までどおり（didReceive を持たないので、アプリが開くだけ）。
/// docs/s42-watch-notices.md
final class WatchNoticePresenter: NSObject, UNUserNotificationCenterDelegate {
    static let shared = WatchNoticePresenter()

    /// 前面にいるときの出し方（前面にいないときと同じ）
    static let options: UNNotificationPresentationOptions = [.banner, .sound, .list]

    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler(Self.options)
    }
}
