import HealthKit
import SwiftUI
import WatchConnectivity

// s74（2026-12-12）止まっている時計の録音を、iPhone から起こして戻す道の試し（下書き・実機で未確認）。
// 決まりは Shared/Audio/S74WatchBattery.swift（S74Wake）。時計の分は LifeLogWatch/S74WatchSide.swift。docs/s74-watch-sleep-stop.md。
// 本番の録音は止めない。昼に手で止めた時計に対して、この画面のボタンから 1 回ずつ試す。
// ヘルスケアには何も書かない（時計を起こす合図に、ワークアウトの設定を渡すだけ）。

enum S74WakeWatch {
    /// 試しの用意（初めはオフ。オンにすると時計に伝える）
    static let armedKey = "s74.trialArmed"
    private static let store = HKHealthStore()

    /// 時計に「試しの用意」を伝える。頼めたら true
    @MainActor @discardableResult
    static func arm(_ on: Bool) -> Bool {
        Tally.add(on ? "s74.arm.on" : "s74.arm.off")
        return S23PhoneBook.sendToWatch([S74Wake.armKey: on])
    }

    /// 時計の LifeLog を起こす（HKHealthStore.startWatchApp）。画面に出す文を返す
    @MainActor static func wake() async -> String {
        guard HKHealthStore.isHealthDataAvailable() else { return "この端末ではヘルスケアが使えないので、時計を起こせません。" }
        let configuration = HKWorkoutConfiguration()
        configuration.activityType = .other
        configuration.locationType = .unknown
        let began = Date.now
        let result: (ok: Bool, error: String?) = await withCheckedContinuation { continuation in
            store.startWatchApp(with: configuration) { ok, error in
                continuation.resume(returning: (ok, error?.localizedDescription))
            }
        }
        let seconds: Int = Int(Date.now.timeIntervalSince(began).rounded())
        let at: String = began.formatted(date: .omitted, time: .standard)
        if result.ok {
            Tally.add("s74.wake.ok")
            return "\(at) 時計を起こしました（\(seconds) 秒）。手首は下ろしたまま 20 秒待ち、そのあと手首を上げてください。"
        }
        Tally.add("s74.wake.fail")
        return "\(at) 時計を起こせませんでした: " + (result.error ?? "わけは分かりません")
    }

    /// 時計から届いた試しの記録（最後の 1 回）を文にする。届いていなければ nil
    @MainActor static func watchTrialText() -> String? {
        guard WCSession.isSupported() else { return nil }
        let log = WCSession.default.receivedApplicationContext[S74Wake.trialKey] as? [String] ?? []
        guard let line = S74Wake.summary(log), let at = S74Wake.lastTrialAt(log) else { return nil }
        let clock: String = Date(timeIntervalSince1970: at).formatted(date: .omitted, time: .standard)
        return clock + " " + line
    }
}

/// くわしい設定の「録音が止まらない」の下に出す（試しの用意がオフなら、スイッチだけ）
struct S74TrialSection: View {
    @AppStorage(S74WakeWatch.armedKey) private var armed = false
    @State private var result: String?
    @State private var waking = false
    @State private var watchLine: String?

    var body: some View {
        Section {
            Toggle("朝に戻す道の試しを使う", isOn: $armed)
            if armed {
                Button {
                    waking = true
                    Task {
                        result = await S74WakeWatch.wake()
                        waking = false
                    }
                } label: {
                    Label(waking ? "起こしています…" : "時計を起こして録音を始める（試し）", systemImage: "applewatch")
                }
                .disabled(waking)
                if let result { Text(result).font(.callout) }
                Button {
                    watchLine = S74WakeWatch.watchTrialText() ?? "時計の結果はまだ届いていません。"
                } label: {
                    Label("時計の結果を見る", systemImage: "arrow.clockwise")
                }
                if let watchLine { Text(watchLine).font(.callout) }
            }
        } header: {
            Text("時計の電池（試し）")
        } footer: {
            HelpNote("初めはオフです。寝ているあいだ時計のマイクを止めたあと、朝に自動で戻せるかを確かめるための試しです。本番の録音は止めません。\n使い方: 1) このスイッチをオンにして、時計の LifeLog を開く（ヘルスケアの許可を聞かれたら許可）。2) 時計の録音を止めるボタンで止め、文字盤に戻して手首を下ろす。3) 30 秒ほど待って、このボタンを押す。4) 20 秒待ってから手首を上げる。5) 「時計の結果を見る」。\n時計を起こすあいだ、短いワークアウト（長くても 3 分）が動きます。ワークアウトの記録は残しませんが、アクティビティのリングは少し動くかもしれません（確かめる項目です）。")
        }
        .onChange(of: armed) { _, on in
            _ = S74WakeWatch.arm(on)
        }
    }
}
