import Foundation

/// 1 時間の電池の見本（watchBatteryAt）の 6 つ目に「時計の低電力モードなら 1」を足す（2026-12-01。s44。docs/s44-watch-mic16k.md）。
/// 低電力モードを試した日と、ふだんの日の減りを比べるため。前の 5 つは変えない。
///
/// 同じ日に「マイクを最初から 16kHz で受ける」も試したが、watchOS では AVAudioSession.setPreferredSampleRate が使えない
/// （ビルドで 'unavailable in watchOS'）。アプリからはマイクの速さを変えられないので、やめた。
enum S44WatchBattery {
    /// 6 つ目の位置: 低電力モードなら 1
    static let lowPowerIndex = 5

    /// 足したばかりの見本（5 つ目まであるもの）に 6 つ目を足す。5 つ目まで無い見本・もう印がある見本はそのまま
    static func markingLast(_ samples: [[Double]], lowPower: Bool) -> [[Double]] {
        guard var last = samples.last, last.count == 5 else { return samples }
        last.append(lowPower ? 1 : 0)
        var out = samples
        out[out.count - 1] = last
        return out
    }

    /// 1 時間あたりの電池の減り（%）を、低電力モードだった・でなかったで分ける。
    /// 前後の見本の両方に印があって同じとき、3 時間以内、充電中でない、残りが増えていない区間だけ数える。1 時間に満たなければ nil
    static func drainPerHour(_ samples: [[Double]], lowPower: Bool) -> Double? {
        var drop = 0.0, hours = 0.0
        let sorted = samples.filter { $0.count > lowPowerIndex }.sorted { $0[0] < $1[0] }
        for (a, b) in zip(sorted, sorted.dropFirst()) {
            let span = (b[0] - a[0]) / 3600
            guard span > 0, span <= 3, a[3] < 0.5, b[3] < 0.5,
                  (a[lowPowerIndex] >= 0.5) == lowPower, (b[lowPowerIndex] >= 0.5) == lowPower, b[1] <= a[1] else { continue }
            drop += (a[1] - b[1]) * 100
            hours += span
        }
        guard hours >= 1 else { return nil }
        return (drop / hours * 10).rounded() / 10
    }
}
