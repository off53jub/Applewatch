import Contacts
import CoreMotion
import EventKit
import Foundation
import HealthKit
import Observation
import UIKit

/// カレンダーの予定。会話の見出し、聞き取りのヒント（予定名・参加者・場所）、職場かどうかの判断、
/// 1日の「過ごし方」の区切りに使う。iPhone のカレンダーに入っているものはすべて読める
/// （Google カレンダーも、iPhone の設定で Google アカウントを足せば読める）。
@MainActor
@Observable
final class CalendarLink {
    var enabled = UserDefaults.standard.bool(forKey: "calendarOn") {
        didSet { UserDefaults.standard.set(enabled, forKey: "calendarOn") }
    }
    /// 職場の予定が入っているカレンダー（ここの予定の時間は職場とみなす）
    var workCalendars = Set(UserDefaults.standard.stringArray(forKey: "workCalendars") ?? []) {
        didSet { UserDefaults.standard.set(Array(workCalendars), forKey: "workCalendars") }
    }
    /// 使わないカレンダー（家族の共有カレンダーなど、本人の予定ではないもの）
    var ignoredCalendars = Set(UserDefaults.standard.stringArray(forKey: "ignoredCalendars") ?? []) {
        didSet { UserDefaults.standard.set(Array(ignoredCalendars), forKey: "ignoredCalendars") }
    }
    private(set) var authorized = EKEventStore.authorizationStatus(for: .event) == .fullAccess

    struct Event {
        let title: String
        let attendees: [String]
        let isWork: Bool
        var start: Date = .distantPast
        var end: Date = .distantPast
        /// 予定の場所（無ければ nil）
        var location: String? = nil
    }

    @ObservationIgnored private let store = EKEventStore()

    func requestAccess() async {
        authorized = (try? await store.requestFullAccessToEvents()) ?? false
        if authorized { enabled = true }
    }

    var calendars: [EKCalendar] {
        guard authorized else { return [] }
        return store.calendars(for: .event).sorted { $0.title < $1.title }
    }

    /// アカウント（iCloud・Google など）ごとのカレンダー
    var calendarsByAccount: [(account: String, calendars: [EKCalendar])] {
        let groups = Dictionary(grouping: calendars) { $0.source?.title ?? "その他" }
        return groups.map { ($0.key, $0.value) }.sorted { $0.account < $1.account }
    }

    /// Google のアカウントのカレンダーが iPhone に入っているか
    var hasGoogle: Bool {
        calendars.contains { cal in
            let title = cal.source?.title.lowercased() ?? ""
            return title.contains("gmail") || title.contains("google")
        }
    }

    /// 1日の中の予定（終日の予定・使わないカレンダーの予定・12時間より長い予定は除く）。始まりの順。
    func dayEvents(from start: Date, to end: Date) -> [Event] {
        events(from: start, to: end)
            .filter { $0.end.timeIntervalSince($0.start) <= 12 * 3600 }
            .sorted { $0.start < $1.start }
    }

    /// その時間に重なる予定（終日の予定は除く）。いちばん長く重なるものから。
    func events(from start: Date, to end: Date) -> [Event] {
        guard enabled, authorized else { return [] }
        let end = max(end, start.addingTimeInterval(60))
        let use = ignoredCalendars.isEmpty ? nil
            : store.calendars(for: .event).filter { !ignoredCalendars.contains($0.calendarIdentifier) }
        if use?.isEmpty == true { return [] }
        let predicate = store.predicateForEvents(withStart: start, end: end, calendars: use)
        return store.events(matching: predicate)
            .filter { !$0.isAllDay }
            .sorted { overlap($0, start, end) > overlap($1, start, end) }
            .map { e in
                let attendees = (e.attendees ?? []).filter { !$0.isCurrentUser }.compactMap { p -> String? in
                    guard let name = p.name?.trimmingCharacters(in: .whitespaces), !name.isEmpty, !name.contains("@") else { return nil }
                    return name
                }
                let location = e.location?.split(separator: "\n").first
                    .map { String($0).trimmingCharacters(in: .whitespaces) }
                return Event(title: e.title ?? "", attendees: attendees,
                             isWork: workCalendars.contains(e.calendar.calendarIdentifier),
                             start: e.startDate, end: e.endDate,
                             location: location?.isEmpty == false ? location : nil)
            }
    }

    func event(at time: Date) -> Event? { events(from: time, to: time).first }

    /// その日の終日の予定（休みの日の見分けに使う。2026-11-07）。
    /// 祝日のカレンダーは「使わない」にしていても読む。ほかのカレンダーは、使わないカレンダーの予定を除く（家族の休みを本人の休みとみなさないように）。
    func allDayEvents(on day: Date, calendar cal: Calendar = .current) -> [DayOff.AllDay] {
        guard enabled, authorized else { return [] }
        let start = cal.startOfDay(for: day)
        guard let end = cal.date(byAdding: .day, value: 1, to: start) else { return [] }
        let predicate = store.predicateForEvents(withStart: start, end: end, calendars: nil)
        return store.events(matching: predicate)
            .filter { $0.isAllDay && $0.startDate < end && $0.endDate > start }
            .compactMap { e -> DayOff.AllDay? in
                let holiday = DayOff.isHolidayCalendar(e.calendar?.title ?? "")
                if !holiday, let id = e.calendar?.calendarIdentifier, ignoredCalendars.contains(id) { return nil }
                return DayOff.AllDay(title: e.title ?? "", notes: e.notes ?? "", holidayCalendar: holiday)
            }
    }

