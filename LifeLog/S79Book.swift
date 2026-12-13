import Foundation
import HealthKit
import UIKit
import UserNotifications
import WatchConnectivity

// s79（2026-12-13）アプリ担当の動き。決まりは S79Rules.swift（番号は母艦の「追記 33」）。docs/s79-app.md。
// ここにあるのは、覚えておくもの（UserDefaults。中身の文・人の名前は残さない）と、Pipeline から呼ぶ口。

// MARK: - 数え方の小さな道具

enum S79Count {
    /// "yyyy-MM-dd|数" の形で、今日の数だけを読む
    static func today(_ key: String, day: String, defaults: UserDefaults = .standard) -> Int {
        guard let saved = defaults.string(forKey: key) else { return 0 }
        let parts = saved.split(separator: "|")
        guard parts.count == 2, parts[0] == day else { return 0 }
        return Int(parts[1]) ?? 0
    }

    static func bump(_ key: String, day: String, defaults: UserDefaults = .standard) {
        defaults.set(day + "|" + String(today(key, day: day, defaults: defaults) + 1), forKey: key)
    }
}

// MARK: - 時計から最後に届いた様子（アプリを開き直しても読めるように、要る分だけ残す）

enum S79WatchSeen {
    private static let key = "s79.watch.seen"

    static func note(_ state: PhoneReceiver.WatchState) {
        var row: [String: Any] = ["at": state.at.timeIntervalSince1970, "rec": state.recording]
        if let wanted = state.wanted { row["wanted"] = wanted }
        if let charging = state.charging { row["charging"] = charging }
        if let battery = state.battery { row["battery"] = battery }
        if let build = state.build { row["build"] = build }
        UserDefaults.standard.set(row, forKey: key)
    }

    private static var row: [String: Any] { UserDefaults.standard.dictionary(forKey: key) ?? [:] }

    static var at: Date? { (row["at"] as? Double).map { Date(timeIntervalSince1970: $0) } }
    static var recording: Bool? { row["rec"] as? Bool }
    static var wantedRaw: Bool? { row["wanted"] as? Bool }
    /// 録音しているつもりか（古い時計は言ってこないので、そのときは「録音している」で代える）
    static var wanted: Bool { wantedRaw ?? recording ?? false }
    static var charging: Bool? { row["charging"] as? Bool }
    static var battery: Double? { row["battery"] as? Double }
    static var build: String? { row["build"] as? String }
}

// MARK: - 33-1 開かれない知らせを便りへ下げる

enum S79AutoQuietBook {
    static let demotedKey = "s79.autoQuiet.demoted"
    static let keptKey = "s79.autoQuiet.kept"
    private static let checkedDayKey = "s79.autoQuiet.checkedDay"
    private static let heldDayKey = "s79.autoQuiet.heldDay"

    /// 機械が便りへ下げた種類
    static var demoted: Set<String> { Set(UserDefaults.standard.stringArray(forKey: demotedKey) ?? []) }
    /// 本人が「戻す」にした種類（二度と下げない）
    static var kept: Set<String> { Set(UserDefaults.standard.stringArray(forKey: keptKey) ?? []) }

    /// 1 日 1 回、14 日（仮）の数を見て、開かれない種類を下げる（アプリを開いたとき）
    static func checkIfDue(now: Date = .now) {
        guard S79Settings.isOn(S79Settings.autoQuietKey) else { return }
        let defaults = UserDefaults.standard
        let today = ReviewRules.dayKey(now)
        guard defaults.string(forKey: checkedDayKey) != today else { return }
        defaults.set(today, forKey: checkedDayKey)
        let already = demoted
        let add = S79AutoQuiet.candidates(sums: Tally.sums(days: S79AutoQuiet.days, now: now), kept: kept, already: already)
        guard !add.isEmpty else { return }
        defaults.set(Array(already.union(add)).sorted(), forKey: demotedKey)
        Tally.add("s79.autoQuiet.demoted", add.count)
    }

