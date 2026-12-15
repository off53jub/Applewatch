import Foundation

/// 家の PC に裏で送った区切りの、待ち・頼み直し・受け取りの決め方（2026-12-15。外部レビューで Pipeline.swift が長いと言われた分）。
///
/// Pipeline.transcribe の頭にあった「PC に聞く → 待つ・先に回してもらう・頼み直す・端末の中で進む」を、ここに移しただけで、
/// 動きは変えていない。幅（20 分・1 時間・6 時間）は R1214BRules.swift のまま。
/// PC とのやり取りは PCJobClient を通すので、試験では作り物の PC を差し込める（つながらない・答えが後から届く・
/// 2 つの区切りの答えが逆の順に届く、を作れる。LifeLogTests/PCJobWaitTests.swift）。
/// 数を数える（Tally）・待った時間を測る（RunClock）・答えを PC から消す（deleteJob）は、今までどおり Pipeline に残す
@MainActor
protocol PCJobClient: AnyObject {
    /// 端末の中に置いてある、でき上がりの答え（待ち合わせの返事など）。無ければ nil
    func cachedJob(_ name: String) -> [HomePC.Line]?
    /// PC の列の様子（でき上がりなら答えを端末の中に置く。つながらなければ .missing）
    func jobState(_ name: String) async -> HomePC.JobState
    /// PC に「先に回して」と頼む。印が付いたら true
    func frontJob(_ name: String) async -> Bool
    /// PC の列で待っている同じ仕事を消す（待ちのときだけ消える）
    func deleteQueuedJob(_ name: String) async -> R1214B.DeleteOutcome
    /// 受け取った答えを、端末の中に置けているか
    func savedOnDevice(_ name: String) -> Bool
}

extension HomePC: PCJobClient {
    func savedOnDevice(_ name: String) -> Bool { PCResults.has(name) }
}

@MainActor
enum PCJobWait {
    /// 初めに PC に聞いた結果、その区切りをどうするか
    enum Look {
        /// でき上がっていた答えを使う
        case use([HomePC.Line])
        /// 待つ（fronted は「先に回して」の印が付いたか。数えるだけ）
        case wait(fronted: Bool)
        /// 列の同じ仕事を消してから頼み直す（消せたときだけ。takeOver を呼ぶ）
        case takeOver
        /// PC に仕事が無い・処理中のまま長すぎる。今までどおり（その場で PC に聞くか、端末の中で）
        case none
    }

    /// アプリが前にあるときに待つ回数と、1 回の間（5 秒 × 24 回 = 2 分。前からの幅）
    nonisolated static let waitRounds = 24
    nonisolated static let waitStep: Duration = .seconds(5)

    /// 端末の中に答えが無いときに、PC に 1 回聞いて決める。待ちが 20 分を超えていて、PC が先に回す口を持つなら、
    /// ここで先に回してもらう（そのあとは待つ）。now は PC の答えを受け取ったあとで読む（前と同じ）
    static func look(_ name: String, client: PCJobClient, canFront: Bool,
                     now: () -> Date = { Date() }) async -> Look {
        let state = await client.jobState(name)
        let plan = R1214B.jobPlan(state.status, waited: state.waited(now: now()), canFront: canFront)
        switch plan {
        case .use:
            if case .done(let lines) = state { return .use(lines) }
            return .none
        case .wait:
            return .wait(fronted: false)
        case .front:
            let fronted = await client.frontJob(name)
            return .wait(fronted: fronted)
        case .takeOver:
            return .takeOver
        case .none:
            return .none
        }
    }

    /// アプリが前にあるあいだ、少しずつ間をおいて答えを見に行く。待ち合わせの返事が端末の中に先に届いていればそれを、
    /// PC ができ上がりを返せばそれを使う。つながらない（.missing）回は飛ばして待ち続ける。
    /// 回数を使い切っても無ければ nil（次の機会に回す。PC の仕事は消さない・頼み直さない）
    static func waitForAnswer(_ name: String, client: PCJobClient, rounds: Int = waitRounds,
                              pause: () async -> Void = { _ = try? await Task.sleep(for: PCJobWait.waitStep) })
        async -> [HomePC.Line]? {
        for _ in 0..<rounds {
            await pause()
            if let cached = client.cachedJob(name) { return cached }
            if case .done(let lines) = await client.jobState(name) { return lines }
        }
        return nil
    }

    /// 頼み直す前に列の同じ仕事を消した結果、どうするか
    enum Next {
        /// 消せた（もう無かった）→ その場で PC に頼み直す
        case requestAgain
        /// 消すあいだに仕上がっていて、受け取れた → 頼み直さずにこれを使う
        case received([HomePC.Line])
        /// 文字にし始めていた・通信が切れた・仕上がったのに受け取れなかった → 頼み直さず次の機会に
        case deferred
    }

    struct TakeOver {
        /// PC に消してもらった答え（数えるのに使う）
        let outcome: R1214B.DeleteOutcome
        let next: Next
    }

    /// 20 分より長く待っている仕事を、列から消してから頼み直す。消せたと確かめられたときだけ頼み直す
    /// （同じ音声を PC に 2 回文字にさせない・でき上がる答えを捨てない。2026-12-14 のレビュー 2 回目）
    static func takeOver(_ name: String, client: PCJobClient) async -> TakeOver {
        let outcome = await client.deleteQueuedJob(name)
        if R1214B.mayRequestAgain(outcome) { return TakeOver(outcome: outcome, next: .requestAgain) }
        // 仕上がっていた答えを受け取る（jobState が端末の中に置く）。受け取れなければ次の機会に
        guard outcome == .done, case .done(let lines) = await client.jobState(name) else {
            return TakeOver(outcome: outcome, next: .deferred)
        }
        return TakeOver(outcome: outcome, next: .received(lines))
    }

    /// 使い終わった答えを PC から消してよいか（端末の中に置けたときだけ）
    static func mayCleanUp(_ name: String, client: PCJobClient) -> Bool {
        R1214B.mayDeleteAfterUse(received: true, savedOnDevice: client.savedOnDevice(name))
    }
}