    /// その時間に職場の予定があれば職場（職場のカレンダーを選んでいなければ nil）
    func context(at time: Date) -> SpeakerLabeler.Context? {
        guard !workCalendars.isEmpty, let event = event(at: time) else { return nil }
        return event.isWork ? .work : nil
    }

    private func overlap(_ e: EKEvent, _ start: Date, _ end: Date) -> TimeInterval {
        min(e.endDate, end).timeIntervalSince(max(e.startDate, start))
    }
}

/// 移動の様子（歩いている・乗り物・止まっている）。iPhone の動きから分かる。
@MainActor
@Observable
final class MotionLink {
    enum Movement: String {
        case stationary, walking, running, cycling, vehicle

        /// 見出しに添える言葉（止まっているときは何も付けない）
        var label: String? {
            switch self {
            case .stationary: nil
            case .walking: "歩きながら"
            case .running: "走りながら"
            case .cycling: "自転車で"
            case .vehicle: "電車・車で"
            }
        }

        /// 録音の無い時間を「過ごし方」に入れるときの名前
        var activityTitle: String? {
            switch self {
            case .stationary: nil
            case .walking: "歩いて移動"
            case .running: "ランニング"
            case .cycling: "自転車で移動"
            case .vehicle: "電車・車で移動"
            }
        }
    }

    var enabled = UserDefaults.standard.bool(forKey: "motionOn") {
        didSet { UserDefaults.standard.set(enabled, forKey: "motionOn") }
    }
    var available: Bool { CMMotionActivityManager.isActivityAvailable() }
    private(set) var authorized = CMMotionActivityManager.authorizationStatus() == .authorized

    @ObservationIgnored private let manager = CMMotionActivityManager()

    /// 許可を聞く（直近の動きを1回読むと聞かれる）
    func requestAccess() async {
        _ = await activities(from: .now.addingTimeInterval(-60), to: .now)
        authorized = CMMotionActivityManager.authorizationStatus() == .authorized
        if authorized { enabled = true }
    }

    /// その時間でいちばん長かった動き。分からなければ nil。
    func movement(from start: Date, to end: Date) async -> Movement? {
        guard enabled, available else { return nil }
        let shares = await shares(from: start, to: end)
        return shares.max { $0.value < $1.value }.map(\.key)
    }

    /// その時間に、止まっていない動き（歩く・乗り物など）が続いたところ。15分以上のものだけ、時刻順。
    func trips(from start: Date, to end: Date) async -> [(start: Date, end: Date, movement: Movement)] {
        guard enabled, available, end > start else { return [] }
        let list = await activities(from: start, to: end)
        var result: [(start: Date, end: Date, movement: Movement)] = []
        for (i, a) in list.enumerated() where a.confidence != .low {
            let from = max(a.startDate, start)
            let to = min(i + 1 < list.count ? list[i + 1].startDate : end, end)
            guard to > from else { continue }
            let kind: Movement? = a.automotive ? .vehicle : a.cycling ? .cycling : a.running ? .running
                : a.walking ? .walking : nil
            guard let kind else { continue }
            // 同じ動きが5分以内に続いていたら、つなげる
            if let last = result.last, last.movement == kind, from.timeIntervalSince(last.end) <= 300 {
                result[result.count - 1].end = to
            } else {
                result.append((from, to, kind))
            }
        }
        return result.filter { $0.end.timeIntervalSince($0.start) >= 15 * 60 }
    }

    /// その時間のうち、止まっていた割合（0〜1）。分からなければ nil。
    func stillness(from start: Date, to end: Date) async -> Double? {
        guard enabled, available else { return nil }
        let shares = await shares(from: start, to: end)
        let total = shares.values.reduce(0, +)
        guard total > 0 else { return nil }
        return (shares[.stationary] ?? 0) / total
    }

    private func shares(from start: Date, to end: Date) async -> [Movement: TimeInterval] {
        let list = await activities(from: start.addingTimeInterval(-600), to: end)
        var result: [Movement: TimeInterval] = [:]
        for (i, a) in list.enumerated() where a.confidence != .low {
            let from = max(a.startDate, start)
            let to = min(i + 1 < list.count ? list[i + 1].startDate : end, end)
            guard to > from else { continue }
            let kind: Movement? = a.automotive ? .vehicle : a.cycling ? .cycling : a.running ? .running
                : a.walking ? .walking : a.stationary ? .stationary : nil
            if let kind { result[kind, default: 0] += to.timeIntervalSince(from) }
        }
        return result
    }

    private func activities(from start: Date, to end: Date) async -> [CMMotionActivity] {
        guard available else { return [] }
        return await withCheckedContinuation { continuation in
            manager.queryActivityStarting(from: start, to: end, to: .main) { list, _ in
                continuation.resume(returning: list ?? [])
            }
        }
    }
}