    /// 戻す（すぐ出すように戻し、もう下げない）
    static func restore(_ kind: String) {
        let defaults = UserDefaults.standard
        var list = demoted
        list.remove(kind)
        defaults.set(Array(list).sorted(), forKey: demotedKey)
        defaults.set(Array(kept.union([kind])).sorted(), forKey: keptKey)
        Tally.add("s79.autoQuiet.restored")
    }

    /// 下げてある種類なら、題だけ便りへ回して true（呼んだ側は知らせを出さない）。同じ種類は 1 日に 1 行まで
    static func swallow(kind: String, title: String, now: Date = .now) -> Bool {
        guard S79AutoQuiet.swallows(kind: kind, demoted: demoted, on: S79Settings.isOn(S79Settings.autoQuietKey)) else { return false }
        let defaults = UserDefaults.standard
        let today = ReviewRules.dayKey(now)
        var days = defaults.dictionary(forKey: heldDayKey) as? [String: String] ?? [:]
        if days[kind] != today {
            days[kind] = today
            defaults.set(days, forKey: heldDayKey)
            S20Notices.hold(title: title, now: now)
            Tally.add("s79.autoQuiet.held." + kind)
        }
        return true
    }
}

// MARK: - 33-1・33-3 知らせの門の入口

enum S79Gate {
    /// NoticeGate.add の入口で見る。true なら、ここで受けた（知らせとしては出さない）
    static func swallow(_ request: UNNotificationRequest, now: Date = .now) -> Bool {
        let id = request.identifier
        let category = request.content.categoryIdentifier
        let lane = S24NoticeRules.lane(identifier: id, category: category, userInfo: request.content.userInfo)
        let kind = NoticeBundle.kind(identifier: id, category: category)
        // 問いは知らせで出さない（答えそびれた問いの控えには残っているので、アプリを開いたときの 1 問で出る。33-3）
        if S79AskInApp.drops(lane: lane, on: S79Settings.isOn(S79Settings.askInAppKey)) {
            Tally.add("s79.ask.inApp." + kind)
            return true
        }
        guard !S24NoticeRules.isPriority(lane) else { return false }
        return S79AutoQuietBook.swallow(kind: kind, title: request.content.title, now: now)
    }
}

// MARK: - 33-2 朝の便りを朝のまとめ（昨日と今日）に混ぜる

enum S79MorningFold {
    private static let fireKey = "s79.morningFold.fireAt"
    private static let carriedKey = "s79.morningFold.carriedUntil"

    /// 混ぜた朝のまとめが出る（出た）時刻と、そのとき載せた最後の行の時刻（0 は混ぜていない）
    static var fireAt: Double { UserDefaults.standard.double(forKey: fireKey) }
    static var carriedUntil: Double { UserDefaults.standard.double(forKey: carriedKey) }

    /// 「急ぎ以外を朝の 1 通に」が効いているか（朝夕の便りがオンのときは、そちらが先）
    static var morningOne: Bool { !S20Notices.digestOn && S38AMorning.isOn }

    /// 便りの 1 通に載せる題（もう朝のまとめに載せた分は除く）
    static func left(rows: [(title: String, at: Double)], previousSlot: Date) -> [String] {
        S79MorningOne.leftForDigest(rows: rows, carriedUntil: carriedUntil, foldFireAt: fireAt,
                                    previousSlot: previousSlot.timeIntervalSince1970)
    }

