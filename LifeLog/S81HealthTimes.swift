import Foundation
import HealthKit

/// ヘルスケアの「時刻つき」の値を、1 日 1 ファイルでドライブの「LifeLog/ヘルスケア」に書き出す（s81 の 35-A4。2026-12-19）。
///
/// - 前から入っている読む許可の種類だけを使う（まわりの音の大きさ・イヤホンの音量・ワークアウト・睡眠）。許可は増やさない。
/// - iPhone のマイクは使わない。まわりの音の大きさは、時計が測ってヘルスケアに入れた値を読むだけ。
/// - 書く量は小さくする: まわりの音は 5 分ごとの平均・イヤホンは続いた区間ごと・ワークアウトは種類と始まりと終わり・睡眠は段の区間。
/// - 名前は `lifelog-signals-times-YYYY-MM-DD.json`。母艦の取り込み（Process-HealthInbox.ps1 と s34m-Heal.py）は
///   `lifelog-signals*` を体の記録として読まないので、今の取り込みを乱さない。読むのは母艦の s81-Import-HealthTimes.py。
enum S81HealthTimes {
    /// ここから後の日を書く（ヘルスケアには前の分が残っている。仮）
    static let firstDay = "2026-12-12"
    /// 1 回に書く日数の上限
    static let perRun = 7
    /// 書いた日の印（UserDefaults。体の記録の印とは別）
    static let doneKey = "healthTimesExportedDays"
    /// まわりの音の平均を取る幅（分。仮）
    static let bucketMinutes = 5
    /// イヤホンの音量の記録がこの秒数以内で続いていたら 1 つの区間にまとめる（仮）
    static let mergeGap: TimeInterval = 300

    static func fileName(_ day: String) -> String { "lifelog-signals-times-\(day).json" }

    struct Level: Equatable {
        var at: Date
        var db: Double
    }

    struct HeadphoneSample: Equatable {
        var start: Date
        var end: Date
        var db: Double
    }

    struct Interval: Equatable {
        var start: Date
        var end: Date
        /// 長さで重みをつけた平均（dBA）
        var avgDB: Double
        var maxDB: Double
    }

    struct Workout: Equatable {
        var type: String
        var start: Date
        var end: Date
    }

    struct Stage: Equatable {
        var start: Date
        var end: Date
        /// inBed / awake / asleep / core / deep / rem
        var stage: String
    }

    struct Day: Equatable {
        var day: String
        var environment: [Level] = []
        var headphones: [Interval] = []
        var workouts: [Workout] = []
        var sleepStages: [Stage] = []

        var isEmpty: Bool { environment.isEmpty && headphones.isEmpty && workouts.isEmpty && sleepStages.isEmpty }
    }

    /// 続いているイヤホンの音量の記録を、1 つの区間にまとめる（間が gap 秒以内ならつなぐ。重なりも 1 つに）
    static func mergeIntervals(_ samples: [HeadphoneSample], gap: TimeInterval = mergeGap) -> [Interval] {
        let sorted = samples.filter { $0.end >= $0.start && $0.db.isFinite }.sorted { $0.start < $1.start }
        var out: [Interval] = []
        var weighted = 0.0, total = 0.0
        func close(_ cur: Interval) -> Interval {
            var done = cur
            done.avgDB = total > 0 ? weighted / total : cur.avgDB
            return done
        }
        var current: Interval?
        for s in sorted {
            let length = max(s.end.timeIntervalSince(s.start), 1)
            if var cur = current, s.start.timeIntervalSince(cur.end) <= gap {
                cur.end = max(cur.end, s.end)
                cur.maxDB = max(cur.maxDB, s.db)
                weighted += s.db * length
                total += length
                current = cur
            } else {
                if let cur = current { out.append(close(cur)) }
                current = Interval(start: s.start, end: s.end, avgDB: s.db, maxDB: s.db)
                weighted = s.db * length
                total = length
            }
        }
        if let cur = current { out.append(close(cur)) }
        return out
    }