/// 寝ているあいだ。寝る時間帯に iPhone がずっと止まっていたら、寝ているとみなす。
/// （ヘルスケアの睡眠は、アプリの署名に特別な許可が要り、Sideloadly では入れられないため使わない）
@MainActor
@Observable
final class SleepGuess {
    var enabled = UserDefaults.standard.bool(forKey: "sleepOn") {
        didSet { UserDefaults.standard.set(enabled, forKey: "sleepOn") }
    }
    /// 寝る時間帯（時）。例: 0〜7 なら 0:00〜6:59
    var startHour = UserDefaults.standard.object(forKey: "sleepStart") as? Int ?? 0 {
        didSet { UserDefaults.standard.set(startHour, forKey: "sleepStart") }
    }
    var endHour = UserDefaults.standard.object(forKey: "sleepEnd") as? Int ?? 7 {
        didSet { UserDefaults.standard.set(endHour, forKey: "sleepEnd") }
    }

    func inWindow(_ time: Date) -> Bool {
        let hour = Calendar.current.component(.hour, from: time)
        return startHour <= endHour ? (startHour..<endHour).contains(hour)
            : hour >= startHour || hour < endHour
    }

    /// 寝ていたか。時間帯の中で、動きが分かるときはほとんど止まっていたこと、分からないときは時間帯だけで決める。
    func isAsleep(from start: Date, to end: Date, motion: MotionLink) async -> Bool {
        guard enabled, inWindow(start) else { return false }
        guard let still = await motion.stillness(from: start, to: end) else { return true }
        return still >= 0.9
    }
}

/// ヘルスケア（Apple Watch の睡眠・心拍・歩数）。読むだけで、書かない。
/// 署名にヘルスケアの許可（HealthKit）が要る。署名なしの IPA を Sideloadly で入れたときは使えない（TestFlight で入れると使える）。
@MainActor
@Observable
final class HealthLink {
    var enabled = UserDefaults.standard.bool(forKey: "healthOn") {
        didSet { UserDefaults.standard.set(enabled, forKey: "healthOn") }
    }
    /// 許可を聞いたあとの様子（画面に出す）
    private(set) var note = ""

    @ObservationIgnored private let store = HKHealthStore()

    var available: Bool { HKHealthStore.isHealthDataAvailable() }

    private static let reads: Set<HKObjectType> = [
        HKCategoryType(.sleepAnalysis), HKQuantityType(.heartRate), HKQuantityType(.restingHeartRate), HKQuantityType(.stepCount),
        // 運動（2026-11-19。s18 の 48）: 動いたエネルギー・エクササイズ・立った時間・ワークアウト・歩いた距離
        HKQuantityType(.activeEnergyBurned), HKQuantityType(.appleExerciseTime), HKQuantityType(.appleStandTime),
        HKQuantityType(.distanceWalkingRunning), HKObjectType.workoutType(),
        // 心拍変動（2026-11-21。s19 の 休45。許可が 1 つ増える）
        HKQuantityType(.heartRateVariabilitySDNN),
        // 体重・体脂肪・BMI と体の記録（2026-11-25。s26 の 集1・集2。取り決め K1。許可の画面は 1 回で済む）
        HKQuantityType(.bodyMass), HKQuantityType(.bodyFatPercentage), HKQuantityType(.bodyMassIndex),
        HKQuantityType(.respiratoryRate), HKQuantityType(.oxygenSaturation), HKQuantityType(.appleSleepingWristTemperature),
        HKQuantityType(.vo2Max), HKQuantityType(.flightsClimbed), HKQuantityType(.timeInDaylight),
        HKQuantityType(.environmentalAudioExposure), HKQuantityType(.headphoneAudioExposure),
    ]
    /// 読む種類を足したら上げる（前に許可した人にも、足した種類だけをもう一度聞く。2026-11-19。3 は心拍変動。2026-11-21。
    /// 4 は体重と体の記録。2026-11-25。s26 の 集1・集2）
    static let readsVersion = 4
    static let readsVersionKey = "healthReadsVersion"

    /// 前の版で許可した人に、足した種類だけを 1 回聞く（アプリを開いているときだけ。聞いたら版を覚える）
    func askNewReadsIfNeeded() async {
        guard enabled, available, UserDefaults.standard.integer(forKey: Self.readsVersionKey) < Self.readsVersion,
              UIApplication.shared.applicationState == .active else { return }
        do {
            try await store.requestAuthorization(toShare: [], read: Self.reads)
            UserDefaults.standard.set(Self.readsVersion, forKey: Self.readsVersionKey)
        } catch {
            note = "運動の記録の許可を聞けませんでした: \(error.localizedDescription)"
        }
    }

    func requestAccess() async {
        guard available else {
            note = "この端末ではヘルスケアを使えません。"
            return
        }
        do {
            try await store.requestAuthorization(toShare: [], read: Self.reads)
            enabled = true
            UserDefaults.standard.set(Self.readsVersion, forKey: Self.readsVersionKey)
            note = "許可を聞きました（読む許可は、iPhone の「ヘルスケア」アプリの「共有」で確かめられます）。"
        } catch {
            note = "ヘルスケアを使えませんでした（この入れ方では使えないことがあります。TestFlight で入れると使えます）: \(error.localizedDescription)"
        }
    }