    /// 朝のまとめの知らせを頼む直前に呼ぶ。混ぜられるなら題と文に足し、朝の便りの 1 通は取り下げる
    static func fold(into content: UNMutableNotificationContent, briefAt: Date, now: Date = .now) {
        let slot = S38AMorning.nextSlot(after: now)
        guard S79MorningOne.folds(on: S79Settings.isOn(S79Settings.morningOneKey), morningOne: morningOne,
                                  briefAt: briefAt, digestSlot: slot, now: now) else { return }
        let titles = S20Notices.waiting(now: now)
        let defaults = UserDefaults.standard
        defaults.set(briefAt.timeIntervalSince1970, forKey: fireKey)
        defaults.set(now.timeIntervalSince1970, forKey: carriedKey)
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: [NoticeDigestRules.morningID])
        guard !titles.isEmpty else { return }
        content.title = S79MorningOne.title(base: content.title, count: Set(titles).count)
        content.body = S79MorningOne.body(base: content.body, titles: titles)
        Tally.add("s79.morningOne.folded")
    }

    /// 朝のまとめの知らせを取り下げたときに呼ぶ。まだ出ていない分に混ぜていたなら、便りの 1 通に戻す（落とさない）
    static func dropPending(now: Date = .now) {
        guard fireAt > now.timeIntervalSince1970 else { return }
        let defaults = UserDefaults.standard
        defaults.removeObject(forKey: fireKey)
        defaults.removeObject(forKey: carriedKey)
        S20Notices.rearm(now: now)
    }

    /// 便りに題が足されたとき。朝のまとめがこれから出るなら、頼み直して混ぜる
    static func refold() {
        guard S79Settings.isOn(S79Settings.morningOneKey), morningOne else { return }
        Task { @MainActor in await S23Book.pipeline?.scheduleMorningBriefNotice() }
    }
}

// MARK: - 33-6 「届いていません」の 3 つ

enum S79WatchGapBook {
    private static let buildSeenKey = "s79.build.seen"
    private static let buildChangedKey = "s79.build.changedAt"
    private static let mismatchKey = "s79.build.mismatchSince"
    private static let lastKindKey = "s79.gap.lastKind"

    /// iPhone の版が変わったのを見た時刻を覚える（アプリを開いたとき）
    static func notePhoneBuild(now: Date = .now) {
        let defaults = UserDefaults.standard
        let build = AppBuild.current
        let seen = defaults.object(forKey: buildSeenKey) as? Int
        guard seen != build else { return }
        defaults.set(build, forKey: buildSeenKey)
        // 初めて見たとき（入れたばかり・この版が初めて）は、入れ替えとは数えない
        if seen != nil { defaults.set(now, forKey: buildChangedKey) }
    }

    /// 時計の版が iPhone と違うと分かった時刻を覚える（同じになったら忘れる）
    static func noteWatchBuild(_ watch: String?, now: Date = .now) {
        let defaults = UserDefaults.standard
        guard let w = watch.flatMap({ Int($0) }) else { return }
        if w == AppBuild.current {
            defaults.removeObject(forKey: mismatchKey)
        } else if defaults.object(forKey: mismatchKey) == nil {
            defaults.set(now, forKey: mismatchKey)
        }
    }

    /// いまの様子から、どの「届いていません」か。設定が切れていれば、前と同じ（鳴らす 1 つだけ）
    @MainActor
    static func kindNow(now: Date = .now) -> S79WatchGap.Kind {
        guard S79Settings.isOn(S79Settings.gapKindsKey) else { return .notRecording }
        let defaults = UserDefaults.standard
        let swapping = S79WatchGap.swapping(phoneChangedAt: defaults.object(forKey: buildChangedKey) as? Date,
                                            mismatchSince: defaults.object(forKey: mismatchKey) as? Date, now: now)
        let kind = S79WatchGap.kind(holding: S78WatchHold.holdingNow(), pcHolds: S23WatchQuiet.watchSendsDirect(), swapping: swapping)
        // どれになったかは、変わったときだけ数える（区切りのたびに頼み直すので）
        if defaults.string(forKey: lastKindKey) != kind.rawValue {
            defaults.set(kind.rawValue, forKey: lastKindKey)
            Tally.add("s79.gap.to." + kind.rawValue)
        }
        return kind
    }
}

// MARK: - 33-15 危ない時間の待機

@MainActor
enum S79RiskBook {
    private static let sinceKey = "s79.riskStandby.since"
    private static let levelKey = "s79.riskStandby.level"

    /// いま危ない時間か（理由。そうでなければ nil）
    static func reasonNow(now: Date = .now) -> String? {
        S79RiskStandby.reason(phoneBuild: AppBuild.current, watchBuild: S79WatchSeen.build, charging: S79WatchSeen.charging,
                              battery: S79WatchSeen.battery, seenAt: S79WatchSeen.at, now: now)
    }

