import Foundation

/// s40（2026-11-29）「届くのは後でいい（電池優先）」のスイッチ 1 つ（iPhone と時計の両方で使う。決まった入力から決まった出力だけ）。
///
/// 本人の言葉: 精度はどの状況でも最上級のまま、電池を持たせるために「いつ届くか」は問わない。それを 1 回押すだけで切り替えたい。
/// - オンのあいだだけ、届く速さにしか効かない設定の「実際に使う値」を上書きする。**保存されている個々の設定は書き換えない**
///   （オフにすれば、個々の設定どおりに戻る）。文字の中身（音質・区切り・声の扱い・止まったら戻す仕組み）には一切さわらない。
/// - 上書きするもの:
///   - 待機モード（iPhone）→ 使わない（時計の区切りは、アプリを開いたときや充電中にまとめて文字にする）
///   - 小さい区切りはすぐ家の PC に送る（iPhone。s26 の 結5）→ 使わない（今までどおり裏の転送で送る）
///   - 時計の外出モード（区切りを溜めて、充電中にまとめて送る。s19 の 休8）→ 使う
///   - 時計の「外出中」の判定（s39）→ 外出中として扱う（s39 のスイッチ「外出中は時計の電池を守る」がオフなら、それに従う）
///   - 時計から家の PC に直接送る → 使わない（充電中と、溜まり続けて時計が自分で送り直したあとの窓＝s24 の 急6 は試す）
/// - 切り替えはどちらの端末からでもできる。時刻を添えて送り、新しいほうを採る（iPhone → 時計は applicationContext に鍵を 2 つ足すだけ、
///   時計 → iPhone は transferUserInfo）。古い時計は知らない鍵を読み飛ばす（iPhone の側の上書きだけが効く）。
/// テストは LifeLogTests/S40BatteryFirstTests.swift。docs/s40-battery-first.md。
enum S40BatteryFirst {
    /// オンか（初めはオフ）
    static let key = "s40.batteryFirst"
    /// 切り替えた時刻（1970 からの秒。新しいほうを採るため）
    static let atKey = "s40.batteryFirstAt"

    static func isOn(defaults: UserDefaults = .standard) -> Bool { defaults.bool(forKey: key) }
    static func changedAt(defaults: UserDefaults = .standard) -> Double { defaults.double(forKey: atKey) }

    /// この端末で切り替える（時刻も覚える）
    static func set(_ on: Bool, now: Date = .now, defaults: UserDefaults = .standard) {
        defaults.set(on, forKey: key)
        defaults.set(now.timeIntervalSince1970, forKey: atKey)
    }

    // MARK: - 実際に使う値（saved は保存されている個々の設定）

    static func standby(_ saved: Bool, on: Bool) -> Bool { saved && !on }
    static func fastSend(_ saved: Bool, on: Bool) -> Bool { saved && !on }
    static func awayMode(_ saved: Bool, on: Bool) -> Bool { saved || on }
    /// 時計が「家を出ている」と見なすか（saved は iPhone の「自宅」の見張りの答え）
    static func phoneAway(_ saved: Bool, on: Bool) -> Bool { saved || on }
    /// 時計から家の PC に直接送ってよいか（電池優先のあいだは、充電中と送り直しの窓だけ）
    static func directAllowed(on: Bool, charging: Bool, rescueWindow: Bool) -> Bool { !on || charging || rescueWindow }

    // MARK: - iPhone と時計のあいだ

    /// 送る設定に入れる（iPhone → 時計の applicationContext）
    static func addSettings(to context: inout [String: Any], defaults: UserDefaults = .standard) {
        context[key] = isOn(defaults: defaults)
        context[atKey] = changedAt(defaults: defaults)
    }

    /// 時計 → iPhone の transferUserInfo
    static func userInfo(defaults: UserDefaults = .standard) -> [String: Any] {
        [key: isOn(defaults: defaults), atKey: changedAt(defaults: defaults)]
    }

    /// 相手から届いた値を、こちらで最後に切り替えたより新しいときだけ使う（使ったら true）。
    /// 鍵が無い（古い端末）・時刻が無い・こちらと同じか古いときは何もしない
    @discardableResult
    static func receive(_ values: [String: Any], defaults: UserDefaults = .standard) -> Bool {
        guard let on = values[key] as? Bool else { return false }
        let at = (values[atKey] as? Double) ?? (values[atKey] as? NSNumber)?.doubleValue
        guard let at, at > changedAt(defaults: defaults) else { return false }
        defaults.set(on, forKey: key)
        defaults.set(at, forKey: atKey)
        return true
    }

    // MARK: - 画面の文

    /// 録音の設定は変えず、送るのを一時的に遅らせるだけ、と分かる名前に（2026-12-14 の 2 回目のレビュー。前は「届くのは後でいい（電池優先）」。
    /// 鍵は変えない）
    static let label = "転送を一時的に遅らせる（電池優先）"
    static let note = "文字の中身（音質・区切り・声の扱い）は変わりません。変わるのは届く時刻だけで、時計の区切りは充電中にまとめて送ります。"
    static let overridden = "電池優先のあいだは使いません"
}

/// s40（2026-11-29）精度を最上級に固定する（iPhone と時計の両方で使う）。
/// - 音質はいつも 48kbps（録り方の実験は 2026-11-29 に終わり。日替わりの組も 1 時間ごとの入れ替えも使わない）。
///   実験の数字では、時計の電池の減りは 32kbps 6.4%/時・48kbps 6.3%/時で差が無かった（母艦 reports/recording-experiment.md）。
/// - 「時計で声の無い区切りは送らない」は使わない（小さい声の区切りまで捨てるおそれがあるため。保存されている値は残す）。
/// - 区切りの長さ・電池が少ないときの 5 分・寝ている時間の 5 分・止まったら戻す仕組みは変えない。
enum S40Accuracy {
    static let day = "2026-11-29"
    static let bitrate = 48_000
    /// 画面から外す設定の一覧の名前（効かなくなったもの。S22SettingEntry.all）
    static let retiredSettingIDs: Set<String> = [S22Watch.hourlyOnKey, RecordingExperiment.onKey, VoiceGate.enabledKey]
    static let experimentEnded = "録り方の実験は \(day) に終わり、音質は 48kbps に固定しています"
    static let noVoiceRetired = "精度を優先するため、使いません（声の無い区切りも送ります）"
}