    /// その時間に寝ていたか（睡眠の記録が半分以上重なっていれば寝ていた）。記録が無ければ nil。
    func asleep(from start: Date, to end: Date) async -> Bool? {
        guard enabled, available, end > start else { return nil }
        let samples = await categorySamples(.sleepAnalysis, from: start.addingTimeInterval(-3600), to: end)
        guard !samples.isEmpty else { return nil }
        let asleepValues: Set<Int> = [HKCategoryValueSleepAnalysis.asleepUnspecified.rawValue, HKCategoryValueSleepAnalysis.asleepCore.rawValue,
                                      HKCategoryValueSleepAnalysis.asleepDeep.rawValue, HKCategoryValueSleepAnalysis.asleepREM.rawValue]
        let overlap = samples.filter { asleepValues.contains($0.value) }.reduce(0.0) { total, s in
            total + max(0, min(s.endDate, end).timeIntervalSince(max(s.startDate, start)))
        }
        return overlap >= end.timeIntervalSince(start) / 2
    }

    /// その時間の心拍（平均と最大、1分あたり）。記録が無ければ nil。
    func heartRate(from start: Date, to end: Date) async -> (average: Int, max: Int)? {
        guard enabled, available else { return nil }
        let unit = HKUnit.count().unitDivided(by: .minute())
        let stats = await statistics(.heartRate, from: start, to: end, options: [.discreteAverage, .discreteMax])
        guard let average = stats?.averageQuantity()?.doubleValue(for: unit),
              let max = stats?.maximumQuantity()?.doubleValue(for: unit) else { return nil }
        return (Int(average.rounded()), Int(max.rounded()))
    }

    /// ふだんの心拍（直近7日の安静時心拍の平均）。分からなければ nil。
    func restingHeartRate(before date: Date) async -> Double? {
        guard enabled, available else { return nil }
        let stats = await statistics(.restingHeartRate, from: date.addingTimeInterval(-7 * 86400), to: date, options: .discreteAverage)
        return stats?.averageQuantity()?.doubleValue(for: HKUnit.count().unitDivided(by: .minute()))
    }

    /// 1日の体調の一文（前の晩からの睡眠と、その日の歩数）。どちらも分からなければ nil。
    func dayLine(_ dayStart: Date) async -> String? {
        guard enabled, available else { return nil }
        var parts: [String] = []
        // 前の日の18時から、その日の12時までの睡眠
        let nightFrom = dayStart.addingTimeInterval(-6 * 3600), nightTo = dayStart.addingTimeInterval(12 * 3600)
        let asleepValues: Set<Int> = [HKCategoryValueSleepAnalysis.asleepUnspecified.rawValue, HKCategoryValueSleepAnalysis.asleepCore.rawValue,
                                      HKCategoryValueSleepAnalysis.asleepDeep.rawValue, HKCategoryValueSleepAnalysis.asleepREM.rawValue]
        let sleep = await categorySamples(.sleepAnalysis, from: nightFrom, to: nightTo)
            .filter { asleepValues.contains($0.value) }
            .reduce(0.0) { $0 + max(0, min($1.endDate, nightTo).timeIntervalSince(max($1.startDate, nightFrom))) }
        if sleep > 0 { parts.append("睡眠 \(Int(sleep / 3600))時間\(Int(sleep.truncatingRemainder(dividingBy: 3600) / 60))分") }
        if let steps = await statistics(.stepCount, from: dayStart, to: dayStart.addingTimeInterval(86400), options: .cumulativeSum)?
            .sumQuantity()?.doubleValue(for: .count()), steps > 0 {
            parts.append("歩数 \(Int(steps).formatted())歩")
        }
        return parts.isEmpty ? nil : parts.joined(separator: "・")
    }

    /// 母艦に書き出す1日分（歩数・心拍・安静時心拍と、前の日の18時からその日の12時までの睡眠）。2026-11-08
    func exportDay(_ dayStart: Date, key: String) async -> HealthExport.Day? {
        guard enabled, available else { return nil }
        let dayEnd = dayStart.addingTimeInterval(86400)
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        var day = HealthExport.Day(day: key)
        if let steps = await statistics(.stepCount, from: dayStart, to: dayEnd, options: .cumulativeSum)?
            .sumQuantity()?.doubleValue(for: .count()), steps > 0 {
            day.steps = Int(steps.rounded())
        }
        if let heart = await statistics(.heartRate, from: dayStart, to: dayEnd, options: [.discreteMin, .discreteMax, .discreteAverage]) {
            day.heartMin = heart.minimumQuantity()?.doubleValue(for: perMinute)
            day.heartMax = heart.maximumQuantity()?.doubleValue(for: perMinute)
            day.heartAverage = heart.averageQuantity()?.doubleValue(for: perMinute)
        }
        day.resting = await statistics(.restingHeartRate, from: dayStart, to: dayEnd, options: .discreteAverage)?
            .averageQuantity()?.doubleValue(for: perMinute)
        let nightFrom = dayStart.addingTimeInterval(-6 * 3600), nightTo = dayStart.addingTimeInterval(12 * 3600)
        let samples = await categorySamples(.sleepAnalysis, from: nightFrom, to: nightTo)
        day.sleep = Self.sleep(samples.map { (source: $0.sourceRevision.source.bundleIdentifier, value: $0.value,
                                              start: $0.startDate, end: $0.endDate) }, from: nightFrom, to: nightTo)
        // 運動（2026-11-19。s18 の 48。許可が無ければ空のまま）
        day.activeKcal = await statistics(.activeEnergyBurned, from: dayStart, to: dayEnd, options: .cumulativeSum)?
            .sumQuantity()?.doubleValue(for: .kilocalorie())
        day.exerciseMinutes = await statistics(.appleExerciseTime, from: dayStart, to: dayEnd, options: .cumulativeSum)?
            .sumQuantity()?.doubleValue(for: .minute())
        day.standMinutes = await statistics(.appleStandTime, from: dayStart, to: dayEnd, options: .cumulativeSum)?
            .sumQuantity()?.doubleValue(for: .minute())
        day.workouts = await workouts(from: dayStart, to: dayEnd)
        // 心拍変動（2026-11-21。s19 の 休45。許可が無ければ空のまま）
        let ms = HKUnit.secondUnit(with: .milli)
        if let v = await statistics(.heartRateVariabilitySDNN, from: dayStart, to: dayEnd,
                                    options: [.discreteAverage, .discreteMin, .discreteMax]) {
            day.hrv = v.averageQuantity()?.doubleValue(for: ms)
            day.hrvMin = v.minimumQuantity()?.doubleValue(for: ms)
            day.hrvMax = v.maximumQuantity()?.doubleValue(for: ms)
        }
        await addBodyExtras(&day, dayStart: dayStart, dayEnd: dayEnd, nightFrom: nightFrom, nightTo: nightTo)
        return day
    }

