import Foundation
import Observation
import SwiftUI

/// 1日の正本（2026-11-15。強化案 57）。母艦が PLAUD の文を土台に、アプリの行から話し手と時刻を重ねて1本にしたもの
/// （母艦の scripts/Build-Canonical.py。形の正本は母艦の docs/scripts.md）。家の PC の GET /canonical?day=（features の "canonical"）で
/// 読み、1日の画面（DayView）の「正本で見る」で見せる。読むだけ（アプリの記録は変えない）。日ごとに端末に写しを置く（同期しない）。
/// 2026-12-14（外部レビュー 2 回目）: 母艦の印（食い違い・補足候補・話し手の保留・票の数）も読む。正本の行は見せるだけで、
/// 約束・TODO を作る道（iPhone・家の PC）はこの行を使っていない（使うようにするときは、食い違いの印のある行を確定にしない）。

struct CanonicalLine: Codable, Equatable, Identifiable {
    /// 並びの番号（同じ時刻の行もあるので）
    var id: Int
    /// "HH:MM:SS"
    var time: String
    /// "plaud"（PLAUD の文）・"app"（アプリの行）
    var source: String
    var speaker: String? = nil
    /// "app"・"line"（当たったアプリの行から）・"turn"（同じ PLAUD の話し手からの推定）・"mixed"
    var speakerHow: String? = nil
    var plaudSpeaker: String? = nil
    var text: String
    /// 母艦の印（2026-12-14 外部レビュー 2 回目。どれも無ければ nil）。
    /// 要の言葉（時刻・日付・数字・否定・人）が食い違う相手の行の時刻（conflict_with）とわけ（conflict_why）。
    /// 印のある行は、どちらが正しいか決めていない（約束・TODO の確定に使わない）
    var conflictWith: [String]? = nil
    var conflictWhy: [String]? = nil
    /// PLAUD の発話の近くでアプリだけが拾った別の文（補足の候補。near_plaud）
    var nearPlaud: Bool? = nil
    /// 確かさの低い 1 票だけなので、話し手を付けなかった（speaker_held）
    var speakerHeld: Bool? = nil
    /// 話し手を支えた行の数（speaker_votes）
    var speakerVotes: Int? = nil

    var isPlaud: Bool { source == "plaud" }

    /// 食い違いの印があるか
    var hasConflict: Bool { !(conflictWith ?? []).isEmpty }

    /// 話し手の出し方（推定は「?」をつける。話し手を保留した行はそう書く）
    var who: String {
        if let speaker {
            return speakerHow == "turn" ? speaker + "?" : speaker
        }
        let held = speakerHeld == true
        if let plaudSpeaker { return "PLAUD " + plaudSpeaker + (held ? "（保留）" : "") }
        return held ? "話し手は保留" : "話し手不明"
    }
}

/// 1日の正本の、ひとつの時（"09"）の行
struct CanonicalHour: Identifiable, Equatable {
    var id: String
    var lines: [CanonicalLine]
}

struct CanonicalDay: Codable, Equatable {
    var day: String
    var generated_at: String? = nil
    var lines: [CanonicalLine] = []
    var fetched: Date? = nil

    var plaudCount: Int {
        var n = 0
        for l in lines where l.isPlaud { n += 1 }
        return n
    }

    var speakerCount: Int {
        var n = 0
        for l in lines where l.speaker != nil { n += 1 }
        return n
    }
}

enum CanonicalRules {
    static let lineLimit = 12000
    static let recentDays = 14
    static let sources: [String] = ["plaud", "app"]
    static let hows: [String] = ["app", "line", "turn", "mixed"]

    private struct RawLine: Decodable {
        var time: String?
        var source: String?
        var speaker: LossyRow<String>?
        var speaker_how: LossyRow<String>?
        var plaud_speaker: LossyRow<String>?
        var text: String?
        // 2026-12-14: 母艦の印（省けるキー。形が違えば読まない）
        var conflict_with: LossyRow<[LossyRow<String>]>?
        var conflict_why: LossyRow<[LossyRow<String>]>?
        var near_plaud: LossyRow<Bool>?
        var speaker_held: LossyRow<Bool>?
        var speaker_votes: LossyRow<Int>?
    }

    /// 食い違いの相手の時刻・わけの数の上限（PC の canonical.CONFLICT_MAX と同じ）
    static let conflictLimit = 6
    /// 食い違いの印の、正本の行に出す短い 1 行
    static let conflictMark = "時刻に別の記録あり"

    private struct RawDay: Decodable {
        var available: Bool?
        var day: String?
        var generated_at: String?
        var lines: [LossyRow<RawLine>]?
    }

    /// "HH:MM:SS" か
    static func isClock(_ text: String?) -> Bool {
        guard let text, text.count == 8 else { return false }
        let chars: [Character] = Array(text)
        guard chars[2] == ":", chars[5] == ":" else { return false }
        let digits: [Character] = [chars[0], chars[1], chars[3], chars[4], chars[6], chars[7]]
        for ch in digits where !(ch.isASCII && ch.isNumber) { return false }
        guard let h = Int(String(chars[0...1])), let m = Int(String(chars[3...4])), let s = Int(String(chars[6...7])) else {
            return false
        }
        return h < 24 && m < 60 && s < 60
    }

