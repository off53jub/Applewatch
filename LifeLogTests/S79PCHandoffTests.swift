import XCTest
@testable import LifeLog

/// s79（2026-12-13）追記 33 の PC・受け渡しの分。Shared/Audio/S79PCHandoff.swift（docs/s79-pc.md）
final class S79PCHandoffTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    private func json(_ object: [String: Any]) -> Data {
        try! JSONSerialization.data(withJSONObject: object)
    }

    // MARK: 33-20 満杯のとき

    func testRetryAfterReadsBodyThenHeader() {
        XCTAssertEqual(S79PCHandoff.retryAfter(header: nil, body: json(["error": "full", "retry_after": 240])), 240)
        XCTAssertEqual(S79PCHandoff.retryAfter(header: "120", body: nil), 120)
        // 体が先
        XCTAssertEqual(S79PCHandoff.retryAfter(header: "120", body: json(["retry_after": 300])), 300)
        // 上限 10 分・下限 30 秒（仮）
        XCTAssertEqual(S79PCHandoff.retryAfter(header: "86400", body: nil), S79PCHandoff.retryCap)
        XCTAssertEqual(S79PCHandoff.retryAfter(header: nil, body: json(["retry_after": 2])), S79PCHandoff.retryMin)
        // 無い・変な値は nil（今までどおり）
        XCTAssertNil(S79PCHandoff.retryAfter(header: nil, body: json(["error": "full"])))
        XCTAssertNil(S79PCHandoff.retryAfter(header: "soon", body: Data("x".utf8)))
        XCTAssertNil(S79PCHandoff.retryAfter(header: nil, body: json(["retry_after": true])))
        XCTAssertNil(S79PCHandoff.retryAfter(header: "0", body: nil))
    }

    func testFullUntilOnlyFor503WithHint() {
        let body = json(["retry_after": 240])
        XCTAssertEqual(S79PCHandoff.fullUntil(status: 503, header: nil, body: body, now: now), now.addingTimeInterval(240))
        XCTAssertNil(S79PCHandoff.fullUntil(status: 503, header: nil, body: nil, now: now))
        XCTAssertNil(S79PCHandoff.fullUntil(status: 500, header: "240", body: body, now: now))
        XCTAssertNil(S79PCHandoff.fullUntil(status: 200, header: "240", body: body, now: now))
    }

    func testHoldingEndsAndIgnoresBrokenValues() {
        let t = now.timeIntervalSince1970
        XCTAssertTrue(S79PCHandoff.holding(until: t + 240, now: now))
        XCTAssertFalse(S79PCHandoff.holding(until: t - 1, now: now))
        XCTAssertFalse(S79PCHandoff.holding(until: 0, now: now))
        // 上限より先の値は壊れているとみなして、送る（止まったままにしない）
        XCTAssertFalse(S79PCHandoff.holding(until: t + 86400, now: now))
    }

    // MARK: 33-21 小分け・もう持っている音

    func testRoomLimitsTheQueue() {
        XCTAssertEqual(S79PCHandoff.room(window: 30, outstanding: 0, sending: 0), 30)
        XCTAssertEqual(S79PCHandoff.room(window: 30, outstanding: 25, sending: 3), 2)
        XCTAssertEqual(S79PCHandoff.room(window: 30, outstanding: 693, sending: 0), 0)
        // 0 なら小分けにしない（今までどおり全部）
        XCTAssertEqual(S79PCHandoff.room(window: 0, outstanding: 693, sending: 5), Int.max)
        // 受け渡しが終わって列が半分まで減ったら、続きを入れる
        XCTAssertTrue(S79PCHandoff.refillDue(window: 30, outstanding: 15))
        XCTAssertFalse(S79PCHandoff.refillDue(window: 30, outstanding: 16))
        XCTAssertFalse(S79PCHandoff.refillDue(window: 0, outstanding: 0))
    }

    func testHaveAsksOnlyWhenWorthIt() {
        let t = now.timeIntervalSince1970
        XCTAssertTrue(S79PCHandoff.haveDue(on: true, count: 3, lastAsked: 0, now: now))
        XCTAssertFalse(S79PCHandoff.haveDue(on: true, count: 2, lastAsked: 0, now: now))
        XCTAssertFalse(S79PCHandoff.haveDue(on: false, count: 300, lastAsked: 0, now: now))
        XCTAssertFalse(S79PCHandoff.haveDue(on: true, count: 300, lastAsked: t - 60, now: now))
        XCTAssertTrue(S79PCHandoff.haveDue(on: true, count: 300, lastAsked: t - S79PCHandoff.haveGap, now: now))
    }

    func testHaveNamesOldestFirstAndCapped() {
        let names = (0..<60).map { String(format: "20261213-10%02d00-w.m4a", 59 - $0) }
        let asked = S79PCHandoff.haveNames(names + [names[0]])
        XCTAssertEqual(asked.count, S79PCHandoff.haveBatch)
        XCTAssertEqual(asked.first, "20261213-100000-w.m4a")
        XCTAssertEqual(asked, asked.sorted())
    }

    func testHaveURLAndReply() throws {
        let base = try XCTUnwrap(URL(string: "https://pc.example.ts.net"))
        let names = ["20261213-100000-w.m4a", "20261213-100500-w.m4a"]
        let outside = try XCTUnwrap(S79PCHandoff.haveURL(base: base, isPublic: true, names: names))
        XCTAssertEqual(outside.path, "/w/have")
        XCTAssertEqual(URLComponents(url: outside, resolvingAgainstBaseURL: false)?.queryItems?.first?.value, names.joined(separator: ","))
        let home = try XCTUnwrap(S79PCHandoff.haveURL(base: try XCTUnwrap(URL(string: "http://192.168.0.2:47615")), isPublic: false, names: names))
        XCTAssertEqual(home.path, "/jobs-have")
        // 聞いていない名前は捨てる・形が違う答えは空
        let reply = json(["have": [names[0], "20260101-000000-w.m4a", 3], "asked": 2])
        XCTAssertEqual(S79PCHandoff.parseHave(reply, asked: names), [names[0]])
        XCTAssertEqual(S79PCHandoff.parseHave(json(["have": "all"]), asked: names), [])
        XCTAssertEqual(S79PCHandoff.parseHave(nil, asked: names), [])
    }

    func testCountsKeepOnlyToday() {
        let counts = S79PCHandoff.addingCount(["2026-12-12": 9, "2026-12-13": 2], day: "2026-12-13", by: 3)
        XCTAssertEqual(counts, ["2026-12-13": 5])
    }

    // MARK: 33-13 時計の「生きている」

    func testAliveEveryThirtyMinutesWhileWanted() {
        let t = now.timeIntervalSince1970
        // 録音しているつもりのあいだ: 25 分たっていたら送る（見回りは約 5 分ごとなので、30 分を超えない）
        XCTAssertTrue(S79PCHandoff.aliveDue(wanted: true, lastWanted: true, lastSent: t - 1500, offUntil: 0, now: now))
        XCTAssertFalse(S79PCHandoff.aliveDue(wanted: true, lastWanted: true, lastSent: t - 1499, offUntil: 0, now: now))
        // 初めて（まだ届いたことが無い）でも送る
        XCTAssertTrue(S79PCHandoff.aliveDue(wanted: true, lastWanted: nil, lastSent: 0, offUntil: 0, now: now))
        // 録音していない（止めたことはもう伝わっている）なら送らない
        XCTAssertFalse(S79PCHandoff.aliveDue(wanted: false, lastWanted: false, lastSent: 0, offUntil: 0, now: now))
        XCTAssertFalse(S79PCHandoff.aliveDue(wanted: false, lastWanted: nil, lastSent: 0, offUntil: 0, now: now))
    }

    func testAliveTellsStopAtOnce() {
        let t = now.timeIntervalSince1970
        // 止めたら、さっき送ったばかりでもすぐ 1 回（PC に見張りをやめてもらう）
        XCTAssertTrue(S79PCHandoff.aliveDue(wanted: false, lastWanted: true, lastSent: t - 5, offUntil: 0, now: now))
        // 始めたときは 1 分に 1 回まで（届かないあいだに送り続けない）
        XCTAssertFalse(S79PCHandoff.aliveDue(wanted: true, lastWanted: false, lastSent: t - 5, offUntil: 0, now: now))
        XCTAssertTrue(S79PCHandoff.aliveDue(wanted: true, lastWanted: false, lastSent: t - 61, offUntil: 0, now: now))
        // PC が「見張っていない」と答えたあとは送らない
        XCTAssertFalse(S79PCHandoff.aliveDue(wanted: true, lastWanted: true, lastSent: 0, offUntil: t + 3600, now: now))
    }

    func testAliveURLAndReply() throws {
        let base = try XCTUnwrap(URL(string: "https://pc.example.ts.net"))
        let url = try XCTUnwrap(S79PCHandoff.aliveURL(base: base, isPublic: true, wanted: true, holding: true, unsent: 12, battery: 0.64))
        XCTAssertEqual(url.path, "/w/alive")
        let items = Dictionary(uniqueKeysWithValues: (URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? [])
            .map { ($0.name, $0.value ?? "") })
        XCTAssertEqual(items, ["rec": "1", "hold": "1", "unsent": "12", "every": "1800", "bat": "64"])
        let home = try XCTUnwrap(S79PCHandoff.aliveURL(base: base, isPublic: false, wanted: false, holding: false, unsent: -3, battery: nil))
        XCTAssertEqual(home.path, "/watch-alive")
        XCTAssertTrue(home.query?.contains("unsent=0") == true)
        XCTAssertFalse(home.query?.contains("bat=") == true)
        // 答え: 見張っているか・小分けの数（0 は「小分けにしない」）・「持っている？」を聞くか
        let reply = S79PCHandoff.parseAlive(json(["ok": true, "watching": true, "every": 1800, "batch": 0, "have": false]))
        XCTAssertEqual(reply, S79PCHandoff.AliveReply(watching: true, window: 0, have: false))
        XCTAssertEqual(S79PCHandoff.parseAlive(json(["ok": true])), S79PCHandoff.AliveReply())
        XCTAssertEqual(S79PCHandoff.parseAlive(json(["batch": true, "watching": false])).window, nil)
        XCTAssertEqual(S79PCHandoff.parseAlive(nil), S79PCHandoff.AliveReply())
    }

    // MARK: 33-24 充電中に録った区切り

    func testChargeNamesForgetAfterTwoDays() {
        let old = ["a.m4a": now.timeIntervalSince1970 - 3 * 86400, "b.m4a": now.timeIntervalSince1970 - 3600]
        let list = S79PCHandoff.addingCharge(old, name: "c.m4a", now: now)
        XCTAssertEqual(Set(list.keys), ["b.m4a", "c.m4a"])
        XCTAssertEqual(S79PCHandoff.chargeKey, "wcharge")
    }

    // MARK: 33-27 PC の列の残りと終わる見込み

    func testQueueTextSaysAbout() {
        XCTAssertEqual(S79PCHandoff.queueText(.init(queued: 427, per_hour: 120, eta_minutes: 214)),
                       "待ち 427 個・約 3 時間 34 分（1 時間に約 120 個）")
        XCTAssertEqual(S79PCHandoff.queueText(.init(queued: 12, per_hour: 100, eta_minutes: 7)), "待ち 12 個・約 7 分（1 時間に約 100 個）")
        XCTAssertEqual(S79PCHandoff.queueText(.init(queued: 5, per_hour: nil, eta_minutes: nil)), "待ち 5 個・見込みはまだ分かりません")
        XCTAssertEqual(S79PCHandoff.queueText(.init(queued: 0, per_hour: 120, eta_minutes: 0)), "待ちなし")
    }

    func testQueueLineHidesOldAnswers() throws {
        // 家の PC の GET /hello の "queue" と同じ形を読める
        let queue = try JSONDecoder().decode(S79PCHandoff.Queue.self, from: json(["queued": 427, "per_hour": 120, "eta_minutes": 214]))
        let stored = try JSONEncoder().encode(queue)
        let t = now.timeIntervalSince1970
        XCTAssertEqual(S79PCHandoff.queueLine(stored: stored, at: t - 60, now: now), "待ち 427 個・約 3 時間 34 分（1 時間に約 120 個）")
        XCTAssertEqual(S79PCHandoff.queueLine(stored: stored, at: t - 600, now: now),
                       "待ち 427 個・約 3 時間 34 分（1 時間に約 120 個）・10 分前")
        XCTAssertNil(S79PCHandoff.queueLine(stored: stored, at: t - 3601, now: now))
        XCTAssertNil(S79PCHandoff.queueLine(stored: nil, at: t, now: now))
        XCTAssertNil(S79PCHandoff.queueLine(stored: Data("x".utf8), at: t, now: now))
        // 待ちだけの答え（見込みが出せないとき）も読める
        let bare = try JSONDecoder().decode(S79PCHandoff.Queue.self, from: json(["queued": 5]))
        XCTAssertEqual(bare, S79PCHandoff.Queue(queued: 5, per_hour: nil, eta_minutes: nil))
    }
}
