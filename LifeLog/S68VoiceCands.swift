import Foundation
import SwiftUI

/// s68（2026-12-08。docs/s68-voice-cands.md）: 家の PC が夜に出す「声の候補（この人かも）」を見せる。
///
/// PC の GET /voice-cands?day=（features の "voicecands"。中身は pc/s68cands.py）が、夜の声の影（pc/s65night.py）の
/// 行ごとの候補（上位 3・点つき）を返す。アプリは行ごとに覚え、次の 2 か所に控えめに出すだけ。札（speakerID）は変えない。
/// - 会話の行: 候補の 1 位が今の札と違う行に、小さく「◯◯さんかも」。押すと「話者を直す」をその人を選んだ形で開く（勝手には直さない）
/// - 人物N のページ（PersonView・UnnamedVoicesView）の名前の候補に、理由「声が近い（0.63）」で混ぜる
/// 行の speakerDoubt は使わない（「話し手の疑い」の数と本人への問いが増えるので）。通知・確かめの問い・バッジも足さない。
/// 名前のある人だけを出す（自分・名前の無い人物N・隠した人は出さない）。自分が 1 位の行は何も出さない（自分の当たりはまだ弱い）。

/// PC の候補 1 つ（id はアプリの speakerID。"me" は自分）
struct S68Cand: Codable, Equatable {
    var id: String
    var score: Double
    /// 夜の影がこの人に決めた行の 1 位だけ true
    var decided: Bool? = nil
}

/// 候補のある行 1 つ（行の決め手は audio＋offset。line_time は記録の時刻で、見つからないときの予備）
struct S68CandLine: Codable, Equatable {
    var audio: String
    var offset: Double
    var line_time: String? = nil
    var decided: Bool? = nil
    var cands: [S68Cand]
}

/// GET /voice-cands の答え
struct S68CandFeed: Decodable {
    var available: Bool?
    var day: String?
    var generated_at: String?
    var lines: [S68CandLine]?
}

/// 行に出す「◯◯さんかも」
struct S68Hint: Equatable {
    let id: String
    let name: String
    let score: Double
    let decided: Bool

    var text: String { "\(name)さんかも" }
}

/// 名前の候補に混ぜる 1 人分（その人物N の行に付いた候補を集めたもの）
struct S68VoiceGuess: Equatable {
    let target: String
    let name: String
    let mean: Double
    let count: Int

    var reason: String { S68VoiceCands.reason(mean) }
}

/// ロジック（SwiftUI から切り離した純粋な関数。LifeLogTests/S68Tests.swift）
enum S68VoiceCands {
    static let feature = "voicecands"
    /// 行・名前の候補に出す下限の点（仮 0.35。12/7 の 1 日で決めた行の点の下のあたり。答え合わせで直す）
    static let minScore = 0.35
    /// 名前の候補で「声がよく近い」とする点（並べる重みだけ。仮）
    static let closeScore = 0.5
    /// PC は offset を小数 2 けたで返す
    static let offsetTolerance: TimeInterval = 0.011
    /// 行の時刻の合わせ方（/speaker-check と同じ 1 秒）
    static let timeTolerance: TimeInterval = 1
    /// 覚えておく日数
    static let keepDays = 7
    /// 読み直す間（中身が空だった日は 1 時間・中身があれば 12 時間。夜の影は 01:00〜05:00 に前の日を作る）
    static let refetchEmpty: TimeInterval = 3600
    static let refetchFull: TimeInterval = 12 * 3600
    /// 名前の候補の理由の頭（押した数を数えるときの見分けにも使う）
    static let reasonPrefix = "声が近い"

    static func reason(_ mean: Double) -> String { reasonPrefix + String(format: "（%.2f）", mean) }

    /// 読む日（昨日と一昨日。今日の分は PC がまだ作っていない）
    static func days(now: Date, calendar: Calendar = .current) -> [String] {
        [1, 2].compactMap { calendar.date(byAdding: .day, value: -$0, to: now) }.map { PCJSON.dayString($0, calendar: calendar) }
    }

    /// その日を読みに行くか（fetched: 前に読んだ時刻と、そのときの行の数。まだなら nil）
    static func shouldFetch(_ state: (fetched: Date, count: Int)?, now: Date) -> Bool {
        guard let state else { return true }
        let wait = state.count == 0 ? refetchEmpty : refetchFull
        return now.timeIntervalSince(state.fetched) >= wait || now < state.fetched
    }

    /// 答えを読む（available でない・別の日の答えは nil）
    static func decode(_ data: Data, day: String) -> [S68CandLine]? {
        guard let feed = try? JSONDecoder().decode(S68CandFeed.self, from: data), feed.available == true,
              feed.day == nil || feed.day == day else { return nil }
        return feed.lines ?? []
    }