    /// GET /canonical の答え。読めない・{"available": false}・違う日なら nil（前の写しのままにする）
    static func decode(_ data: Data, day: String) -> CanonicalDay? {
        guard let raw = try? JSONDecoder().decode(RawDay.self, from: data), raw.available == true else { return nil }
        guard raw.day == day else { return nil }
        var lines: [CanonicalLine] = []
        for row in raw.lines ?? [] {
            guard let r = row.value, let time = r.time, isClock(time),
                  let source = r.source, sources.contains(source),
                  let text = MothershipFeeds.cut(r.text, 600) else { continue }
            var line = CanonicalLine(id: lines.count, time: time, source: source, text: text)
            line.speaker = MothershipFeeds.cut(r.speaker?.value, 20)
            if let how = r.speaker_how?.value, hows.contains(how), line.speaker != nil { line.speakerHow = how }
            line.plaudSpeaker = MothershipFeeds.cut(r.plaud_speaker?.value, 20)
            readMarks(r, into: &line)
            lines.append(line)
            if lines.count >= lineLimit { break }
        }
        return CanonicalDay(day: day, generated_at: raw.generated_at, lines: sortedByTime(lines))
    }

    /// 母艦の印を読む（形の合うものだけ）
    private static func readMarks(_ r: RawLine, into line: inout CanonicalLine) {
        var others: [String] = []
        for t in r.conflict_with?.value ?? [] {
            if let t = t.value, isClock(t), t != line.time, !others.contains(t) { others.append(t) }
        }
        if !others.isEmpty {
            line.conflictWith = Array(others.prefix(conflictLimit))
            var whys: [String] = []
            for w in r.conflict_why?.value ?? [] {
                if let w = MothershipFeeds.cut(w.value, 8), !whys.contains(w) { whys.append(w) }
            }
            if !whys.isEmpty { line.conflictWhy = Array(whys.prefix(conflictLimit)) }
        }
        if r.near_plaud?.value == true { line.nearPlaud = true }
        if r.speaker_held?.value == true, line.speaker == nil { line.speakerHeld = true }
        if let votes = r.speaker_votes?.value, votes > 0, line.speaker != nil { line.speakerVotes = votes }
    }

    /// 食い違いの印のある行の相手（印の時刻の行。その中にこちらの時刻を印に持つ行があれば、それだけ）
    static func partners(of line: CanonicalLine, in lines: [CanonicalLine]) -> [CanonicalLine] {
        guard let times = line.conflictWith, !times.isEmpty else { return [] }
        let at = lines.filter { $0.id != line.id && times.contains($0.time) }
        let mutual = at.filter { ($0.conflictWith ?? []).contains(line.time) }
        return mutual.isEmpty ? at : mutual
    }

    /// 正本の行に出す短い 1 行（印が無ければ nil）
    static func conflictLabel(_ line: CanonicalLine) -> String? {
        guard line.hasConflict else { return nil }
        let why = (line.conflictWhy ?? []).joined(separator: "・")
        return why.isEmpty ? conflictMark : conflictMark + "（" + why + "）"
    }

    /// 時刻の順（同じ時刻は元の並びのまま）。番号は並べたあとの順に振り直す
    static func sortedByTime(_ lines: [CanonicalLine]) -> [CanonicalLine] {
        var keyed: [CanonicalLine] = lines
        keyed.sort { a, b in a.time != b.time ? a.time < b.time : a.id < b.id }
        var out: [CanonicalLine] = []
        for (i, l) in keyed.enumerated() {
            var copy = l
            copy.id = i
            out.append(copy)
        }
        return out
    }

    /// 時（"09"）ごとのまとまり
    static func hours(_ lines: [CanonicalLine]) -> [CanonicalHour] {
        var out: [CanonicalHour] = []
        for l in lines {
            let h: String = String(l.time.prefix(2))
            if let last = out.last, last.id == h {
                out[out.count - 1].lines.append(l)
            } else {
                out.append(CanonicalHour(id: h, lines: [l]))
            }
        }
        return out
    }
}

// MARK: - 読み込み

@MainActor
@Observable
final class CanonicalBook {
    static let shared = CanonicalBook()

    private(set) var days: [String: CanonicalDay] = [:]
    /// 新しい分を読めなかった日
    private(set) var stale: Set<String> = []
    @ObservationIgnored private var tried: [String: Date] = [:]

    nonisolated static let folder = "canonical"
    private static let again: TimeInterval = 60

    private static func dayURL(_ day: String) -> URL {
        URL.applicationSupportDirectory.appendingPathComponent(folder, isDirectory: true).appendingPathComponent(day + ".json")
    }

    private static func readDay(_ day: String) -> CanonicalDay? {
        guard let data = try? Data(contentsOf: dayURL(day)) else { return nil }
        return try? JSONDecoder().decode(CanonicalDay.self, from: data)
    }

