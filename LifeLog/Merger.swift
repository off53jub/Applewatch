import Foundation

/// iPhone と時計の両方で同じ時間帯を録っていたら、発言ごとに聞き取りの良いほうの文だけを残す。
/// 時間の重なる行（同じ発言を両方で聞いたもの）をひとかたまりにして、かたまりごとに比べる。
/// 片方でしか聞き取れていない発言は、そのまま残す。
///
/// 文字起こしした行はいったんここに溜め、両方の区切りがそろった時間帯（frontier より前）から
/// 書き出し待ち（outbox）に移す。書き出しに失敗しても outbox に残るので、次の機会に書き直せる。
@MainActor
final class Merger {
    struct Heard: Codable {
        var line: ConversationLog.Line
        /// この行が終わる時刻（次の行の始まりか、区切りの終わり）
        let end: Date
        let fromWatch: Bool
        /// 聞き取れた量と確からしさ。文字数 × 確からしさ（0〜1）
        let weight: Double
    }

    static let window: TimeInterval = 30
    /// 今まで使っていたほうを、相手がこの倍率より良いときだけ乗り換える（細かく行き来しないように）
    private static let switchRatio = 1.2

    private struct State: Codable {
        var held: [Heard] = []
        var outbox: [ConversationLog.Line] = []
        /// 書き出した30秒枠（[始まり, 終わり] の番号の組）。遅れて届いた区切りの同じ枠は捨てる。
        var written: [[Int]] = []
        /// 最後に書き出した行（つなぎ目で同じ話を二度書かないため）
        var lastStart: Date?
        var lastEnd: Date?
        var lastFromWatch: Bool?
        /// 書き出した行の時刻と文の頭（MergerLate.keepFor の 12 時間分。遅れて届いた行が、同じ枠のもう書いた発言と同じかを比べるため。2026-12-14 の 2 回目のレビュー）。
        /// 前の版の merge.json には無いので省ける形（無ければ空）
        var spans: [MergerLate.Span]?
        /// spans を覚え始めた枠の番号。これより前の枠は中身を覚えていないので、前のとおり遅れて届いた行を捨てる
        var spansSince: Int?
    }

    private var state: State
    private static let url = URL.applicationSupportDirectory.appendingPathComponent("merge.json")

    init() {
        try? FileManager.default.createDirectory(at: URL.applicationSupportDirectory, withIntermediateDirectories: true)
        if let data = try? Data(contentsOf: Self.url), var saved = try? JSONDecoder().decode(State.self, from: data) {
            // 前の版から上げた端末: いまより前に書いた枠は中身を覚えていない
            if saved.spansSince == nil { saved.spansSince = Self.index(.now) }
            state = saved
        } else {
            state = State()
            state.spansSince = Int.min
        }
    }

    var outbox: [ConversationLog.Line] { state.outbox }
    var hasHeld: Bool { !state.held.isEmpty }

    /// その音声の行が、まだ書き出していないまま残っているか（版 10。PC から先に入れた区切りに、あとから話者を付けるとき）
    func holds(_ audio: String) -> Bool {
        state.held.contains { $0.line.audio == audio } || state.outbox.contains { $0.audio == audio }
    }

    /// 1つの区切りの行を足す。アプリが途中で終わって同じ区切りをもう一度文字起こししたときは足さない。
    func add(_ heard: [Heard]) {
        guard let name = heard.first?.line.audio else { return }
        let known = state.held.contains { $0.line.audio == name } || state.outbox.contains { $0.audio == name }
        guard !known else { return }
        state.held += heard
        save()
    }