    /// 電池優先のまま待機させている分と、そのあいだの iPhone の電池の減りを数える（待機を見直すたびに呼ぶ）
    static func note(active: Bool, reason: String?, now: Date = .now) {
        let defaults = UserDefaults.standard
        let since = defaults.double(forKey: sinceKey)
        guard active || since > 0 else { return }
        let level = Double(UIDevice.current.batteryLevel)
        let saved = defaults.object(forKey: levelKey) as? Double ?? -1
        let next = S79RiskStandby.step(since: since, startLevel: saved, active: active, level: level,
                                       now: now.timeIntervalSince1970)
        if since == 0, active { Tally.add("s79.riskStandby.start." + (reason ?? "other")) }
        if next.minutes > 0 { Tally.add("s79.riskStandby.min", next.minutes) }
        // 充電しているあいだの減りは数えない
        if next.dropPct > 0, !Power.isCharging { Tally.add("s79.riskStandby.dropPct", next.dropPct) }
        if next.since > 0 {
            defaults.set(next.since, forKey: sinceKey)
            defaults.set(next.level, forKey: levelKey)
        } else {
            defaults.removeObject(forKey: sinceKey)
            defaults.removeObject(forKey: levelKey)
        }
    }

    /// 設定の画面に出す 1 行（電池優先のまま待機させているときだけ）
    static func statusLine(batteryFirst: Bool) -> String? {
        guard batteryFirst, S79Settings.isOn(S79Settings.riskStandbyKey), let reason = reasonNow() else { return nil }
        let why: String
        switch reason {
        case "version": why = "時計と iPhone の版が違う"
        case "charging": why = "時計が充電中"
        default: why = "時計の電池が少ない"
        }
        return "いまは\(why)ので、電池優先のままでも iPhone を待機させています（時計が止まったら代わりに録れるように）。"
    }
}

// MARK: - 33-28 遅れて届いた日

enum S79LateDayBook {
    private static let arrivalsKey = "s79.lateDay.arrivals"
    private static let redoneKey = "s79.lateDay.redoneOn"

    /// 1 日のまとめを書いたあとの日に、行が届いた（最初と最後の時刻・行の数だけ覚える）
    static func noteArrival(day: String, lines: Int, now: Date = .now) {
        guard lines > 0, S79Settings.isOn(S79Settings.lateSummaryKey) else { return }
        let defaults = UserDefaults.standard
        var all = defaults.dictionary(forKey: arrivalsKey) as? [String: [String: Double]] ?? [:]
        var row = all[day] ?? [:]
        let t = now.timeIntervalSince1970
        if row["first"] == nil { row["first"] = t }
        row["last"] = t
        row["n"] = (row["n"] ?? 0) + Double(lines)
        all[day] = row
        // 古い日は捨てる（14 日分まで）
        for old in all.keys.sorted().dropLast(14) { all[old] = nil }
        defaults.set(all, forKey: arrivalsKey)
    }

    static func decide(day: String, today: String, now: Date = .now) -> S79LateDay.Action {
        let defaults = UserDefaults.standard
        let row = (defaults.dictionary(forKey: arrivalsKey) as? [String: [String: Double]])?[day]
        return S79LateDay.decide(first: row?["first"].map { Date(timeIntervalSince1970: $0) },
                                 last: row?["last"].map { Date(timeIntervalSince1970: $0) },
                                 lines: Int(row?["n"] ?? 0), leftOnWatch: PCDiag.watchUnsent,
                                 redoneOn: defaults.string(forKey: redoneKey), today: today, now: now)
    }

    /// 作り直しを頼んだ（その日の届いた数は数え直す。1 日に頼むのは 1 回まで）
    static func noteRedo(day: String, today: String) {
        let defaults = UserDefaults.standard
        var all = defaults.dictionary(forKey: arrivalsKey) as? [String: [String: Double]] ?? [:]
        all[day] = nil
        defaults.set(all, forKey: arrivalsKey)
        defaults.set(today, forKey: redoneKey)
        Tally.add("s79.lateDay.redo")
    }
}