    /// 体重・体脂肪・BMI と体の記録（2026-11-25。s26 の 集1・集2・集3。取り決め K1。許可が無ければ空のまま）。
    /// 体重はヘルスケアに無い日だけ、アプリで入れた体重（ショートカットの「体重を入れる」）を使う
    private func addBodyExtras(_ day: inout HealthExport.Day, dayStart: Date, dayEnd: Date, nightFrom: Date, nightTo: Date) async {
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        day.weightKg = await lastSample(.bodyMass, from: dayStart, to: dayEnd)?.quantity.doubleValue(for: .gramUnit(with: .kilo))
            ?? S26AWeightBook.weight(on: day.day)
        day.bodyFatPercent = await lastSample(.bodyFatPercentage, from: dayStart, to: dayEnd)
            .map { $0.quantity.doubleValue(for: .percent()) * 100 }
        day.bmi = await lastSample(.bodyMassIndex, from: dayStart, to: dayEnd)?.quantity.doubleValue(for: .count())
        day.respiratoryRate = await statistics(.respiratoryRate, from: dayStart, to: dayEnd, options: .discreteAverage)?
            .averageQuantity()?.doubleValue(for: perMinute)
        day.oxygenPercent = await statistics(.oxygenSaturation, from: dayStart, to: dayEnd, options: .discreteAverage)?
            .averageQuantity().map { $0.doubleValue(for: .percent()) * 100 }
        day.wristTempC = await statistics(.appleSleepingWristTemperature, from: nightFrom, to: nightTo, options: .discreteAverage)?
            .averageQuantity()?.doubleValue(for: .degreeCelsius())
        let vo2Unit: HKUnit = HKUnit.literUnit(with: .milli).unitDivided(by: HKUnit.gramUnit(with: .kilo).unitMultiplied(by: .minute()))
        day.vo2Max = await statistics(.vo2Max, from: dayStart, to: dayEnd, options: .discreteAverage)?
            .averageQuantity()?.doubleValue(for: vo2Unit)
        day.flights = await statistics(.flightsClimbed, from: dayStart, to: dayEnd, options: .cumulativeSum)?
            .sumQuantity()?.doubleValue(for: .count())
        day.daylightMinutes = await statistics(.timeInDaylight, from: dayStart, to: dayEnd, options: .cumulativeSum)?
            .sumQuantity()?.doubleValue(for: .minute())
        let dB = HKUnit.decibelAWeightedSoundPressureLevel()
        day.environmentDB = await statistics(.environmentalAudioExposure, from: dayStart, to: dayEnd, options: .discreteAverage)?
            .averageQuantity()?.doubleValue(for: dB)
        day.headphoneDB = await statistics(.headphoneAudioExposure, from: dayStart, to: dayEnd, options: .discreteAverage)?
            .averageQuantity()?.doubleValue(for: dB)
        // せき・いびき（録音の音の種類から数えた数だけ。S26ABook.swift の S26ABodySounds）
        let sounds = S26ABodySounds.counts(on: day.day)
        day.coughs = sounds.coughs
        day.snoreMinutes = sounds.snoreMinutes
    }

    /// その時間のいちばん新しい記録（体重など、その日の最後の値を使うもの）
    private func lastSample(_ id: HKQuantityTypeIdentifier, from start: Date, to end: Date) async -> HKQuantitySample? {
        await withCheckedContinuation { continuation in
            let predicate = HKQuery.predicateForSamples(withStart: start, end: end)
            let sort = NSSortDescriptor(key: HKSampleSortIdentifierEndDate, ascending: false)
            let query = HKSampleQuery(sampleType: HKQuantityType(id), predicate: predicate, limit: 1,
                                      sortDescriptors: [sort]) { _, samples, _ in
                continuation.resume(returning: samples?.first as? HKQuantitySample)
            }
            store.execute(query)
        }
    }

    /// アプリの画面に出す、いちばん新しい体重（30 日以内。ヘルスケアに無ければアプリで入れた体重。2026-11-25。s26 の 集1）
    func latestWeight(now: Date = .now) async -> (kg: Double, at: Date)? {
        if enabled, available, let s = await lastSample(.bodyMass, from: now.addingTimeInterval(-30 * 86400), to: now) {
            return (s.quantity.doubleValue(for: .gramUnit(with: .kilo)), s.endDate)
        }
        return S26AWeightBook.latest()
    }