    /// 覚えておく行（自分でない人が下限の点以上の候補にいる行だけ。候補の並びはそのまま）
    static func worthKeeping(_ lines: [S68CandLine]) -> [S68CandLine] {
        lines.filter { line in line.cands.contains { $0.id != SpeakerLabeler.selfID && $0.score >= minScore } }
    }

    /// 音声ごとに分ける（同じ音声の中は位置の順）
    static func index(_ lines: [S68CandLine]) -> [String: [S68CandLine]] {
        Dictionary(grouping: lines, by: \.audio).mapValues { $0.sorted { $0.offset < $1.offset } }
    }

    /// 記録の行に当たる候補の行。同じ音声で offset が 0.011 秒以内、無ければ同じ音声で line_time が 1 秒以内
    static func match(audio: String?, offset: TimeInterval?, time: Date, in lines: [S68CandLine]) -> S68CandLine? {
        guard let audio else { return nil }
        let same = lines.filter { $0.audio == audio }
        if let offset, let hit = same.min(by: { abs($0.offset - offset) < abs($1.offset - offset) }),
           abs(hit.offset - offset) <= offsetTolerance {
            return hit
        }
        return same.first { candidate in
            guard let text = candidate.line_time, let when = PCJSON.date(text) else { return false }
            return abs(when.timeIntervalSince(time)) < timeTolerance
        }
    }

    /// 候補の 1 位（決めた人がいればその人、無ければ点のいちばん高い人）
    static func top(_ cands: [S68Cand]) -> S68Cand? {
        cands.first { $0.decided == true } ?? cands.max { $0.score < $1.score }
    }

    /// 行に出す「◯◯さんかも」。出さないときは nil。
    /// current: 今の札（speakerID）。named: 名前のある人（自分・隠した人を除く）なら表示名、それ以外は nil
    static func hint(current: String?, media: Bool, cands: [S68Cand], named: (String) -> String?) -> S68Hint? {
        guard !media, let first = Self.top(cands) else { return nil }
        guard first.id != SpeakerLabeler.selfID, first.score >= minScore, first.id != current,
              let name = named(first.id) else { return nil }
        // 1 位と 2 位が僅差なら出さずに保留する（決めた人が 1 位のときは出す。2026-12-14 のレビュー。R1214Rules.swift）
        if R1214.voiceCandTooClose(cands, top: first) { return nil }
        return S68Hint(id: first.id, name: name, score: first.score, decided: first.decided == true)
    }

    /// 人物N（id）の行に付いた候補を集める（行ごとに hint と同じ決まりで 1 人。行の多い順・点の高い順）
    static func guesses(for id: String, lineCands: [[S68Cand]], named: (String) -> String?) -> [S68VoiceGuess] {
        var sums: [String: (name: String, total: Double, count: Int)] = [:]
        for cands in lineCands {
            guard let found = Self.hint(current: id, media: false, cands: cands, named: named) else { continue }
            var entry: (name: String, total: Double, count: Int) = sums[found.id] ?? (name: found.name, total: 0, count: 0)
            entry.total += found.score
            entry.count += 1
            sums[found.id] = entry
        }
        return sums.map { S68VoiceGuess(target: $0.key, name: $0.value.name, mean: $0.value.total / Double($0.value.count),
                                        count: $0.value.count) }
            .sorted { $0.count != $1.count ? $0.count > $1.count : ($0.mean != $1.mean ? $0.mean > $1.mean : $0.target < $1.target) }
    }

    /// 名前の候補の並べる重み（声がよく近ければ 4・そうでなければ 2。VoiceClues の「声が似ている」と同じ）
    static func rank(_ guess: S68VoiceGuess) -> Int { guess.mean >= closeScore ? 4 : 2 }

    /// 名前の候補の理由が PC の声の候補から来たか（押した数を数えるため）
    static func isVoiceCand(_ reasons: [String]) -> Bool { reasons.contains { $0.hasPrefix(reasonPrefix + "（") } }

    /// 表示名を引く（名前のある人だけ。自分・名前の無い人物N・隠した人は nil）
    static func namedLookup(_ people: [SpeakerLabeler.Person]) -> (String) -> String? {
        var names: [String: String] = [:]
        for p in people where p.isNamed && !p.isSelf && p.hidden != true {
            if let name = p.name { names[p.id] = name }
        }
        return { names[$0] }
    }
}

/// 読んだ候補の置き場所（Application Support の s68-voice-cands.json。日ごと・keepDays 日まで）。どのスレッドからでもよい
enum S68CandStore {
    struct Day: Codable {
        var fetched: Date
        var count: Int
        var lines: [S68CandLine]
    }

    private static let url = URL.applicationSupportDirectory.appendingPathComponent("s68-voice-cands.json")
    private static let lock = NSLock()
    nonisolated(unsafe) private static var cache: [String: Day]?
    nonisolated(unsafe) private static var indexes: [String: [String: [S68CandLine]]] = [:]