// MARK: - 33-40 遅れて届いた区切りの印

enum S79StitchBook {
    private static let marksKey = "s79.stitch.marks"
    private static let apartKey = "s79.stitch.apart"
    private static let dayKey = "s79.stitch.day"

    private static func read(_ key: String) -> [String: [Double]] {
        UserDefaults.standard.dictionary(forKey: key) as? [String: [Double]] ?? [:]
    }

    private static func add(_ key: String, day: String, values: [Double]) {
        var all = read(key)
        var list = all[day] ?? []
        for v in values where !list.contains(v) { list.append(v) }
        all[day] = Array(list.suffix(400))
        UserDefaults.standard.set(S79Stitch.pruned(all), forKey: key)
    }

    /// 遅れが届いたので途中で閉じた会話と、遅れて別の会話になった会話の始まりに印を付ける
    static func mark(day: String, starts: [Date]) {
        guard S79Settings.isOn(S79Settings.stitchLateKey) else { return }
        add(marksKey, day: day, values: starts.map(\.timeIntervalSince1970))
    }

    /// 本人が分けた所（後ろの会話の始まり）。ここは機械がつなぎ直さない
    static func keepApart(day: String, start: Date) {
        add(apartKey, day: day, values: [start.timeIntervalSince1970])
    }

    static func marks() -> [String: Set<Double>] { read(marksKey).mapValues { Set($0) } }
    static func apart(_ day: String) -> Set<Double> { Set(read(apartKey)[day] ?? []) }

    /// 今日の夜の分をまだやっていないか（やるなら印を付ける）。夜（22〜6 時）に 1 日 1 回
    static func dueTonight(now: Date = .now, calendar: Calendar = .current) -> Bool {
        guard S79Settings.isOn(S79Settings.stitchLateKey) else { return false }
        let hour = calendar.component(.hour, from: now)
        guard hour >= 22 || hour < 6 else { return false }
        // 0〜6 時は前の日の夜の続きとして数える
        let night = ReviewRules.dayKey(now.addingTimeInterval(-6 * 3600))
        guard UserDefaults.standard.string(forKey: dayKey) != night else { return false }
        UserDefaults.standard.set(night, forKey: dayKey)
        return true
    }
}

// MARK: - 33-12・33-35 で覚えておくもの

@MainActor
final class S79State {
    static let shared = S79State()
    let health = HKHealthStore()
    /// 33-35: 開いたときの 3 分の録音
    var probeTask: Task<Void, Never>?

    static let wakeLastKey = "s79.wake.lastAsked"
    static let wakeCountKey = "s79.wake.count"
    static let wakeRecoveredKey = "s79.wake.recoveredFor"
    static let probeLastKey = "s79.probe.last"
    static let probeCountKey = "s79.probe.count"
}

// MARK: - Pipeline から呼ぶ口

extension Pipeline {
    /// 時計から様子が届くたびに呼ぶ
    func s79WatchState(_ state: PhoneReceiver.WatchState, now: Date = .now) {
        S79WatchSeen.note(state)
        S79WatchGapBook.noteWatchBuild(state.build, now: now)
        // 33-12: 起こしたあと、時計が録音に戻ったか（1 回の起こしにつき 1 回だけ数える）
        let defaults = UserDefaults.standard
        if let asked = defaults.object(forKey: S79State.wakeLastKey) as? Date,
           defaults.double(forKey: S79State.wakeRecoveredKey) != asked.timeIntervalSince1970,
           S79WatchWake.recovered(askedAt: asked, recording: state.recording, at: state.at) {
            defaults.set(asked.timeIntervalSince1970, forKey: S79State.wakeRecoveredKey)
            Tally.add("s79.wake.recovered")
        }
        if state.wanted == true, !state.recording { s79WakeWatchIfNeeded(reason: "state", now: now) }
        // 33-15: 時計の充電・電池・版が変わったら、待機を見直す
        s79RefreshStandby()
    }

