import XCTest
import HealthKit
@testable import LifeLog

/// s81 の 35-A4: 時刻つきのヘルスケアの値（作り物の値だけ）
final class S81HealthTimesTests: XCTestCase {
    private var tokyo: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        return c
    }

    private func at(_ d: Int, _ h: Int, _ m: Int = 0) -> Date {
        tokyo.date(from: DateComponents(year: 2026, month: 12, day: d, hour: h, minute: m))!
    }

    func testMergeIntervalsJoinsCloseSamplesAndSplitsFarOnes() {
        let samples = [
            S81HealthTimes.HeadphoneSample(start: at(15, 9, 10), end: at(15, 9, 15), db: 70),
            S81HealthTimes.HeadphoneSample(start: at(15, 9, 0), end: at(15, 9, 5), db: 60),
            S81HealthTimes.HeadphoneSample(start: at(15, 9, 5), end: at(15, 9, 10), db: 80),
            S81HealthTimes.HeadphoneSample(start: at(15, 12, 0), end: at(15, 12, 30), db: 55),
        ]
        let out = S81HealthTimes.mergeIntervals(samples)
        XCTAssertEqual(out.count, 2)
        XCTAssertEqual(out[0].start, at(15, 9, 0))
        XCTAssertEqual(out[0].end, at(15, 9, 15))
        XCTAssertEqual(out[0].avgDB, 70, accuracy: 0.01, "同じ長さの 60・80・70 の平均")
        XCTAssertEqual(out[0].maxDB, 80)
        XCTAssertEqual(out[1].avgDB, 55)
    }

    func testMergeIntervalsEmpty() {
        XCTAssertTrue(S81HealthTimes.mergeIntervals([]).isEmpty)
    }

    func testSleepStagesUsesBestSourceAndClips() {
        typealias V = HKCategoryValueSleepAnalysis
        let from = at(15, 18), to = at(16, 12)
        let samples: [(source: String, value: Int, start: Date, end: Date)] = [
            ("watch", V.inBed.rawValue, at(15, 23), at(16, 7)),
            ("watch", V.asleepCore.rawValue, at(15, 23, 30), at(16, 2)),
            ("watch", V.asleepDeep.rawValue, at(16, 2), at(16, 3)),
            ("watch", V.asleepREM.rawValue, at(16, 3), at(16, 3)),   // 長さ 0 は捨てる
            ("phone", V.asleepUnspecified.rawValue, at(16, 0), at(16, 1)),
        ]
        let out = S81HealthTimes.sleepStages(samples, from: from, to: to)
        XCTAssertEqual(out.map { $0.stage }, ["inBed", "core", "deep"])
        XCTAssertEqual(out[1].start, at(15, 23, 30))
        XCTAssertEqual(S81HealthTimes.sleepStages([], from: from, to: to), [])
    }

    func testJSONShapeAndEmptyOmitted() throws {
        var day = S81HealthTimes.Day(day: "2026-12-15")
        XCTAssertTrue(day.isEmpty)
        day.environment = [.init(at: at(15, 9, 5), db: 61.24)]
        day.headphones = [.init(start: at(15, 9), end: at(15, 9, 15), avgDB: 70.04, maxDB: 80)]
        day.workouts = [.init(type: "ゴルフ", start: at(15, 6), end: at(15, 11))]
        let data = try XCTUnwrap(S81HealthTimes.json(day, calendar: tokyo))
        let root = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(root["version"] as? Int, 1)
        XCTAssertEqual(root["day"] as? String, "2026-12-15")
        let env = try XCTUnwrap(root["env_db"] as? [[String: Any]])
        XCTAssertEqual(env[0]["at"] as? String, "2026-12-15T09:05:00+09:00")
        XCTAssertEqual(env[0]["db"] as? Double, 61.2)
        let hp = try XCTUnwrap(root["headphone"] as? [[String: Any]])
        XCTAssertEqual(hp[0]["max"] as? Double, 80)
        XCTAssertEqual((root["workouts"] as? [[String: Any]])?[0]["type"] as? String, "ゴルフ")
        XCTAssertNil(root["sleep_stages"], "空の項目は書かない")
    }

    func testFileNameDoesNotLookLikeBodyRecordOrSignals() {
        let name = S81HealthTimes.fileName("2026-12-15")
        XCTAssertEqual(name, "lifelog-signals-times-2026-12-15.json")
        XCTAssertFalse(name.hasPrefix("lifelog-health-"), "体の記録の取り込みが拾わない")
        XCTAssertNil(name.range(of: #"^lifelog-signals-\d{4}-\d{2}-\d{2}\.json$"#, options: .regularExpression),
                     "端末の合図の取り込みとも別")
    }

    func testDueDaysAndWait() {
        let due = S81HealthTimes.dueDays(now: at(20, 12), done: ["2026-12-12"], calendar: tokyo)
        XCTAssertEqual(due.first, "2026-12-13")
        XCTAssertEqual(due.last, "2026-12-19")
        let empty = S81HealthTimes.Day(day: "2026-12-15")
        XCTAssertTrue(S81HealthTimes.shouldWait(empty, now: at(16, 1), calendar: tokyo), "空の直近の日は待つ")
        XCTAssertFalse(S81HealthTimes.shouldWait(empty, now: at(20, 1), calendar: tokyo), "3 日すぎたら印を付ける")
        var full = empty
        full.environment = [.init(at: at(15, 9), db: 50)]
        XCTAssertFalse(S81HealthTimes.shouldWait(full, now: at(16, 1), calendar: tokyo))
    }
}