    /// frontier より前の枠を、良いほうを選んで outbox に移す。
    /// 遅れて届いたので使わなかった時計の枠を、その音声の名前で返す（1枠につき1つ）。
    @discardableResult
    func release(before frontier: Date) -> [String] {
        let limit = Self.index(frontier)
        let ready = state.held.filter { Self.index($0.line.time) < limit }
        guard !ready.isEmpty else { return [] }
        state.held.removeAll { Self.index($0.line.time) < limit }

        var out: [ConversationLog.Line] = []
        var late: [String] = []
        let windows = Dictionary(grouping: ready) { Self.index($0.line.time) }
        for w in windows.keys.sorted() {
            guard let items = windows[w] else { continue }
            // 先に書いた枠に遅れて届いた行は、その枠でもう書いた発言と時刻・中身を比べ、別の発言だけ足す
            // （前は枠ごと捨てていて、先の発言が冒頭 2 秒だけでも、同じ枠の 25 秒の別の発言が落ちていた。2026-12-14 の 2 回目のレビュー）。
            // 中身を覚えていない古い枠（この版より前に書いた枠）は前のとおり捨てる
            guard !isWritten(w) else {
                let keep = w >= max(state.spansSince ?? Int.max, Self.index(.now.addingTimeInterval(-MergerLate.keepFor)))
                    ? MergerLate.keep(items, written: state.spans ?? [], spokenEnd: Self.spokenEnd) : []
                let picked = keep.contains(where: \.fromWatch) && keep.contains(where: { !$0.fromWatch }) ? choose(keep) : keep
                for heard in picked {
                    out.append(heard.line)
                    remember(heard)
                }
                let used = Set(picked.compactMap(\.line.audio))
                late += Set(items.filter(\.fromWatch).compactMap(\.line.audio)).subtracting(used)
                continue
            }
            let phone = items.filter { !$0.fromWatch }
            let watch = items.filter { $0.fromWatch }
            let pick = phone.isEmpty || watch.isEmpty ? (phone.isEmpty ? watch : phone) : choose(items)
            for heard in pick {
                // 片方から乗り換えたところで、前の行と同じ時間にかぶる行は飛ばす（同じ話を二度書かない）
                if let fromWatch = state.lastFromWatch, fromWatch != heard.fromWatch,
                   let start = state.lastStart, let end = state.lastEnd,
                   heard.line.time >= start, heard.line.time < end.addingTimeInterval(-1) {
                    continue
                }
                out.append(heard.line)
                remember(heard)
                state.lastStart = heard.line.time
                state.lastEnd = Self.spokenEnd(heard)
                state.lastFromWatch = heard.fromWatch
            }
            markWritten(w)
        }
        state.outbox += out
        state.outbox.sort { $0.time < $1.time }
        // 2日より前の枠は覚えておかなくてよい
        let old = Self.index(.now.addingTimeInterval(-2 * 24 * 3600))
        state.written.removeAll { $0[1] < old }
        let spanOld = Date.now.addingTimeInterval(-MergerLate.keepFor)
        state.spans?.removeAll { $0.start < spanOld }
        save()
        return late
    }

    /// 書き出した行の時刻と中身を覚える（遅れて届いた行と比べる）
    private func remember(_ heard: Heard) {
        state.spans = (state.spans ?? []) + [MergerLate.Span(start: heard.line.time, end: Self.spokenEnd(heard),
                                                                text: String(heard.line.text.prefix(MergerLate.headChars)))]
    }

    /// 同じ枠の iPhone と時計の行から、発言ごとに良いほうを選ぶ（時刻順に返す）。
    private func choose(_ items: [Heard]) -> [Heard] {
        // 時間の重なる行（前の行が言い終わる2秒後までに始まる行）をひとかたまりにする
        var groups: [[Heard]] = []
        var groupEnd = Date.distantPast
        for heard in items.sorted(by: { $0.line.time < $1.line.time }) {
            if !groups.isEmpty, heard.line.time < groupEnd.addingTimeInterval(Self.overlapSlack) {
                groups[groups.count - 1].append(heard)
                groupEnd = max(groupEnd, Self.spokenEnd(heard))
            } else {
                groups.append([heard])
                groupEnd = Self.spokenEnd(heard)
            }
        }
        var result: [Heard] = []
        var current = state.lastFromWatch ?? false
        for group in groups {
            let phone = group.filter { !$0.fromWatch }
            let watch = group.filter(\.fromWatch)
            // 片方でしか聞き取れていない発言は、そのまま使う
            guard !phone.isEmpty, !watch.isEmpty else {
                result += group
                continue
            }
            let phoneScore = phone.reduce(0) { $0 + $1.weight }
            let watchScore = watch.reduce(0) { $0 + $1.weight }
            let (mine, other) = current ? (watchScore, phoneScore) : (phoneScore, watchScore)
            if mine * Self.switchRatio < other { current.toggle() }
            result += current ? watch : phone
        }
        return result
    }

