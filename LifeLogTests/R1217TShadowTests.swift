import XCTest
@testable import LifeLog

/// 2026-12-17（続きC・R1217TShadow.swift）: 夜の整理の影の試し。数えるだけ。番号・名前は作り物
final class R1217TShadowTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_797_000_000)

    private func voice(_ v: [Float]) -> SpeakerLabeler.Voice {
        let n = v.reduce(Float(0)) { $0 + $1 * $1 }.squareRoot()
        return SpeakerLabeler.Voice(embedding: v.map { $0 / n }, pinned: false, added: t0, model: SpeakerLabeler.model)
    }

    private func person(_ id: String, name: String? = nil, _ v: [Float], seconds: Double = 60,
                        updated: Date? = nil) -> SpeakerLabeler.Person {
        SpeakerLabeler.Person(id: id, name: name, context: nil, voices: [voice(v)], seconds: seconds,
                              lastHeard: t0, updated: updated)
    }

    /// 近さ（1 - cos）がおよそ d になる 2 次元の向き
    private func at(_ d: Float) -> [Float] {
        let angle = acos(1 - d)
        return [cos(angle), sin(angle)]
    }

    private func pool(_ people: [SpeakerLabeler.Person], skip: Set<String> = []) -> [R1217TRules.Voice] {
        let lines = Dictionary(uniqueKeysWithValues: people.map { ($0.id, 50) })
        return R1217TRules.pool(people, lines: lines, skip: skip, now: t0).pool
    }

    private func plaud(_ keys: [String: Int]) -> R1217TRules.Profile {
        R1217TRules.Profile(scenes: [:], plaud: keys)
    }

    // MARK: 切のとき

    func testOffUnlessTheHomePCSaysSo() {
        XCTAssertFalse(R1217TRules.isOn(features: []))
        XCTAssertFalse(R1217TRules.isOn(features: ["canonical", "voicesplit"]))
        XCTAssertTrue(R1217TRules.isOn(features: ["tidyshadow"]))
    }

    // MARK: 見る声

    func testPoolLeavesOutNamedTouchedAndSplitVoices() {
        let people = [
            person(SpeakerLabeler.selfID, [1, 0]),
            person("1", name: "はなこ", [1, 0]),
            person("u1", [1, 0], seconds: 10),
            person("u2", [1, 0], seconds: 20, updated: t0),   // 手で直した声
            person("u3", [1, 0], seconds: 30),                // 2 人に分けた声
            person("u4", [1, 0], seconds: 40),
        ]
        let made = R1217TRules.pool(people, lines: Dictionary(uniqueKeysWithValues: people.map { ($0.id, 50) }),
                                    skip: ["u3"], now: t0)
        XCTAssertEqual(made.pool.map(\.id), ["u1", "u4"])
        XCTAssertEqual(made.skipped, 1)
    }

    // MARK: PLAUD と場面

    func testPlaudAgreement() {
        let a = plaud(["2026-01-05|3|Speaker 1": 4])
        let b = plaud(["2026-01-05|3|Speaker 1": 2])
        let c = plaud(["2026-01-05|3|Speaker 2": 5])
        let d = plaud(["2026-01-06|3|Speaker 1": 5])
        let thin = plaud(["2026-01-05|3|Speaker 1": 1])
        XCTAssertEqual(R1217TRules.plaud(a, b), .same)
        XCTAssertEqual(R1217TRules.plaud(a, c), .different)
        XCTAssertEqual(R1217TRules.plaud(a, d), .unknown)        // 別の日の同じ名札は別の話し手かもしれない
        XCTAssertEqual(R1217TRules.plaud(a, thin), .unknown)     // 1 行だけでは話し手とみなさない
        XCTAssertEqual(R1217TRules.plaud(nil, a), .unknown)
    }

    func testMainSceneNeedsEnoughLinesAndAShare() {
        XCTAssertNil(R1217TRules.mainScene(R1217TRules.Profile(scenes: ["home": 2], plaud: [:])))
        XCTAssertEqual(R1217TRules.mainScene(R1217TRules.Profile(scenes: ["home-night": 7, "home": 3], plaud: [:])), "home-night")
        XCTAssertNil(R1217TRules.mainScene(R1217TRules.Profile(scenes: ["home": 5, "out": 5], plaud: [:])))
    }

    func testSceneKinds() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        let night = calendar.date(from: DateComponents(year: 2026, month: 1, day: 5, hour: 23))!
        let noon = calendar.date(from: DateComponents(year: 2026, month: 1, day: 5, hour: 12))!
        XCTAssertEqual(R1217TRules.scene(place: "自宅", media: nil, start: night, calendar: calendar), "home-night")
        XCTAssertEqual(R1217TRules.scene(place: "自宅", media: nil, start: noon, calendar: calendar), "home")
        XCTAssertEqual(R1217TRules.scene(place: "てすと駅", media: nil, start: noon, calendar: calendar), "out")
        XCTAssertEqual(R1217TRules.scene(place: "自宅", media: "テレビ", start: noon, calendar: calendar), "media")
        XCTAssertNil(R1217TRules.scene(place: nil, media: nil, start: noon, calendar: calendar))
    }

    func testCanonicalUsesOnlyLinesWhoseSpeakerCameFromAnAppLine() {
        let body = """
        {"available": true, "day": "2026-01-05", "lines": [
          {"time": "10:00:00", "source": "plaud", "speaker": "人物11", "speaker_id": "11", "speaker_how": "line", "plaud_speaker": "Speaker 1", "text": "a"},
          {"time": "10:00:05", "source": "plaud", "speaker": "人物11", "speaker_id": "11", "speaker_how": "line", "plaud_speaker": "Speaker 1", "text": "b"},
          {"time": "10:00:09", "source": "plaud", "speaker": "人物12", "speaker_id": "12", "speaker_how": "turn", "plaud_speaker": "Speaker 1", "text": "c"},
          {"time": "10:00:12", "source": "app", "speaker": "人物13", "speaker_id": "13", "speaker_how": "app", "text": "d"},
          {"time": 5, "source": "plaud"}
        ]}
        """
        var profiles: [String: R1217TRules.Profile] = [:]
        XCTAssertEqual(R1217TRules.addPlaud(Data(body.utf8), day: "2026-01-05", into: &profiles), 2)
        XCTAssertEqual(profiles["11"]?.plaud["2026-01-05|3|Speaker 1"], 2)
        XCTAssertNil(profiles["12"])
        XCTAssertNil(profiles["13"])
        XCTAssertEqual(R1217TRules.addPlaud(Data(body.utf8), day: "2026-01-06", into: &profiles), 0)   // 違う日の答え
    }

    // MARK: 数える

    func testLooseLineCountsOnlyWhenPlaudOrSceneAgrees() {
        let people = [
            person("u1", at(0), seconds: 10),
            person("u2", at(0.28), seconds: 20),
        ]
        let p = pool(people)
        let none = R1217TRules.count(p, apart: [], profiles: [:])
        XCTAssertEqual(none.strict, 0)
        XCTAssertEqual(none.loose, 1)
        XCTAssertEqual(none.looseEligible, 0)
        XCTAssertEqual(none.mergesNow, 0)
        XCTAssertEqual(none.mergesShadow, 0)
        let same = R1217TRules.count(p, apart: [], profiles: ["u1": plaud(["d|1|S1": 3]), "u2": plaud(["d|1|S1": 3])])
        XCTAssertEqual(same.loosePlaudSame, 1)
        XCTAssertEqual(same.mergesShadow, 1)
        XCTAssertEqual(same.mergesNow, 0)
        // 場面が同じでも、PLAUD が別の話し手と言っていれば数えない
        let home = ["home-night": 5]
        let differ = R1217TRules.count(p, apart: [], profiles: [
            "u1": R1217TRules.Profile(scenes: home, plaud: ["d|1|S1": 3]),
            "u2": R1217TRules.Profile(scenes: home, plaud: ["d|1|S2": 3]),
        ])
        XCTAssertEqual(differ.looseSceneSame, 1)
        XCTAssertEqual(differ.loosePlaudDifferent, 1)
        XCTAssertEqual(differ.mergesShadow, 0)
        let scene = R1217TRules.count(p, apart: [], profiles: [
            "u1": R1217TRules.Profile(scenes: home, plaud: [:]),
            "u2": R1217TRules.Profile(scenes: home, plaud: [:]),
        ])
        XCTAssertEqual(scene.mergesShadow, 1)
    }

    func testVoicesHeardTogetherAreNeverCountedAsMerges() {
        let p = pool([person("u1", at(0), seconds: 10), person("u2", at(0.1), seconds: 20)])
        let c = R1217TRules.count(p, apart: [["u1", "u2"]], profiles: ["u1": plaud(["d|1|S1": 3]), "u2": plaud(["d|1|S1": 3])])
        XCTAssertEqual(c.apartClose, 1)
        XCTAssertEqual(c.strict, 0)
        XCTAssertEqual(c.mergesNow, 0)
        XCTAssertEqual(c.mergesShadow, 0)
    }

    func testStrictPairsCountBothWaysAndFarPairsNotAtAll() {
        let p = pool([person("u1", at(0), seconds: 10), person("u2", at(0.1), seconds: 20), person("u3", at(0.9), seconds: 30)])
        let c = R1217TRules.count(p, apart: [], profiles: [:])
        XCTAssertEqual(c.voices, 3)
        XCTAssertEqual(c.strict, 1)
        XCTAssertEqual(c.loose, 0)
        XCTAssertEqual(c.mergesNow, 1)
        XCTAssertEqual(c.mergesShadow, 1)
    }

    func testGreedyDoesNotMergeIntoAVoiceThatWasMergedAway() {
        // 0→1、1→2 の組: 1 はまとめた先なので、1→2 はまとめない（夜の整理と同じ）
        let edges: [Int: [R1217TRules.Edge]] = [0: [.init(target: 1, distance: 0.1)], 1: [.init(target: 2, distance: 0.1)]]
        XCTAssertEqual(R1217TRules.greedy(3, edges), 1)
    }

    func testTallyNamesAreFixed() {
        let names = R1217TRules.tallies(R1217TRules.Counts(), plaudLines: 0).map { $0.0 }
        XCTAssertEqual(names.first, "r1217t.ran")
        XCTAssertTrue(names.allSatisfy { $0.hasPrefix("r1217t.") })
        XCTAssertEqual(Set(names).count, names.count)
    }
}