    private static func loadLocked() -> [String: Day] {
        if let cache { return cache }
        let all = (try? Data(contentsOf: url)).flatMap { try? JSONDecoder().decode([String: Day].self, from: $0) } ?? [:]
        cache = all
        return all
    }

    /// 前に読んだ時刻と、そのときの行の数（まだなら nil）
    static func state(_ day: String) -> (fetched: Date, count: Int)? {
        lock.lock()
        defer { lock.unlock() }
        return loadLocked()[day].map { (fetched: $0.fetched, count: $0.count) }
    }

    /// その日の候補を置き換える（覚えるのは worthKeeping の行だけ。keepDays 日より前は捨てる）
    static func put(day: String, lines: [S68CandLine], now: Date = .now) {
        lock.lock()
        defer { lock.unlock() }
        var all = loadLocked()
        all[day] = Day(fetched: now, count: lines.count, lines: S68VoiceCands.worthKeeping(lines))
        let keep = Set(all.keys.sorted().suffix(S68VoiceCands.keepDays))
        all = all.filter { keep.contains($0.key) }
        cache = all
        indexes = [:]
        guard let data = try? JSONEncoder().encode(all) else { return }
        try? data.write(to: url, options: .atomic)
        WriteMeter.note("s68VoiceCands", data.count)
    }

    /// その日の候補（音声ごと）
    static func index(on day: String) -> [String: [S68CandLine]] {
        lock.lock()
        defer { lock.unlock() }
        if let hit = indexes[day] { return hit }
        let made = S68VoiceCands.index(loadLocked()[day]?.lines ?? [])
        indexes[day] = made
        return made
    }

    /// 記録の行に当たる候補（無ければ空）
    static func cands(for line: ConversationLog.Line, on day: String) -> [S68Cand] {
        guard let audio = line.audio, let list = index(on: day)[audio] else { return [] }
        return S68VoiceCands.match(audio: audio, offset: line.offset, time: line.time, in: list)?.cands ?? []
    }
}

extension Pipeline {
    /// s68: 家の PC の声の候補を読む（話し手の見比べ GET /speaker-check と同じ所から。昨日と一昨日だけ・読み直しは 1〜12 時間あけて）。
    /// PC が古くて受け口が無い（features に無い・404）ときは黙って何もしない。記録・札は変えない
    func applyPCVoiceCands(now: Date = .now) async {
        guard homePC.features.contains(S68VoiceCands.feature) else { return }
        for day in S68VoiceCands.days(now: now) {
            guard S68VoiceCands.shouldFetch(S68CandStore.state(day), now: now) else { continue }
            guard let data = try? await homePC.getJSONData("voice-cands", query: [URLQueryItem(name: "day", value: day)],
                                                           timeout: 10),
                  let lines = S68VoiceCands.decode(data, day: day) else { continue }
            S68CandStore.put(day: day, lines: lines, now: now)
        }
    }

    /// 人物N（ids）の行に付いた PC の声の候補を集める（VoiceClues の名前の候補に混ぜる。読むのは覚えている日だけ）
    func pcVoiceGuesses(for ids: Set<String>) -> [String: [S68VoiceGuess]] {
        let named = S68VoiceCands.namedLookup(people)
        let unnamed = Set(people.filter { ids.contains($0.id) && !$0.isNamed }.map(\.id))
        guard !unnamed.isEmpty else { return [:] }
        var lineCands: [String: [[S68Cand]]] = [:]
        for day in recordedDays().prefix(S68VoiceCands.keepDays + 1) {
            let index = S68CandStore.index(on: day)
            guard !index.isEmpty else { continue }
            for c in conversations(on: day) where c.media == nil {
                for line in c.lines where line.media == nil {
                    guard let id = line.speakerID, unnamed.contains(id), let audio = line.audio,
                          let list = index[audio],
                          let hit = S68VoiceCands.match(audio: audio, offset: line.offset, time: line.time, in: list)
                    else { continue }
                    lineCands[id, default: []].append(hit.cands)
                }
            }
        }
        var out: [String: [S68VoiceGuess]] = [:]
        for (id, list) in lineCands {
            let found = S68VoiceCands.guesses(for: id, lineCands: list, named: named)
            if !found.isEmpty { out[id] = found }
        }
        return out
    }
}

/// 会話の行の下に出す、小さな「◯◯さんかも」（押すと「話者を直す」をその人を選んだ形で開く）
struct S68HintRow: View {
    let hint: S68Hint
    var action: () -> Void

    var body: some View {
        Button {
            Tally.add("s68.cand.tap")
            action()
        } label: {
            Label(hint.text, systemImage: "waveform.badge.magnifyingglass")
                .font(.caption2)
                .foregroundStyle(LL.dim)
                .lineLimit(1)
        }
        .buttonStyle(.borderless)
        .accessibilityLabel("声の候補: \(hint.text)。押すと話者を直す画面を開きます")
    }
}
