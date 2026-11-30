import Foundation

/// 時計のマイクを最初から 16kHz で受ける（2026-12-01。s44。docs/s44-watch-mic16k.md）。
///
/// いままでは、マイクの音が 48kHz で届き（様子の s39TapRate が 48000）、アプリの中で 16kHz に直してから書いていた。
/// 書く音（16kHz・1ch・AAC 48kbps）と、家の PC が文字にする音（16kHz）は変えない。変えるのは「16kHz に直す場所」だけ
/// （アプリの中 → 時計の音の仕組みの中）。アプリが扱う音の量は 3 分の 1 になる。
/// - watchOS が頼みを聞くかは分からない（仮説）。届いた速さを様子（s39TapRate）と、1 時間の電池の見本の 7 つ目で見る。
/// - 電池にどれだけ効くかも分からない（仮説）。11/29 にマイクの束を 4 倍にした（呼ばれる回数 4 分の 1）ときは、減りは変わらなかった。
/// - 設定「時計のマイクを 16kHz で受ける（書く中身は同じ）」（初めはオン）。録音を始めるときに効く。
///
/// あわせて、時計の低電力モードを試したときに減りを比べられるよう、1 時間の電池の見本に印を 2 つ足す。
enum S44WatchMic {
    /// 設定の名前（iPhone の設定から時計へ、s39 の設定と一緒に届く）
    static let onKey = "s44.mic16k"
    /// 頼む速さ
    static let rate: Double = 16_000

    static func isOn(defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: onKey) as? Bool ?? true
    }

    /// 録音を始めるときに頼む速さ（切っているときは頼まない＝ watchOS の決めた速さのまま）
    static func preferredRate(on: Bool) -> Double? {
        on ? rate : nil
    }

    /// 届いた速さが 16kHz か（まだ届いていない＝ 0 は違うとする）
    static func is16k(_ rate: Double?) -> Bool {
        guard let rate, rate > 0 else { return false }
        return abs(rate - Self.rate) < 1
    }

    // MARK: - 1 時間の電池の見本（watchBatteryAt）の 6 つ目・7 つ目

    /// 6 つ目の位置: 低電力モードなら 1
    static let lowPowerIndex = 5
    /// 7 つ目の位置: マイクが 16kHz で届いていたら 1
    static let mic16kIndex = 6

    /// 足したばかりの見本（5 つ目まであるもの）に、6 つ目・7 つ目を足す。前の 5 つは変えない。
    /// 5 つ目まで無い見本（足していない・もう印がある）はそのまま
    static func markingLast(_ samples: [[Double]], lowPower: Bool, mic16k: Bool) -> [[Double]] {
        guard var last = samples.last, last.count == 5 else { return samples }
        last.append(lowPower ? 1 : 0)
        last.append(mic16k ? 1 : 0)
        var out = samples
        out[out.count - 1] = last
        return out
    }

    /// 1 時間あたりの電池の減り（%）を、index 番目の印が立っていた・いなかったで分ける。
    /// 前後の見本の両方に印があって同じとき、3 時間以内、充電中でない、残りが増えていない区間だけ数える。1 時間に満たなければ nil
    static func drainPerHour(_ samples: [[Double]], index: Int, on: Bool) -> Double? {
        var drop = 0.0, hours = 0.0
        let sorted = samples.filter { $0.count > index && $0.count >= 4 }.sorted { $0[0] < $1[0] }
        for (a, b) in zip(sorted, sorted.dropFirst()) {
            let span = (b[0] - a[0]) / 3600
            guard span > 0, span <= 3, a[3] < 0.5, b[3] < 0.5,
                  (a[index] >= 0.5) == on, (b[index] >= 0.5) == on, b[1] <= a[1] else { continue }
            drop += (a[1] - b[1]) * 100
            hours += span
        }
        guard hours >= 1 else { return nil }
        return (drop / hours * 10).rounded() / 10
    }
}
