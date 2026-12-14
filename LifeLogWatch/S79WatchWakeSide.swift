import Foundation
import HealthKit
import WatchKit

/// s79（2026-12-13）の 33-12: iPhone から起こされたとき（`HKHealthStore.startWatchApp(with:)`）の時計の側の受け口。
/// 決まりは Shared/Audio/S79WatchWake.swift。実機で試す手順は docs/s79-app.md。
///
/// - 起こすかどうかは iPhone の設定（初めはオフ）が決める。時計は、起こされたら「録音しているつもりだった」ときだけ録音を始め直す
///   （止めるボタンで止めていたなら、何もしない。`WatchRecorder.resumeIfWanted`）。
/// - 起こされた直後は、ワークアウト扱いを始めないと watchOS にすぐ寝かされる（仮説）。短いあいだ（60 秒・仮）だけ始めて、終わったら捨てる。
///   ワークアウトの記録は作らない（`HKLiveWorkoutBuilder` を使わない。WatchGuard と同じ）。ただし、そのあいだ時計の上に
///   運動中の印が出て、心拍を測る（実機で未確認）。
/// - ワークアウトの許可がまだ無ければ、ここでは聞かない（裏では聞けないので）。そのときはワークアウト扱い無しで録音だけ試す。
///   許可は、iPhone の設定「時計の強い守り（ワークアウト扱い）」を一度オンにして録音を始めると聞かれる。
/// - 「時計の強い守り」がオンなら、録音を始めたときに WatchGuard が自分でワークアウト扱いを始めるので、ここでは始めない（2 つ重ねない）。
final class S79WatchWakeDelegate: NSObject, WKApplicationDelegate {
    func handle(_ workoutConfiguration: HKWorkoutConfiguration) {
        Task { @MainActor in await S79WatchWakeSide.shared.woken() }
    }
}

@MainActor
final class S79WatchWakeSide {
    static let shared = S79WatchWakeSide()
    /// 起こされた回数（時計の中だけの数。点検用）
    static let countKey = "s79.wake.handled"

    private let store = HKHealthStore()
    private var session: HKWorkoutSession?
    private var busy = false

    func woken() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        let defaults = UserDefaults.standard
        defaults.set(defaults.integer(forKey: Self.countKey) + 1, forKey: Self.countKey)
        let guardOn = defaults.bool(forKey: S21Watch.workoutGuardKey)
        if !guardOn, session == nil, HKHealthStore.isHealthDataAvailable(),
           store.authorizationStatus(for: HKObjectType.workoutType()) == .sharingAuthorized {
            let configuration = HKWorkoutConfiguration()
            configuration.activityType = .other
            configuration.locationType = .unknown
            if let next = try? HKWorkoutSession(healthStore: store, configuration: configuration) {
                next.startActivity(with: .now)
                session = next
            }
        }
        await WatchRecorder.shared.resumeIfWanted(way: S79WatchWake.way)
        guard session != nil else { return }
        try? await Task.sleep(for: .seconds(S79WatchWake.holdSeconds))
        session?.end()
        session = nil
    }
}