    /// その時間にゴルフのワークアウトがあったか（2026-11-21。s19 の 休32。スコアを一言の促しに使う）
    func didGolf(from start: Date, to end: Date) async -> Bool {
        guard enabled, available, end > start else { return false }
        return await withCheckedContinuation { continuation in
            let predicate = NSCompoundPredicate(andPredicateWithSubpredicates: [
                HKQuery.predicateForSamples(withStart: start, end: end, options: .strictStartDate),
                HKQuery.predicateForWorkouts(with: .golf),
            ])
            let query = HKSampleQuery(sampleType: HKObjectType.workoutType(), predicate: predicate, limit: 1,
                                      sortDescriptors: nil) { _, samples, _ in
                continuation.resume(returning: !(samples ?? []).isEmpty)
            }
            store.execute(query)
        }
    }

    /// 始まりがその日のワークアウト（種類の名前・時間・エネルギー・距離）
    private func workouts(from start: Date, to end: Date) async -> [HealthExport.Day.Workout] {
        let found: [HKWorkout] = await withCheckedContinuation { continuation in
            let predicate = HKQuery.predicateForSamples(withStart: start, end: end, options: .strictStartDate)
            let query = HKSampleQuery(sampleType: HKObjectType.workoutType(), predicate: predicate, limit: 50,
                                      sortDescriptors: nil) { _, samples, _ in
                continuation.resume(returning: (samples as? [HKWorkout]) ?? [])
            }
            store.execute(query)
        }
        var out: [HealthExport.Day.Workout] = []
        for w in found.sorted(by: { $0.startDate < $1.startDate }) {
            let kcal: Double? = w.statistics(for: HKQuantityType(.activeEnergyBurned))?.sumQuantity()?.doubleValue(for: .kilocalorie())
            let meters: Double? = w.statistics(for: HKQuantityType(.distanceWalkingRunning))?.sumQuantity()?.doubleValue(for: .meter())
            out.append(HealthExport.Day.Workout(name: Self.workoutName(w.workoutActivityType), start: w.startDate, end: w.endDate,
                                                kcal: kcal, km: meters.map { $0 / 1000 }))
        }
        return out
    }

    nonisolated static func workoutName(_ type: HKWorkoutActivityType) -> String {
        switch type {
        case .walking: "ウォーキング"
        case .running: "ランニング"
        case .cycling: "サイクリング"
        case .swimming: "水泳"
        case .hiking: "ハイキング"
        case .traditionalStrengthTraining, .functionalStrengthTraining: "筋トレ"
        case .yoga: "ヨガ"
        case .highIntensityIntervalTraining: "HIIT"
        case .socialDance, .cardioDance: "ダンス"
        case .golf: "ゴルフ"
        default: "運動"
        }
    }

    /// 睡眠の記録から、一晩の睡眠をまとめる。時計と iPhone の両方が書くと重なるので、
    /// 寝ていた長さがいちばん長い記録元（ふつうは時計）の分だけを使う。
    nonisolated static func sleep(_ samples: [(source: String, value: Int, start: Date, end: Date)],
                                  from: Date, to: Date) -> HealthExport.Day.Sleep? {
        typealias V = HKCategoryValueSleepAnalysis
        let asleepValues: Set<Int> = [V.asleepUnspecified.rawValue, V.asleepCore.rawValue, V.asleepDeep.rawValue, V.asleepREM.rawValue]
        func length(_ s: (source: String, value: Int, start: Date, end: Date)) -> TimeInterval {
            max(0, min(s.end, to).timeIntervalSince(max(s.start, from)))
        }
        let bySource = Dictionary(grouping: samples, by: { $0.source })
        let best = bySource.values.max { a, b in
            a.filter { asleepValues.contains($0.value) }.reduce(0) { $0 + length($1) }
                < b.filter { asleepValues.contains($0.value) }.reduce(0) { $0 + length($1) }
        } ?? []
        let asleep = best.filter { asleepValues.contains($0.value) && length($0) > 0 }
        guard let start = asleep.map({ max($0.start, from) }).min(), let end = asleep.map({ min($0.end, to) }).max() else { return nil }
        func total(_ value: V) -> TimeInterval { best.filter { $0.value == value.rawValue }.reduce(0) { $0 + length($1) } }
        let inBed = total(.inBed)
        return HealthExport.Day.Sleep(start: start, end: end, asleep: asleep.reduce(0) { $0 + length($1) },
                                      inBed: inBed > 0 ? inBed : nil, deep: total(.asleepDeep), rem: total(.asleepREM),
                                      core: total(.asleepCore), awake: total(.awake))
    }