    private static func writeDay(_ value: CanonicalDay) {
        guard let data = try? JSONEncoder().encode(value) else { return }
        let dir = URL.applicationSupportDirectory.appendingPathComponent(folder, isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? data.write(to: dayURL(value.day), options: .atomic)
    }

    func day(_ day: String) -> CanonicalDay? { days[day] }

    /// その日の写しを読み、家の PC から読み直す（同じ日は1分に1回まで）
    func refresh(day: String, pc: HomePC, force: Bool = false) async {
        if days[day] == nil, let saved = Self.readDay(day) { days[day] = saved }
        guard pc.isConfigured, OneTimeline.isRecent(day, now: .now) else { return }
        if !force, let at = tried[day], Date.now.timeIntervalSince(at) < Self.again { return }
        tried[day] = .now
        guard pc.shouldTry, pc.features.contains("canonical") else {
            stale.insert(day)
            return
        }
        do {
            let data = try await pc.getJSONData("canonical", query: [URLQueryItem(name: "day", value: day)], timeout: 20)
            if var parsed = CanonicalRules.decode(data, day: day) {
                parsed.fetched = .now
                days[day] = parsed
                Self.writeDay(parsed)
                stale.remove(day)
                Tally.add("canonical.fetched")
            } else {
                stale.insert(day)
            }
        } catch {
            stale.insert(day)
        }
        prune()
    }

    private func prune() {
        let dir = URL.applicationSupportDirectory.appendingPathComponent(Self.folder, isDirectory: true)
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: dir.path) else { return }
        for name in names where name.hasSuffix(".json") {
            let d = String(name.dropLast(5))
            if !OneTimeline.isRecent(d, now: .now) {
                try? FileManager.default.removeItem(at: dir.appendingPathComponent(name))
                days.removeValue(forKey: d)
            }
        }
    }
}

// MARK: - 画面

/// 1日の正本の1行
struct CanonicalLineRow: View {
    let line: CanonicalLine
    /// 食い違いの印の相手の行（印が無ければ空）
    var partners: [CanonicalLine] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Text(line.time).font(.caption.monospacedDigit()).foregroundStyle(LL.dim)
                Text(line.who).font(.caption.bold())
                Spacer(minLength: 0)
                if line.nearPlaud == true {
                    Text("補足候補").font(.caption2).foregroundStyle(LL.dim)
                }
                Text(line.isPlaud ? "PLAUD" : "アプリ")
                    .font(.caption2)
                    .foregroundStyle(line.isPlaud ? LL.accent : LL.dim)
            }
            Text(line.text).font(.callout)
            // 2026-12-14: 食い違う記録がある行は短い 1 行だけ。開くと 2 つの候補を並べる（どちらが正しいかは決めない）
            if let label = CanonicalRules.conflictLabel(line) {
                DisclosureGroup {
                    ForEach([line] + partners) { candidate in
                        VStack(alignment: .leading, spacing: 1) {
                            Text(candidate.time + "　" + candidate.who + "　" + (candidate.isPlaud ? "PLAUD" : "アプリ"))
                                .font(.caption2.monospacedDigit()).foregroundStyle(LL.dim)
                            Text(candidate.text).font(.caption)
                        }
                    }
                } label: {
                    Text(label).font(.caption).foregroundStyle(LL.dim)
                }
            }
        }
        .padding(.vertical, 1)
    }
}

/// 1日の画面の「正本で見る」
struct CanonicalDayView: View {
    @Environment(Pipeline.self) private var pipeline
    let day: String

    var body: some View {
        let book = CanonicalBook.shared
        let value: CanonicalDay? = book.day(day)
        let groups: [CanonicalHour] = CanonicalRules.hours(value?.lines ?? [])
        LLList {
            if let value {
                Section {
                    Text("PLAUD のある時間は PLAUD の文に、アプリの行から話し手と時刻を重ねました。PLAUD の無い時間はアプリの行です。「?」の付いた話し手は推定です。")
                        .font(.footnote).foregroundStyle(LL.dim)
                    LabeledContent("行", value: "\(value.lines.count)（PLAUD \(value.plaudCount)・アプリ \(value.lines.count - value.plaudCount)）")
                    LabeledContent("話し手が分かる行", value: "\(value.speakerCount)")
                    if book.stale.contains(day), let fetched = value.fetched {
                        Text("家の PC につながらないので、" + HomeFeeds.clock(fetched) + " に読んだ分を出しています。")
                            .font(.caption).foregroundStyle(LL.dim)
                    }
                }
            }
            ForEach(groups) { group in
                Section(group.id + ":00") {
                    ForEach(group.lines) { line in
                        CanonicalLineRow(line: line, partners: CanonicalRules.partners(of: line, in: value?.lines ?? []))
                    }
                }
            }
        }
        .overlay {
            if value == nil {
                ContentUnavailableView("この日の正本はまだありません", systemImage: "text.document",
                                       description: Text("家の PC が記録の正本を配るのは直近 14 日の分です。家の PC が作るまで、少し待ってください。"))
            }
        }
        .task(id: day) { await book.refresh(day: day, pc: pipeline.homePC) }
        .refreshable { await book.refresh(day: day, pc: pipeline.homePC, force: true) }
    }
}