    /// アプリを開いたときに呼ぶ
    func s79OnActive(now: Date = .now) {
        S79WatchGapBook.notePhoneBuild(now: now)
        S79AutoQuietBook.checkIfDue(now: now)
        guard UIDevice.current.userInterfaceIdiom != .pad else { return }
        s79WakeWatchIfNeeded(reason: "open", now: now)
        s79RefreshStandby()
        s79OpenProbe(now: now)
    }

    /// 33-12: 時計のアプリが終わっているらしいとき、iPhone から時計のアプリを起こす（設定は初めはオフ）。
    /// 起こせたかは completion で、録音に戻ったかは時計の次の便りで数える（s79.wake.*）
    func s79WakeWatchIfNeeded(reason: String, now: Date = .now) {
        guard S79Settings.isOn(S79Settings.wakeWatchKey), HKHealthStore.isHealthDataAvailable() else { return }
        let defaults = UserDefaults.standard
        let today = ReviewRules.dayKey(now)
        let paired = WCSession.isSupported() && WCSession.default.isPaired
        guard S79WatchWake.shouldWake(on: true, paired: paired, held: recordingHeld,
                                      wanted: S79WatchSeen.wantedRaw, recording: S79WatchSeen.recording, lastSeen: S79WatchSeen.at,
                                      lastAsked: defaults.object(forKey: S79State.wakeLastKey) as? Date,
                                      askedToday: S79Count.today(S79State.wakeCountKey, day: today), now: now,
                                      quiet: S78WatchHold.silenceNow()) else { return }
        defaults.set(now, forKey: S79State.wakeLastKey)
        S79Count.bump(S79State.wakeCountKey, day: today)
        Tally.add("s79.wake.asked")
        Tally.add("s79.wake.asked." + reason)
        let configuration = HKWorkoutConfiguration()
        configuration.activityType = .other
        configuration.locationType = .unknown
        S79State.shared.health.startWatchApp(with: configuration) { ok, _ in
            Tally.add(ok ? "s79.wake.ok" : "s79.wake.failed")
        }
    }

    /// 33-35: アプリを開いたら 3 分（仮）だけ iPhone も録る（時計と比べる 2 つ目の物差し。設定は初めはオフ）
    func s79OpenProbe(now: Date = .now) {
        let defaults = UserDefaults.standard
        let today = ReviewRules.dayKey(now)
        guard S79State.shared.probeTask == nil,
              S79OpenProbe.shouldStart(on: S79Settings.isOn(S79Settings.openProbeKey),
                                       isPad: UIDevice.current.userInterfaceIdiom == .pad,
                                       phoneRecording: isRecording, held: recordingHeld,
                                       watchRecording: S79WatchSeen.recording == true, watchSeenAt: S79WatchSeen.at,
                                       last: defaults.object(forKey: S79State.probeLastKey) as? Date,
                                       countToday: S79Count.today(S79State.probeCountKey, day: today), now: now) else { return }
        defaults.set(now, forKey: S79State.probeLastKey)
        S79Count.bump(S79State.probeCountKey, day: today)
        S79State.shared.probeTask = Task { [weak self] in
            defer { S79State.shared.probeTask = nil }
            guard let self else { return }
            await self.handle(.startRecordingInApp)
            guard self.isRecording else {
                Tally.add("s79.probe.refused")
                return
            }
            Tally.add("s79.probe.started")
            let began = Date.now
            try? await Task.sleep(for: .seconds(S79OpenProbe.seconds))
            // 時計が途切れて iPhone が代わりに録っているところなら、止めない。
            // 試しのあいだに時計が止まると、守4 は「iPhone はもう録っている」で始めないので startedForWatch が立たない。
            // 時計が試しを始めたあとも録っていると分かるときだけ止める（2026-12-14 のレビュー: 前は両方止まる道があった）
            guard self.isRecording, !S21State.shared.startedForWatch,
                  S79WatchSeen.recording == true, (S79WatchSeen.at ?? .distantPast) >= began else {
                Tally.add("s79.probe.kept")
                return
            }
            await self.handle(.stopRecording)
            Tally.add("s79.probe.done")
        }
    }
}