    /// 時刻つきの 1 日分（s81 の 35-A4。2026-12-19）。まわりの音の大きさ（時計が測る dB の 5 分ごとの平均）・イヤホンの音量の区間・
    /// ワークアウトの始まりと終わり・睡眠の段（始まり・終わり・段）。読む許可は前から入っている種類だけ（足していない）。
    /// iPhone のマイクは使わない。ヘルスケアの値だけを読む。許可が無ければどれも空のまま
    func exportTimes(_ dayStart: Date, key: String) async -> S81HealthTimes.Day? {
        guard enabled, available else { return nil }
        let dayEnd = dayStart.addingTimeInterval(86400)
        let dB = HKUnit.decibelAWeightedSoundPressureLevel()
        var out = S81HealthTimes.Day(day: key)
        out.environment = await collection(.environmentalAudioExposure, from: dayStart, to: dayEnd, sum: false, unit: dB,
                                           minutes: S81HealthTimes.bucketMinutes).map { S81HealthTimes.Level(at: $0.0, db: $0.1) }
        let headphones: [S81HealthTimes.HeadphoneSample] = await quantitySamples(.headphoneAudioExposure, from: dayStart, to: dayEnd)
            .map { S81HealthTimes.HeadphoneSample(start: $0.startDate, end: $0.endDate, db: $0.quantity.doubleValue(for: dB)) }
        out.headphones = S81HealthTimes.mergeIntervals(headphones)
        out.workouts = await workouts(from: dayStart, to: dayEnd).map { S81HealthTimes.Workout(type: $0.name, start: $0.start, end: $0.end) }
        let nightFrom = dayStart.addingTimeInterval(-6 * 3600), nightTo = dayStart.addingTimeInterval(12 * 3600)
        let sleep = await categorySamples(.sleepAnalysis, from: nightFrom, to: nightTo)
        out.sleepStages = S81HealthTimes.sleepStages(sleep.map { (source: $0.sourceRevision.source.bundleIdentifier, value: $0.value,
                                                                  start: $0.startDate, end: $0.endDate) }, from: nightFrom, to: nightTo)
        return out
    }

    private func quantitySamples(_ id: HKQuantityTypeIdentifier, from start: Date, to end: Date) async -> [HKQuantitySample] {
        await withCheckedContinuation { continuation in
            let predicate = HKQuery.predicateForSamples(withStart: start, end: end)
            let query = HKSampleQuery(sampleType: HKQuantityType(id), predicate: predicate, limit: HKObjectQueryNoLimit,
                                      sortDescriptors: nil) { _, samples, _ in
                continuation.resume(returning: (samples as? [HKQuantitySample]) ?? [])
            }
            store.execute(query)
        }
    }

    /// 1 分ごとの心拍（平均・1分あたり）と歩数（合計）。記録の無い分は入らない（2026-11-15。強化案 52。CoachTension.swift が
    /// 家の PC の POST /health/hr に送る。読む許可は前からの心拍・歩数のまま）
    func minuteSeries(from start: Date, to end: Date) async -> (heart: [(Date, Double)], steps: [(Date, Double)]) {
        guard enabled, available, end > start else { return ([], []) }
        let perMinute: HKUnit = HKUnit.count().unitDivided(by: .minute())
        let heart: [(Date, Double)] = await collection(.heartRate, from: start, to: end, sum: false, unit: perMinute)
        let steps: [(Date, Double)] = await collection(.stepCount, from: start, to: end, sum: true, unit: .count())
        return (heart, steps)
    }

    private func collection(_ id: HKQuantityTypeIdentifier, from start: Date, to end: Date, sum: Bool,
                            unit: HKUnit, minutes: Int = 1) async -> [(Date, Double)] {
        await withCheckedContinuation { continuation in
            let predicate = HKQuery.predicateForSamples(withStart: start, end: end)
            let options: HKStatisticsOptions = sum ? .cumulativeSum : .discreteAverage
            let query = HKStatisticsCollectionQuery(quantityType: HKQuantityType(id), quantitySamplePredicate: predicate,
                                                    options: options, anchorDate: start,
                                                    intervalComponents: DateComponents(minute: minutes))
            query.initialResultsHandler = { _, results, _ in
                var out: [(Date, Double)] = []
                results?.enumerateStatistics(from: start, to: end) { stats, _ in
                    let quantity: HKQuantity? = sum ? stats.sumQuantity() : stats.averageQuantity()
                    if let value = quantity?.doubleValue(for: unit) { out.append((stats.startDate, value)) }
                }
                continuation.resume(returning: out)
            }
            store.execute(query)
        }
    }

    private func categorySamples(_ id: HKCategoryTypeIdentifier, from start: Date, to end: Date) async -> [HKCategorySample] {
        await withCheckedContinuation { continuation in
            let predicate = HKQuery.predicateForSamples(withStart: start, end: end)
            let query = HKSampleQuery(sampleType: HKCategoryType(id), predicate: predicate, limit: HKObjectQueryNoLimit,
                                      sortDescriptors: nil) { _, samples, _ in
                continuation.resume(returning: (samples as? [HKCategorySample]) ?? [])
            }
            store.execute(query)
        }
    }

    private func statistics(_ id: HKQuantityTypeIdentifier, from start: Date, to end: Date,
                            options: HKStatisticsOptions) async -> HKStatistics? {
        await withCheckedContinuation { continuation in
            let predicate = HKQuery.predicateForSamples(withStart: start, end: end)
            let query = HKStatisticsQuery(quantityType: HKQuantityType(id), quantitySamplePredicate: predicate,
                                          options: options) { _, stats, _ in
                continuation.resume(returning: stats)
            }
            store.execute(query)
        }
    }
}