    static func stageName(_ value: Int) -> String? {
        typealias V = HKCategoryValueSleepAnalysis
        switch value {
        case V.inBed.rawValue: return "inBed"
        case V.awake.rawValue: return "awake"
        case V.asleepUnspecified.rawValue: return "asleep"
        case V.asleepCore.rawValue: return "core"
        case V.asleepDeep.rawValue: return "deep"
        case V.asleepREM.rawValue: return "rem"
        default: return nil
        }
    }

    /// 睡眠の記録から、段ごとの区間にする。時計と iPhone の両方が書くと重なるので、寝ていた長さがいちばん長い記録元の分だけを使う
    /// （HealthLink.sleep と同じ考え方）。from〜to の外は切り、長さ 0 は捨てる
    static func sleepStages(_ samples: [(source: String, value: Int, start: Date, end: Date)], from: Date, to: Date) -> [Stage] {
        typealias V = HKCategoryValueSleepAnalysis
        let asleepValues: Set<Int> = [V.asleepUnspecified.rawValue, V.asleepCore.rawValue, V.asleepDeep.rawValue, V.asleepREM.rawValue]
        func length(_ s: (source: String, value: Int, start: Date, end: Date)) -> TimeInterval {
            max(0, min(s.end, to).timeIntervalSince(max(s.start, from)))
        }
        let bySource = Dictionary(grouping: samples, by: { $0.source })
        var best: [(source: String, value: Int, start: Date, end: Date)] = []
        var bestLength = -1.0
        for key in bySource.keys.sorted() {
            let group = bySource[key] ?? []
            let asleep = group.filter { asleepValues.contains($0.value) }.reduce(0) { $0 + length($1) }
            if asleep > bestLength { best = group; bestLength = asleep }
        }
        return best.compactMap { s -> Stage? in
            guard length(s) > 0, let name = stageName(s.value) else { return nil }
            return Stage(start: max(s.start, from), end: min(s.end, to), stage: name)
        }.sorted { ($0.start, $0.end) < ($1.start, $1.end) }
    }

    /// 母艦が読む形（version 1）。空の項目は書かない
    static func json(_ d: Day, calendar: Calendar = .current) -> Data? {
        func stamp(_ date: Date) -> String { HealthExport.stamp(date, calendar: calendar) }
        func one(_ v: Double) -> Double { (v * 10).rounded() / 10 }
        var object: [String: Any] = ["version": 1, "source": "LifeLog", "day": d.day]
        if !d.environment.isEmpty {
            object["env_db"] = d.environment.map { ["at": stamp($0.at), "db": one($0.db)] as [String: Any] }
        }
        if !d.headphones.isEmpty {
            object["headphone"] = d.headphones.map {
                ["start": stamp($0.start), "end": stamp($0.end), "db": one($0.avgDB), "max": one($0.maxDB)] as [String: Any]
            }
        }
        if !d.workouts.isEmpty {
            object["workouts"] = d.workouts.map { ["type": $0.type, "start": stamp($0.start), "end": stamp($0.end)] }
        }
        if !d.sleepStages.isEmpty {
            object["sleep_stages"] = d.sleepStages.map { ["start": stamp($0.start), "end": stamp($0.end), "stage": $0.stage] }
        }
        return try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    /// 書く日（古い順）。体の記録と同じ「次の日の 0:30 を過ぎた日」まで、まだ書いていない日を limit 日まで
    static func dueDays(now: Date, done: Set<String>, calendar: Calendar = .current) -> [String] {
        HealthExport.dueDays(now: now, done: done, first: firstDay, limit: perRun, calendar: calendar)
    }

    /// 空の日を、ロック中でヘルスケアを読めなかっただけかもしれないので待つか（体の記録と同じ日数。待つ間は印を付けない）
    static func shouldWait(_ d: Day, now: Date, calendar: Calendar = .current) -> Bool {
        guard d.isEmpty, let start = HealthExport.dayDate(d.day, calendar: calendar),
              let limit = calendar.date(byAdding: .day, value: HealthExport.waitForHealthDays + 1, to: start) else { return false }
        return now < limit
    }
}
