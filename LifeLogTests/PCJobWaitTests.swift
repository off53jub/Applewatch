import XCTest
@testable import LifeLog

/// 家の PC に裏で送った区切りの、待ち・頼み直し・受け取り（2026-12-15。LifeLog/PCJobWait.swift）。
/// 本物の PC の代わりに、作り物の PC（FakePC）を差し込む。文はすべて作り物
@MainActor
final class PCJobWaitTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    /// 作り物の家の PC。区切りの名前ごとに、聞かれるたびに返す様子を順に並べる（使い切ったら最後のものを返し続ける）
    @MainActor
    private final class FakePC: PCJobClient {
        var states: [String: [HomePC.JobState]] = [:]
        var cache: [String: [HomePC.Line]] = [:]
        var deleteReplies: [String: R1214B.DeleteOutcome] = [:]
        var frontReply = true
        var saved: Set<String> = []
        /// 聞かれた回数・頼まれたこと（試験で数える）
        var stateCalls: [String: Int] = [:]
        var fronted: [String] = []
        var deleted: [String] = []
        /// 消すあいだに起きること（答えが後から届く、など）
        var duringDelete: (@MainActor (String) -> Void)?

        func cachedJob(_ name: String) -> [HomePC.Line]? { cache[name] }

        func jobState(_ name: String) async -> HomePC.JobState {
            stateCalls[name, default: 0] += 1
            guard var list = states[name], let first = list.first else { return .missing }
            if list.count > 1 {
                list.removeFirst()
                states[name] = list
            }
            return first
        }

        func frontJob(_ name: String) async -> Bool {
            fronted.append(name)
            return frontReply
        }

        func deleteQueuedJob(_ name: String) async -> R1214B.DeleteOutcome {
            deleted.append(name)
            duringDelete?(name)
            return deleteReplies[name] ?? .failed
        }

        func savedOnDevice(_ name: String) -> Bool { saved.contains(name) }
    }

    private func lines(_ text: String) -> [HomePC.Line] {
        [HomePC.Line(offset: 0, end: 2, text: text, confidence: nil, alternatives: [], votes: [:])]
    }

    private func pending(_ minutesAgo: Double, _ status: R1214B.JobStatus) -> HomePC.JobState {
        .pending(now.addingTimeInterval(-minutesAgo * 60), status)
    }

    private func look(_ name: String, _ pc: FakePC, canFront: Bool = true) async -> PCJobWait.Look {
        let fixed = now
        return await PCJobWait.look(name, client: pc, canFront: canFront, now: { fixed })
    }

    /// 待つ回数を使い切るまで、間をおかずに見に行く
    private func waitAnswer(_ name: String, _ pc: FakePC, rounds: Int = PCJobWait.waitRounds) async -> [HomePC.Line]? {
        await PCJobWait.waitForAnswer(name, client: pc, rounds: rounds, pause: {})
    }

    private func texts(_ got: [HomePC.Line]?) -> [String]? { got?.map(\.text) }

    private func describe(_ look: PCJobWait.Look) -> String {
        switch look {
        case .use(let got): return "use:" + got.map(\.text).joined(separator: "/")
        case .wait(let fronted): return fronted ? "wait:fronted" : "wait"
        case .takeOver: return "takeOver"
        case .none: return "none"
        }
    }

    private func describe(_ next: PCJobWait.Next) -> String {
        switch next {
        case .requestAgain: return "requestAgain"
        case .received(let got): return "received:" + got.map(\.text).joined(separator: "/")
        case .deferred: return "deferred"
        }
    }

    // MARK: - 1. 待っているあいだに PC につながらなくなった

    func testUnreachableMidWaitDefersWithoutTakingOver() async {
        let pc = FakePC()
        // 初めは列で待っている（5 分）。そのあとはつながらない（.missing）
        pc.states["a.m4a"] = [pending(5, .queued), .missing]
        let first = await look("a.m4a", pc)
        XCTAssertEqual(describe(first), "wait")
        let got = await waitAnswer("a.m4a", pc)
        // 回数を使い切って次の機会に回す。消さない・先に回さない・頼み直さない
        XCTAssertNil(got)
        XCTAssertEqual(pc.stateCalls["a.m4a"], 1 + PCJobWait.waitRounds)
        XCTAssertEqual(pc.deleted, [])
        XCTAssertEqual(pc.fronted, [])
        // 次の機会もつながらなければ「PC に無い」と同じ扱い（今までどおり、その場で聞くか端末の中で）
        let again = await look("a.m4a", pc)
        XCTAssertEqual(describe(again), "none")
    }

    func testAnswerThatArrivedByUploadIsUsedEvenWhenPCIsUnreachable() async {
        let pc = FakePC()
        pc.states["a.m4a"] = [.missing]
        // 待ち合わせの返事が、つながらない間に端末の中へ先に届いていた
        pc.cache["a.m4a"] = lines("見本の答え")
        let got = await waitAnswer("a.m4a", pc)
        XCTAssertEqual(texts(got), ["見本の答え"])
        // 端末の中にあれば PC には聞かない
        XCTAssertNil(pc.stateCalls["a.m4a"])
    }

    func testWaitStopsAtFirstAnswer() async {
        let pc = FakePC()
        pc.states["a.m4a"] = [pending(1, .working), .missing, .done(lines("見本"))]
        let got = await waitAnswer("a.m4a", pc)
        XCTAssertEqual(texts(got), ["見本"])
        XCTAssertEqual(pc.stateCalls["a.m4a"], 3)
    }

    // MARK: - 2. 端末の側で引き取ったあとに、PC の答えが届いた

    func testLateReplyAfterTakeOverIsNotUsedTwice() async {
        let pc = FakePC()
        pc.states["a.m4a"] = [pending(25, .queued)]
        // 先に回す口の無い PC で 20 分を超えた → 消してから頼み直す
        let first = await look("a.m4a", pc, canFront: false)
        XCTAssertEqual(describe(first), "takeOver")
        pc.deleteReplies["a.m4a"] = .gone
        let taken = await PCJobWait.takeOver("a.m4a", client: pc)
        XCTAssertEqual(describe(taken.next), "requestAgain")
        // 頼み直したあとで、前の仕事の答えが遅れて端末の中に届いた
        pc.cache["a.m4a"] = lines("遅れた答え")
        // 引き取りの決め方は、遅れた答えを拾わない（使うのはその場で頼み直した答えの 1 つだけ。
        // 区切りは書いたら列から外れ、置いた答えは finishedChunk で消えるので、もう一度は書かれない）
        XCTAssertEqual(pc.deleted, ["a.m4a"])
        XCTAssertEqual(pc.stateCalls["a.m4a"], 1)
    }

    func testReplyThatArrivesWhileDeletingIsReceivedInsteadOfRequestingAgain() async {
        let pc = FakePC()
        // 消している間に PC が仕上げた（409 status done）→ 頼み直さずにその答えを受け取る（PC に 2 回文字にさせない）
        pc.deleteReplies["a.m4a"] = .done
        let finished: [HomePC.Line] = lines("仕上がった答え")
        pc.duringDelete = { [weak pc] name in pc?.states[name] = [.done(finished)] }
        let taken = await PCJobWait.takeOver("a.m4a", client: pc)
        XCTAssertEqual(taken.outcome, .done)
        XCTAssertEqual(describe(taken.next), "received:仕上がった答え")
        // PC から消すのは、端末の中に置けたときだけ
        XCTAssertFalse(PCJobWait.mayCleanUp("a.m4a", client: pc))
        pc.saved.insert("a.m4a")
        XCTAssertTrue(PCJobWait.mayCleanUp("a.m4a", client: pc))
    }

    func testDoneOnDeleteButUnreachableAfterwardsDefers() async {
        let pc = FakePC()
        pc.deleteReplies["a.m4a"] = .done
        pc.states["a.m4a"] = [.missing]
        let taken = await PCJobWait.takeOver("a.m4a", client: pc)
        XCTAssertEqual(describe(taken.next), "deferred")
    }

    // MARK: - 3. 2 つの区切りの答えが逆の順に届いた

    func testRepliesInReversedOrderStayWithTheirOwnChunk() async {
        let pc = FakePC()
        // PC は新しい区切りから文字にする。前の a はまだ待ち、後ろの b は先に仕上がった
        pc.states["a.m4a"] = [pending(3, .queued)]
        pc.states["b.m4a"] = [.done(lines("後ろの答え"))]
        let lookA = await look("a.m4a", pc)
        XCTAssertEqual(describe(lookA), "wait")
        // a を待っても b の答えは混ざらない（a は次の機会に回す。書く順は録音の順のまま）
        let waitedA = await waitAnswer("a.m4a", pc, rounds: 3)
        XCTAssertNil(waitedA)
        let lookB = await look("b.m4a", pc)
        XCTAssertEqual(describe(lookB), "use:後ろの答え")
        // あとから a の答えが届けば、a には a の答えだけ
        pc.states["a.m4a"] = [.done(lines("前の答え"))]
        let lookAgain = await look("a.m4a", pc)
        XCTAssertEqual(describe(lookAgain), "use:前の答え")
        XCTAssertEqual(pc.deleted, [])
    }

    func testCachedAnswersAreKeptPerChunk() async {
        let pc = FakePC()
        pc.cache["b.m4a"] = lines("後ろの答え")
        pc.states["a.m4a"] = [pending(3, .queued)]
        let waitedA = await waitAnswer("a.m4a", pc, rounds: 2)
        XCTAssertNil(waitedA)
        pc.cache["a.m4a"] = lines("前の答え")
        let waitedAgain = await waitAnswer("a.m4a", pc, rounds: 2)
        XCTAssertEqual(texts(waitedAgain), ["前の答え"])
    }

    // MARK: - 4. PC で仕事が消えてから頼み直す

    func testDeletedOnPCThenRequestedAgain() async {
        let pc = FakePC()
        // 20 分を超えて、先に回しても 1 時間（仮）待った → 消してから頼み直す
        pc.states["a.m4a"] = [pending(61, .queued)]
        let first = await look("a.m4a", pc)
        XCTAssertEqual(describe(first), "takeOver")
        // PC が消した（200）・もう無かった（404）→ 頼み直してよい
        let codes: [Int] = [200, 404]
        for code in codes {
            pc.deleteReplies["a.m4a"] = R1214B.deleteOutcome(statusCode: code, body: nil)
            let taken = await PCJobWait.takeOver("a.m4a", client: pc)
            XCTAssertEqual(taken.outcome, .gone)
            XCTAssertEqual(describe(taken.next), "requestAgain")
        }
        // 文字にし始めていた（409 working）・通信が切れた → 頼み直さず次の機会に
        let others: [R1214B.DeleteOutcome] = [.busy, .failed]
        for outcome in others {
            pc.deleteReplies["a.m4a"] = outcome
            let taken = await PCJobWait.takeOver("a.m4a", client: pc)
            XCTAssertEqual(taken.outcome, outcome)
            XCTAssertEqual(describe(taken.next), "deferred")
        }
    }

    func testJobGoneFromPCIsHandledAsBefore() async {
        let pc = FakePC()
        // PC から仕事が消えていた（PC の 7 日の掃除・PC の作り直し）→ 待たず、今までどおり
        pc.states["a.m4a"] = [.missing]
        let first = await look("a.m4a", pc)
        XCTAssertEqual(describe(first), "none")
        XCTAssertEqual(pc.deleted, [])
        XCTAssertEqual(pc.fronted, [])
    }

    func testQueuedOver20MinutesIsFrontedFirst() async {
        let pc = FakePC()
        pc.states["a.m4a"] = [pending(21, .queued)]
        let first = await look("a.m4a", pc)
        XCTAssertEqual(describe(first), "wait:fronted")
        XCTAssertEqual(pc.fronted, ["a.m4a"])
        // 印が付かなくても待つ（消さない）
        pc.frontReply = false
        let again = await look("a.m4a", pc)
        XCTAssertEqual(describe(again), "wait")
        XCTAssertEqual(pc.deleted, [])
    }

    // MARK: - 5. 処理中のまま上限より長い

    func testWorkingLongerThanCapGoesOnWithoutDeleting() async {
        let pc = FakePC()
        let capMinutes: Double = R1214B.workingGiveUpAfter / 60
        pc.states["a.m4a"] = [pending(capMinutes - 1, .working)]
        let before = await look("a.m4a", pc)
        XCTAssertEqual(describe(before), "wait")
        pc.states["a.m4a"] = [pending(capMinutes, .working)]
        let at = await look("a.m4a", pc)
        XCTAssertEqual(describe(at), "none")
        pc.states["a.m4a"] = [pending(capMinutes * 2, .working)]
        let long = await look("a.m4a", pc)
        XCTAssertEqual(describe(long), "none")
        // 処理中の仕事は、消さない・先に回さない（でき上がる答えを捨てない）
        XCTAssertEqual(pc.deleted, [])
        XCTAssertEqual(pc.fronted, [])
    }
}