/// 連絡先の名前。会話で「さいとうさん」「斉藤さん」と呼ばれた名前と読みが同じ人を連絡先から探し、
/// 連絡先の書き方（「齋藤」など）を聞き取りと誤変換直しのヒントにする。
/// 連絡先をまるごと外に送ることはしない。会話に出てきた名前と読みが合った人の名前だけを、ヒントとして使う。
@MainActor
@Observable
final class ContactsLink {
    var enabled = UserDefaults.standard.bool(forKey: "contactsOn") {
        didSet {
            UserDefaults.standard.set(enabled, forKey: "contactsOn")
            names = nil
        }
    }
    private(set) var authorized = ContactsLink.isAuthorized

    /// 読み込んだ名前の数（画面に出す）
    private(set) var count = 0

    struct Name: Sendable {
        /// 連絡先の書き方
        let written: String
        /// 読み（ローマ字。長音はそろえてある）
        let reading: String
    }

    @ObservationIgnored private var names: [Name]?
    @ObservationIgnored private var loadedAt = Date.distantPast

    nonisolated private static var isAuthorized: Bool {
        let status = CNContactStore.authorizationStatus(for: .contacts)
        return status == .authorized || status == .limited
    }

    func requestAccess() async {
        _ = try? await CNContactStore().requestAccess(for: .contacts)
        authorized = Self.isAuthorized
        if authorized { enabled = true }
    }

    /// 呼ばれ方の後ろに付く言葉
    nonisolated static let honorifics = ["さん", "くん", "君", "ちゃん", "さま", "様", "先生", "先輩", "氏", "部長", "課長", "社長"]

    /// 文の中で「〇〇さん」などと呼ばれた名前のうち、読みが連絡先の人の姓・名と同じものの、連絡先での書き方。
    func mentioned(in texts: [String]) async -> [String] {
        // 人の名前の読みの辞書（人のページの名前と別名・予定の相手。2026-11-25。s26 の 聞12。S26ABook.swift）は、連絡先が使えなくても引く
        let extra = S26ANameDict.shared.names
        guard (enabled && authorized) || !extra.isEmpty else { return [] }
        let called = Set(texts.flatMap { Self.called(in: $0) }.map(Self.reading).filter { $0.count >= 2 })
        guard !called.isEmpty else { return [] }
        let names = enabled && authorized ? await load() : []
        var result: [String] = []
        for name in names + extra where called.contains(name.reading) && !result.contains(name.written) {
            result.append(name.written)
            if result.count >= 8 { break }
        }
        return result
    }

    /// 連絡先の姓・名・ニックネームと、その読み。6時間ごとに読み直す。
    private func load() async -> [Name] {
        if let names, loadedAt.timeIntervalSinceNow > -6 * 3600 { return names }
        let loaded = await Task.detached(priority: .utility) { () -> [Name] in
            let keys = [CNContactFamilyNameKey, CNContactGivenNameKey, CNContactPhoneticFamilyNameKey,
                        CNContactPhoneticGivenNameKey, CNContactNicknameKey] as [CNKeyDescriptor]
            var result: [Name] = []
            var seen = Set<String>()
            func add(_ written: String, _ phonetic: String) {
                let written = written.trimmingCharacters(in: .whitespaces)
                guard !written.isEmpty, written.count <= 8 else { return }
                // ふりがなが無ければ、書き方から読みを推し量る
                let reading = ContactsLink.reading(phonetic.isEmpty ? written : phonetic)
                guard reading.count >= 2, seen.insert(written + "|" + reading).inserted else { return }
                result.append(Name(written: written, reading: reading))
            }
            let request = CNContactFetchRequest(keysToFetch: keys)
            try? CNContactStore().enumerateContacts(with: request) { contact, _ in
                add(contact.familyName, contact.phoneticFamilyName)
                add(contact.givenName, contact.phoneticGivenName)
                add(contact.nickname, "")
            }
            return result
        }.value
        names = loaded
        loadedAt = .now
        count = loaded.count
        return loaded
    }

    /// 文の中の「〇〇さん」などの〇〇（ひらがなも含む）
    nonisolated static func called(in text: String) -> [String] {
        let string = text as CFString
        guard let tokenizer = CFStringTokenizerCreate(nil, string, CFRange(location: 0, length: CFStringGetLength(string)),
                                                      kCFStringTokenizerUnitWord, Locale(identifier: "ja_JP") as CFLocale)
        else { return [] }
        var tokens: [String] = []
        while CFStringTokenizerAdvanceToNextToken(tokenizer) != [] {
            let r = CFStringTokenizerGetCurrentTokenRange(tokenizer)
            tokens.append((text as NSString).substring(with: NSRange(location: r.location, length: r.length)))
        }
        var names: [String] = []
        for (i, token) in tokens.enumerated() {
            for suffix in honorifics {
                var name: String?
                if token == suffix, i > 0 {
                    name = tokens[i - 1]
                } else if token.hasSuffix(suffix), token.count > suffix.count {
                    name = String(token.dropLast(suffix.count))
                }
                if let name, (1...8).contains(name.count), !names.contains(name),
                   name.unicodeScalars.allSatisfy({ $0.properties.isAlphabetic }) {
                    names.append(name)
                }
            }
        }
        return names
    }

    /// 名前の読み（ローマ字）。「さとう」「サトウ」「佐藤」が同じになるよう、長音（ou・oo・uu）をそろえる。
    nonisolated static func reading(_ text: String) -> String {
        var r = TranscriptCheck.reading(text)
        for (long, short) in [("ou", "o"), ("oo", "o"), ("uu", "u")] {
            r = r.replacingOccurrences(of: long, with: short)
        }
        return r
    }
}
