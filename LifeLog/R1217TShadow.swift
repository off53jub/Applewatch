import Foundation

// 2026-12-17（続きC）: 名前の無い声の夜の整理の「影の試し」。
//
// 夜の整理（SpeakerLabeler.tidyPlan・Pipeline.tidyUnnamedVoicesIfDue）は、名前の無い声どうしを
// 声の特徴の近さ 0.24 以内のときだけまとめる。この線を「PLAUD の同じ話し手」か「同じ場面」が合うときだけ
// 0.32（仮）までゆるめたら、何組まとまるかを数える。
//
// - 数えるだけ。覚えた声・記録・まとめ・聞き分けの線は何も変えない。数は Tally（診断で家の PC に届く）と、
//   前回の結果の 1 行（UserDefaults）だけ。
// - 既定は切。家の PC が features に "tidyshadow" を出しているとき（PC の config.json の "tidy_shadow": true）だけ動く。
// - 見ない声: 名前のある人・自分・手で直した声（mayTidy でない声）・まとめた記録のある声・
//   2 人に分けた声（R1215V の戻していない記録の両方）・分ける頼みを送った途中の声・今夜忘れる声。
// - 同じ音声の区切りに一緒に出た 2 つ（apart）は、ゆるめても数に入れない（近さだけ apartClose に数える）。
// - PLAUD の話し手は、家の PC の GET /canonical（母艦の正本）の、アプリの行から話し手が付いた PLAUD の行
//   （speaker_how "line"）だけを使う。"turn"（PLAUD の話し手から推した行）は使わない（答えを答えで確かめないため）。
//   PC の正本には録音の番号が無いので、「日・3 時間の枠・PLAUD の話し手」を 1 組とみなす（仮）。

enum R1217TRules {
    static let feature = "tidyshadow"
    static let dayKey = "r1217t.day"
    static let resultKey = "r1217t.result"
    /// 今の夜の整理の線（Pipeline.tidyUnnamedVoicesIfDue と同じ）
    static let strictLimit: Float = 0.24
    /// ゆるめた線（仮）
    static let looseLimit: Float = 0.32
    /// 場面を見る日数（仮）
    static let sceneDays = 14
    /// PLAUD の話し手を見る日数（仮。家の PC の正本は 14 日まで）
    static let plaudDays = 7
    /// PLAUD の話し手の 1 組に、この行数以上ある声だけ「その話し手」とみなす（仮）
    static let minPlaudLines = 2
    /// 主な場面とみなす割合と行数（仮）
    static let sceneShare = 0.6
    static let minSceneLines = 3
    /// PLAUD の組の時間の枠（時間）
    static let plaudBlockHours = 3
    /// 1 晩にまとめる組の上限（夜の整理と同じ）
    static let maxMerges = 30

    static func isOn(features: Set<String>) -> Bool { features.contains(feature) }

