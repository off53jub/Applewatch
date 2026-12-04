import XCTest
@testable import LifeLog

/// s58: iPhone と iPad で同じ人を同じ人物N に（S58PeerVoices.swift）。人・声はすべて作りもの
final class S58PeerVoicesTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_796_000_000)

    private func unit(_ v: [Float]) -> [Float] {
        let n = sqrt(v.reduce(0) { $0 + $1 * $1 })
        return v.map { $0 / n }
    }

    private func voice(_ v: [Float], pinned: Bool = false, at offset: TimeInterval = 0,
                       model: String? = SpeakerLabeler.model) -> SpeakerLabeler.Voice {
        SpeakerLabeler.Voice(embedding: unit(v), pinned: pinned, added: t0.addingTimeInterval(offset), model: model)
    }

    private func person(_ id: String, name: String? = nil, voices: [SpeakerLabeler.Voice] = [],
                        peer: [SpeakerLabeler.Voice]? = nil, seconds: Double = 60, heard: Date? = nil,
                        context: SpeakerLabeler.Context? = nil, hidden: Bool? = nil, updated: Date? = nil) -> SpeakerLabeler.Person {
        var p = SpeakerLabeler.Person(id: id, name: name, context: context, voices: voices, seconds: seconds,
                                      lastHeard: heard ?? t0, updated: updated, hidden: hidden)
        p.peerVoices = peer
        return p
    }

    private func isPadNumber(_ id: String) -> Bool { (Int(id) ?? 0) >= 100_000 }

    // MARK: - 渡す

    func testPickTakesNewestAutoVoicesOfCurrentModel() {
        let voices = [
            voice([1, 0, 0], at: 1), voice([1, 0.1, 0], at: 2), voice([1, 0.2, 0], at: 3), voice([1, 0.3, 0], at: 4),
            voice([0, 1, 0], pinned: true, at: 9), voice([0, 0, 1], at: 10, model: "old-model"),
        ]
        let picked = S58PeerVoices.pick(voices)
        XCTAssertEqual(picked.count, S58PeerVoices.perPerson)
        XCTAssertEqual(picked.map(\.added), [4, 3, 2].map { t0.addingTimeInterval($0) }, "新しい自動の声から")
        XCTAssertFalse(picked.contains { $0.pinned }, "登録の声は今までどおり voices で渡す")
    }

    func testSharedIDsOnlyRecentUnnamedPeopleWithEnoughSpeech() {
        let now = t0.addingTimeInterval(86400)
        let people = [
            person("3", voices: [voice([1, 0, 0])], seconds: 60),
            person("4", name: "見本 一郎", voices: [voice([1, 0, 0])], seconds: 600),
            person(SpeakerLabeler.selfID, voices: [voice([0, 1, 0])], seconds: 6000),
            person("5", voices: [voice([1, 0, 0])], seconds: 3),
            person("6", voices: [voice([1, 0, 0])], seconds: 60, heard: t0.addingTimeInterval(-30 * 86400)),
            person("7", voices: [voice([1, 0, 0], pinned: true)], seconds: 60),
        ]
        XCTAssertEqual(S58PeerVoices.sharedIDs(people, now: now), ["3"],
                       "名前のある人・自分・短い人・前の人・自動の声が無い人は渡さない")
    }

    func testOldSyncPersonWithoutSharedStillDecodes() throws {
        let old = """
        {"id":"12","name":null,"voices":[],"seconds":60,"lastHeard":0,"samples":[],"updated":null}
        """
        let p = try JSONDecoder().decode(SpeakerLabeler.SyncPerson.self, from: Data(old.utf8))
        XCTAssertNil(p.shared)
        XCTAssertNil(SpeakerLabeler.sharedVoices(p))
    }

    func testSharedVoicesRoundTrip() throws {
        let e = unit([0.6, 0.8, 0])
        let data = e.withUnsafeBufferPointer { Data(buffer: $0) }
        let sp = SpeakerLabeler.SyncPerson(id: "12", name: nil, context: nil, voices: [], seconds: 60, lastHeard: t0,
                                           samples: [], updated: nil,
                                           shared: [SpeakerLabeler.SyncVoice(embedding: data, added: t0, model: SpeakerLabeler.model)])
        let decoded = try JSONDecoder().decode(SpeakerLabeler.SyncPerson.self, from: JSONEncoder().encode(sp))
        let voices = try XCTUnwrap(SpeakerLabeler.sharedVoices(decoded))
        XCTAssertEqual(voices.count, 1)
        XCTAssertEqual(voices[0].embedding, e)
        XCTAssertFalse(voices[0].pinned, "相手の声は登録の声にしない")
    }

    // MARK: - 受け取る・比べる

    func testReceivedKeepsNewestOnlyForUnnamed() {
        let many = (0..<10).map { voice([1, Float($0) * 0.01, 0], at: TimeInterval($0)) }
        let kept = S58PeerVoices.received(many, for: person("12"))
        XCTAssertEqual(kept?.count, S58PeerVoices.keepPeer)
        XCTAssertEqual(kept?.first?.added, t0.addingTimeInterval(9))
        XCTAssertNil(S58PeerVoices.received(many, for: person("4", name: "見本 一郎")), "名前のある人には持たない")
        XCTAssertNil(S58PeerVoices.received(many, for: person(SpeakerLabeler.selfID)), "自分には持たない")
        XCTAssertNil(S58PeerVoices.received(nil, for: person("12")))
    }

    func testPeerDistanceIsStricterAndCanBeTurnedOff() throws {
        let p = person("12", peer: [voice([1, 0, 0])])
        let d = try XCTUnwrap(S58PeerVoices.peerDistance(unit([1, 0, 0]), to: p, on: true))
        XCTAssertEqual(d, S58PeerVoices.penalty, accuracy: 1e-5, "同じ声でも相手のマイクの分だけ厳しめ")
        XCTAssertNil(S58PeerVoices.peerDistance(unit([1, 0, 0]), to: p, on: false), "切れば比べない")
        let named = person("4", name: "見本 一郎", peer: [voice([1, 0, 0])])
        XCTAssertNil(S58PeerVoices.peerDistance(unit([1, 0, 0]), to: named, on: true), "名前のある人の当て方は変えない")
    }

    func testSwitchesDefaultOn() {
        let defaults = UserDefaults(suiteName: "S58PeerVoicesTests")!
        defaults.removePersistentDomain(forName: "S58PeerVoicesTests")
        XCTAssertTrue(S58PeerVoices.isOn(S58PeerVoices.onKey, defaults: defaults))
        defaults.set(false, forKey: S58PeerVoices.mergeKey)
        XCTAssertFalse(S58PeerVoices.isOn(S58PeerVoices.mergeKey, defaults: defaults))
        defaults.removePersistentDomain(forName: "S58PeerVoicesTests")
    }

    // MARK: - iPad の夜の寄せ

    private let a: [Float] = [1, 0, 0, 0], a2: [Float] = [1, 0.05, 0, 0]
    private let b: [Float] = [0, 1, 0, 0], c: [Float] = [0, 0, 1, 0]

    func testMergesPadNumberIntoPhoneNumberWithSameVoice() {
        let people = [
            person("100001", voices: [voice(a), voice(a2)]),
            person("23", peer: [voice(a), voice(a2, at: 1)]),
            person("24", peer: [voice(b), voice(b, at: 1)]),
            person(SpeakerLabeler.selfID, voices: [voice(c, pinned: true)]),
        ]
        let plan = S58PeerVoices.mergePlan(people, isOwn: isPadNumber, keep: [], apart: [], limit: 0.30)
        XCTAssertEqual(plan.map { "\($0.source)>\($0.target)" }, ["100001>23"])
    }

    func testNeverMergesIntoNamedPeopleOrSelf() {
        let people = [
            person("100001", voices: [voice(a), voice(a2)]),
            person("4", name: "見本 一郎", voices: [voice(a, pinned: true)], peer: [voice(a), voice(a2)]),
            person(SpeakerLabeler.selfID, voices: [voice(a2, pinned: true)]),
        ]
        XCTAssertTrue(S58PeerVoices.mergePlan(people, isOwn: isPadNumber, keep: [], apart: [], limit: 0.30).isEmpty)
    }

    func testSkipsWhenANamedPersonIsAlmostAsClose() {
        let people = [
            person("100001", voices: [voice(a), voice(a2)]),
            person("23", peer: [voice(a), voice(a2, at: 1)]),
            person("4", name: "見本 一郎", voices: [voice(a2, pinned: true)]),
        ]
        XCTAssertTrue(S58PeerVoices.mergePlan(people, isOwn: isPadNumber, keep: [], apart: [], limit: 0.30).isEmpty,
                      "名前のある人とも同じくらい近ければ寄せない")
    }

    func testSkipsApartFarTouchedKeptAndOtherContext() {
        func plan(source: SpeakerLabeler.Person, target: SpeakerLabeler.Person, keep: Set<String> = [],
                  apart: Set<[String]> = []) -> Int {
            S58PeerVoices.mergePlan([source, target], isOwn: isPadNumber, keep: keep, apart: apart, limit: 0.30).count
        }
        let source = person("100001", voices: [voice(a), voice(a2)])
        let target = person("23", peer: [voice(a), voice(a2, at: 1)])
        XCTAssertEqual(plan(source: source, target: target), 1)
        XCTAssertEqual(plan(source: source, target: target, apart: [["100001", "23"]]), 0, "同じ区切りで別の声とされた 2 人")
        XCTAssertEqual(plan(source: source, target: person("23", peer: [voice(b), voice(b, at: 1)])), 0, "声が遠い")
        XCTAssertEqual(plan(source: person("100001", voices: [voice(a), voice(a2)], updated: t0), target: target), 0,
                       "手で変えた人物N は寄せない")
        XCTAssertEqual(plan(source: source, target: target, keep: ["23"]), 0, "まとめた記録のある人には触らない")
        XCTAssertEqual(plan(source: person("100001", voices: [voice(a), voice(a2)], context: .work),
                            target: person("23", peer: [voice(a), voice(a2, at: 1)], context: .other)), 0, "場が違う")
        XCTAssertEqual(plan(source: person("100001", voices: [voice(a)]), target: target), 0, "声が 1 つだけ")
        XCTAssertEqual(plan(source: source, target: person("23", peer: [voice(a)])), 0, "相手の声が 1 つだけ")
        XCTAssertEqual(plan(source: source, target: person("23", peer: [voice(a), voice(a2)], hidden: true)), 0,
                       "記録に出さない人")
    }

    func testPhoneDoesNotMergeItsOwnNumbersIntoPadNumbers() {
        // iPhone から見ると、自分の番号は 100000 より小さい。寄せるのは iPad だけ（呼ぶ側が iPad のときだけ）だが、
        // 決まり自体も「自分の番号 → 相手の番号」の向きしか作らない
        let people = [
            person("23", voices: [voice(a), voice(a2)]),
            person("100001", peer: [voice(a), voice(a2, at: 1)]),
        ]
        let phonePlan = S58PeerVoices.mergePlan(people, isOwn: { !self.isPadNumber($0) }, keep: [], apart: [], limit: 0.30)
        XCTAssertEqual(phonePlan.map(\.source), ["23"], "決まりは向きだけ。iPhone で呼ばないのは SpeakerLabeler.peerMergePlan の役目")
        let padPlan = S58PeerVoices.mergePlan(people, isOwn: isPadNumber, keep: [], apart: [], limit: 0.30)
        XCTAssertTrue(padPlan.isEmpty, "iPad から見て、相手（iPhone）の番号の人を寄せ元にしない")
    }
}