    /// 同じ発言とみなす、時刻のずれ
    private static let overlapSlack: TimeInterval = 2

    /// 行を言い終わったころ。end は次の行の始まりまでなので、黙っていた時間を含まないよう文字数から見積もる。
    nonisolated static func spokenEnd(_ heard: Heard) -> Date {
        min(heard.end, heard.line.time.addingTimeInterval(max(1.5, Double(heard.line.text.count) * 0.2)))
    }

    /// outbox の先頭から count 行を書き出し終えた
    func sent(_ count: Int) {
        state.outbox.removeFirst(min(count, state.outbox.count))
        save()
    }

    private static func index(_ time: Date) -> Int {
        Int((time.timeIntervalSince1970 / window).rounded(.down))
    }

    private func isWritten(_ w: Int) -> Bool {
        state.written.contains { $0[0] <= w && w <= $0[1] }
    }

    private func markWritten(_ w: Int) {
        guard !isWritten(w) else { return }
        if let i = state.written.firstIndex(where: { $0[1] == w - 1 }) {
            state.written[i][1] = w
        } else {
            state.written.append([w, w])
        }
    }

    private func save() {
        guard let data = try? JSONEncoder().encode(state) else { return }
        try? data.write(to: Self.url, options: .atomic)
    }
}

/// 書き出し済みの 30 秒枠に遅れて届いた行のうち、まだ書いていない発言だけを残す（2026-12-14 の 2 回目のレビュー。テストは LifeLogTests/R1214cTests.swift）。
/// 同じ発言とみなすのは「時刻が重なり（前後 2 秒まで）、中身が似ている」とき。時刻が重ならない・中身が違う行は別の発言として足す。
enum MergerLate {
    /// 書き出した 1 行（始まり・言い終わったころ・文）
    struct Span: Codable, Equatable, Sendable {
        let start: Date
        let end: Date
        let text: String
    }

    /// 時刻のずれ（Merger の overlapSlack と同じ 2 秒）
    static let slack: TimeInterval = 2
    /// 覚えておく長さ（時計が外出中に溜めて、あとでまとめて送る 1 日の分を見込む。merge.json を大きくしないよう文は頭だけ。仮）
    static let keepFor: TimeInterval = 12 * 3600
    /// 覚えておく文の頭の文字数（比べるときも両方この長さにそろえる。仮）
    static let headChars = 24
    /// 中身が似ているとみなす近さ（2 文字ずつの組の重なり。0〜1。仮）
    static let similar = 0.3

    static func keep(_ items: [Merger.Heard], written: [Span], spokenEnd: (Merger.Heard) -> Date) -> [Merger.Heard] {
        items.filter { heard in
            let end = spokenEnd(heard)
            return !written.contains { span in
                heard.line.time < span.end.addingTimeInterval(slack) && end.addingTimeInterval(slack) > span.start
                    && same(heard.line.text, span.text)
            }
        }
    }

    /// 同じ発言の聞き取り違いか（空白・句読点を外して、片方がもう片方に入る・2 文字ずつの組が similar 以上重なる）
    static func same(_ a: String, _ b: String) -> Bool {
        let x = String(normalize(a).prefix(headChars)), y = String(normalize(b).prefix(headChars))
        if x.isEmpty || y.isEmpty { return x == y }
        if x.contains(y) || y.contains(x) { return true }
        return dice(x, y) >= similar
    }

    static func normalize(_ s: String) -> String {
        String(s.lowercased().filter { !$0.isWhitespace && !$0.isPunctuation && !$0.isSymbol })
    }

    /// 2 文字ずつの組の重なり（Dice 係数）
    static func dice(_ a: String, _ b: String) -> Double {
        func pairs(_ s: String) -> [String] {
            let c = Array(s)
            guard c.count >= 2 else { return [s] }
            return (0..<(c.count - 1)).map { String(c[$0...($0 + 1)]) }
        }
        let pa = pairs(a)
        var pb = pairs(b)
        var hit = 0
        for p in pa {
            if let i = pb.firstIndex(of: p) {
                hit += 1
                pb.remove(at: i)
            }
        }
        return Double(2 * hit) / Double(pa.count + pairs(b).count)
    }
}