    static func day(_ date: Date, calendar: Calendar = .current) -> String {
        let c = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    // MARK: 手がかり

    /// 会話の場面。職場かどうかは声の context で分けてあるので、ここでは家・外・テレビ等と夜（22〜6 時）かだけを見る。
    /// 場所の分からない会話は nil（数えない）
    static func scene(place: String?, media: String?, start: Date, calendar: Calendar = .current) -> String? {
        if let media, !media.isEmpty { return "media" }
        guard let place, !place.isEmpty else { return nil }
        let hour = calendar.component(.hour, from: start)
        let night = hour >= 22 || hour < 6
        if place.contains("自宅") { return night ? "home-night" : "home" }
        return night ? "out-night" : "out"
    }

    /// 声ごとの手がかり
    struct Profile: Equatable, Sendable {
        /// 場面 → 行の数
        var scenes: [String: Int] = [:]
        /// "日|枠|PLAUD の話し手" → 行の数
        var plaud: [String: Int] = [:]
    }

    /// 主な場面（行が minSceneLines 以上で、いちばん多い場面が sceneShare 以上のときだけ）
    static func mainScene(_ p: Profile?) -> String? {
        guard let p else { return nil }
        let total = p.scenes.values.reduce(0, +)
        guard total >= minSceneLines else { return nil }
        let sorted = p.scenes.sorted { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }
        guard let top = sorted.first, Double(top.value) >= sceneShare * Double(total) else { return nil }
        return top.key
    }

    enum Plaud: Equatable, Sendable { case same, different, unknown }

    static func plaudKeys(_ p: Profile?) -> Set<String> {
        Set((p?.plaud ?? [:]).filter { $0.value >= minPlaudLines }.map(\.key))
    }

    /// "日|枠|話し手" の "日|枠"
    static func block(_ key: String) -> String {
        key.split(separator: "|", maxSplits: 2, omittingEmptySubsequences: false).prefix(2).joined(separator: "|")
    }

    /// 2 つの声が PLAUD の同じ話し手か。同じ組があれば same。同じ枠に両方いるのに同じ組が 1 つも無ければ different。
    /// 同じ枠に両方はいなければ unknown
    static func plaud(_ a: Profile?, _ b: Profile?) -> Plaud {
        let ka = plaudKeys(a), kb = plaudKeys(b)
        if !ka.isDisjoint(with: kb) { return .same }
        let ba = Set(ka.map(block)), bb = Set(kb.map(block))
        return ba.isDisjoint(with: bb) ? .unknown : .different
    }

    /// 会話から場面の手がかりを足す
    static func addScenes(_ conversations: [ConversationLog.Conversation], into profiles: inout [String: Profile]) {
        for conv in conversations {
            guard let s = scene(place: conv.place, media: conv.media, start: conv.start) else { continue }
            for line in conv.lines {
                guard let id = line.speakerID else { continue }
                profiles[id, default: Profile()].scenes[s, default: 0] += 1
            }
        }
    }

    private struct CanonFeed: Decodable {
        struct Row: Decodable {
            var time: LossyRow<String>?
            var source: LossyRow<String>?
            var speaker_id: LossyRow<String>?
            var speaker_how: LossyRow<String>?
            var plaud_speaker: LossyRow<String>?
        }
        var available: Bool?
        var day: String?
        var lines: [LossyRow<Row>]?
    }

    /// GET /canonical の答えから PLAUD の話し手の手がかりを足す。使った行の数を返す（読めなければ 0）
    @discardableResult
    static func addPlaud(_ data: Data, day: String, into profiles: inout [String: Profile]) -> Int {
        guard let feed = try? JSONDecoder().decode(CanonFeed.self, from: data), feed.available == true, feed.day == day else {
            return 0
        }
        var used = 0
        for row in feed.lines ?? [] {
            guard let r = row.value, r.source?.value == "plaud", r.speaker_how?.value == "line",
                  let id = r.speaker_id?.value, !id.isEmpty,
                  let speaker = r.plaud_speaker?.value, !speaker.isEmpty,
                  let time = r.time?.value, time.count >= 2, let hour = Int(time.prefix(2)), (0..<24).contains(hour) else { continue }
            profiles[id, default: Profile()].plaud["\(day)|\(hour / plaudBlockHours)|\(speaker)", default: 0] += 1
            used += 1
        }
        return used
    }

    // MARK: 数える

    struct Voice: Sendable {
        let id: String
        let context: String?
        let seconds: Double
        let voices: [[Float]]
        let center: [Float]
    }

    /// 影の試しで見る声（夜の整理と同じ形に作る。短い順）。skipped は skip に入っていて外した数
    static func pool(_ people: [SpeakerLabeler.Person], lines: [String: Int], skip: Set<String>,
                     now: Date) -> (pool: [Voice], skipped: Int) {
        var out: [Voice] = []
        var skipped = 0
        for p in people where SpeakerLabeler.mayTidy(p) {
            if skip.contains(p.id) {
                skipped += 1
                continue
            }
            // 今夜の整理で忘れる声は、まとめの相手にならない（tidyPlan と同じ）
            if (lines[p.id] ?? 0) <= SpeakerLabeler.tidyForgetLines,
               now.timeIntervalSince(p.lastHeard) > SpeakerLabeler.tidyForgetAfter { continue }
            let all = p.voices.filter { $0.model == SpeakerLabeler.model }.map(\.embedding)
            guard let size = all.first?.count, size > 0 else { continue }
            let same = all.filter { $0.count == size }
            var sum = [Float](repeating: 0, count: size)
            for v in same { for k in 0..<size { sum[k] += v[k] } }
            out.append(Voice(id: p.id, context: p.context?.rawValue, seconds: p.seconds, voices: same, center: unit(sum)))
        }
        out.sort { ($0.seconds, $0.id) < ($1.seconds, $1.id) }
        return (out, skipped)
    }

    static func unit(_ v: [Float]) -> [Float] {
        let n = v.reduce(Float(0)) { $0 + $1 * $1 }.squareRoot()
        return n > 0 ? v.map { $0 / n } : v
    }

    struct Counts: Codable, Equatable, Sendable {
        var voices = 0
        var skipped = 0
        /// 0.24 以内の組（今の夜の整理でもまとまりうる）
        var strict = 0
        /// そのうち PLAUD が別の話し手と言っている組（今の線の取り違えの目安）
        var strictPlaudDifferent = 0
        /// 0.24 より遠く 0.32 以内の組
        var loose = 0
        var loosePlaudSame = 0
        var loosePlaudDifferent = 0
        var looseSceneSame = 0
        /// ゆるめる条件に合った組（PLAUD が同じ・または主な場面が同じで PLAUD が別と言っていない）
        var looseEligible = 0
        /// 同じ区切りに一緒に出ていて 0.32 以内の組（まとめない。区切りの中で割れた声の目安）
        var apartClose = 0
        /// 夜の整理の選び方（短いほうを長いほうへ・まとめた先はさらにまとめない・1 晩 30 組まで）で、今の線でまとまる組
        var mergesNow = 0
        /// 同じ選び方で、ゆるめたらまとまる組
        var mergesShadow = 0
    }

    struct Edge: Sendable {
        let target: Int
        let distance: Float
    }

    /// 組を数える（何も変えない）。pool は短い順
    static func count(_ pool: [Voice], apart: Set<[String]>, profiles: [String: Profile]) -> Counts {
        var c = Counts()
        c.voices = pool.count
        var now: [Int: [Edge]] = [:]
        var shadow: [Int: [Edge]] = [:]
        for i in pool.indices {
            let p = pool[i]
            guard !p.voices.isEmpty else { continue }
            for j in pool.indices where j > i {
                let q = pool[j]
                guard q.context == p.context, q.center.count == p.center.count else { continue }
                // まず真ん中どうしで大まかに見てから、声ごとに測る（tidyPlan と同じ）
                let rough = 1 - zip(p.center, q.center).reduce(Float(0)) { $0 + $1.0 * $1.1 }
                guard rough <= looseLimit + 0.08 else { continue }
                let d = p.voices.map { SpeakerLabeler.top3($0, q.voices) }.reduce(0, +) / Float(p.voices.count)
                guard d <= looseLimit else { continue }
                if apart.contains([p.id, q.id].sorted()) {
                    c.apartClose += 1
                    continue
                }
                let agree = plaud(profiles[p.id], profiles[q.id])
                if d <= strictLimit {
                    c.strict += 1
                    if agree == .different { c.strictPlaudDifferent += 1 }
                    now[i, default: []].append(Edge(target: j, distance: d))
                    shadow[i, default: []].append(Edge(target: j, distance: d))
                    continue
                }
                c.loose += 1
                if agree == .same { c.loosePlaudSame += 1 }
                if agree == .different { c.loosePlaudDifferent += 1 }
                let pScene = mainScene(profiles[p.id])
                let sceneSame = pScene != nil && pScene == mainScene(profiles[q.id])
                if sceneSame { c.looseSceneSame += 1 }
                if agree == .same || (sceneSame && agree != .different) {
                    c.looseEligible += 1
                    shadow[i, default: []].append(Edge(target: j, distance: d))
                }
            }
        }
        c.mergesNow = greedy(pool.count, now)
        c.mergesShadow = greedy(pool.count, shadow)
        return c
    }

    /// 夜の整理と同じ選び方の組の数: 短い声から順に、まだ消えていない声のうちいちばん近い 1 つへ。まとめた先はさらにまとめない
    static func greedy(_ n: Int, _ edges: [Int: [Edge]]) -> Int {
        var gone = Set<Int>(), targets = Set<Int>()
        var merges = 0
        for i in 0..<n {
            guard merges < maxMerges else { break }
            guard !targets.contains(i) else { continue }
            let best = (edges[i] ?? []).filter { !gone.contains($0.target) }.min { $0.distance < $1.distance }
            if let best {
                merges += 1
                gone.insert(i)
                targets.insert(best.target)
            }
        }
        return merges
    }

    /// 前回の結果の 1 行
    static func summary(_ c: Counts, at date: Date) -> String {
        "\(day(date))・声 \(c.voices)・今の線 \(c.mergesNow) 組・ゆるめると \(c.mergesShadow) 組"
            + "（0.32 以内 \(c.loose)・条件に合う \(c.looseEligible)・PLAUD が別 \(c.loosePlaudDifferent)・同じ区切り \(c.apartClose)）"
    }

    /// Tally の名前と数
    static func tallies(_ c: Counts, plaudLines: Int) -> [(String, Int)] {
        [("r1217t.ran", 1), ("r1217t.voices", c.voices), ("r1217t.skipped", c.skipped),
         ("r1217t.strict", c.strict), ("r1217t.strictPlaudDiff", c.strictPlaudDifferent),
         ("r1217t.loose", c.loose), ("r1217t.loosePlaudSame", c.loosePlaudSame),
         ("r1217t.loosePlaudDiff", c.loosePlaudDifferent), ("r1217t.looseScene", c.looseSceneSame),
         ("r1217t.looseEligible", c.looseEligible), ("r1217t.apartClose", c.apartClose),
         ("r1217t.mergesNow", c.mergesNow), ("r1217t.mergesShadow", c.mergesShadow),
         ("r1217t.plaudLines", plaudLines)]
    }
}

// MARK: - 動き（数えるだけ）

@MainActor
enum R1217TShadow {
    /// 1 日 1 回（処理の見回りから）。切のとき・iPad では何もしない。覚えた声・記録は変えない
    static func runIfDue(_ pipeline: Pipeline, now: Date = .now) async {
        let pc = pipeline.homePC
        guard R1217TRules.isOn(features: pc.features), pipeline.speakerLabelsOn else { return }
        let defaults = UserDefaults.standard
        let today = R1217TRules.day(now)
        guard defaults.string(forKey: R1217TRules.dayKey) != today else { return }
        defaults.set(today, forKey: R1217TRules.dayKey)
        let people = await pipeline.speakers.people()
        // 覚えている人を読めていないときは数えない（tidyPlan と同じ）
        guard people.contains(where: { $0.isNamed }) else { return }
        var skip = Set(MergeLog.all().flatMap { [$0.source.id, $0.target] })
        let split = R1215VBook.shared
        skip.formUnion(R1215VRules.activeNumbers(split.records))
        skip.formUnion(split.pending.keys)
        let lines = pipeline.shadowLineCounts()
        let apart = pipeline.shadowHeardTogether()
        var profiles: [String: R1217TRules.Profile] = [:]
        let calendar = Calendar.current
        for back in 0..<R1217TRules.sceneDays {
            guard let date = calendar.date(byAdding: .day, value: -back, to: now) else { continue }
            R1217TRules.addScenes(pipeline.conversations(on: R1217TRules.day(date)), into: &profiles)
        }
        var plaudLines = 0
        if pc.shouldTry, pc.features.contains("canonical") {
            for back in 1...R1217TRules.plaudDays {
                guard let date = calendar.date(byAdding: .day, value: -back, to: now) else { continue }
                let day = R1217TRules.day(date)
                guard let data = try? await pc.getJSONData("canonical", query: [URLQueryItem(name: "day", value: day)],
                                                           timeout: 20) else { continue }
                plaudLines += R1217TRules.addPlaud(data, day: day, into: &profiles)
            }
        }
        let made = R1217TRules.pool(people, lines: lines, skip: skip, now: now)
        let pool = made.pool
        let frozen = profiles
        var counts = await Task.detached(priority: .utility) {
            R1217TRules.count(pool, apart: apart, profiles: frozen)
        }.value
        counts.skipped = made.skipped
        for (name, value) in R1217TRules.tallies(counts, plaudLines: plaudLines) {
            Tally.add(name, value)
        }
        defaults.set(R1217TRules.summary(counts, at: now), forKey: R1217TRules.resultKey)
    }
}
