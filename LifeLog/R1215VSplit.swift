import Foundation
import Observation

// 2026-12-15: 1 つの声（名前の無い人物N）に 2 人が混ざっていたら、分けて、それぞれに「この声は誰？」を聞く。
// 家の PC（pc/voicesplit.py）が見つける。同じ場面でかわるがわる話していた 2 人は、前の決まり（splitcand の mixed）では
// 「同じ人の声の揺れ」とみなされて分からなかった。声の高さ（男の人と女の人くらいの差）で見分ける。しきい値はすべて仮。
// - GET /voice-split（features "voicesplit"）→ {"available", "items": [{"id", "status": "split"|"too_few", "speaker_id",
//   "asked", "by", "move": [{"day", "time"（ISO）}], "keep_samples", "move_samples", "expires"}]}
// - POST /voice-split {"speaker_id"}: 「2 人以上が混ざっている」を押した声を、ゆるい決まりで分けてもらう頼み
//   （MothershipOutbox にためる。家の PC につながらないときは、つながったときに送る）
// 端末ですること（本人の端末だけが記録の話し手を直す）:
// - 新しい人物N を作り（名前なし）、移す行だけをその人にする（Pipeline.applySplit。声の特徴は使わない＝覚えた声は変えない）。
// - 名前のある人・自分・記録に出さない人は分けない。自動の分は「もう聞かない」にした声も分けない。まとめない・名前を付けない。
// - 元に戻せる: 分けた記録（移した行の時刻）を控え、人の画面の「元に戻す」で行を元の人物N に戻し、作った人物N を消す。
//   どちらかに名前を付けたあとは戻さない（人の画面で直す）。
// - 分けたら、2 つの声それぞれに「この声は誰？」を端末の中で作る（確かめ待ちの列の終わりに足す。答えは S29NReviewApply が
//   端末の人に届ける。母艦へは送らない）。元の人物N の母艦の問いは、分けている間は出さない（中身が 2 人ぶん混ざっているため）。
// 知らせは足さない。記録（Tally）には数だけ。

struct R1215VSample: Codable, Equatable, Sendable {
    var day: String? = nil
    var time: String? = nil
    var text: String? = nil
}

struct R1215VLine: Codable, Equatable, Sendable {
    var day: String
    var time: String
}

struct R1215VSplitItem: Codable, Equatable, Identifiable, Sendable {
    var id: String
    var status: String
    var speaker_id: String
    var asked: Bool? = nil
    var by: String? = nil
    var move: [R1215VLine]? = nil
    var move_count: Int? = nil
    var keep_count: Int? = nil
    var keep_samples: [R1215VSample]? = nil
    var move_samples: [R1215VSample]? = nil
    var made_on: String? = nil
    var expires: String? = nil
}

/// 端末で分けた記録（元に戻すため）
struct R1215VRecord: Codable, Equatable, Identifiable, Sendable {
    /// 家の PC の案の id
    var id: String
    /// 元の人物N の番号（多いほうの声が残る）
    var source: String
    /// 新しく作った人物N の番号（少ないほうの声）
    var target: String
    /// 移した行の時刻（1970 からの秒）
    var times: [Double]
    /// 移した行の日
    var days: [String]
    /// 分けた日（"YYYY-MM-DD"）
    var on: String
    var asked: Bool
    var undone: Bool? = nil
}

enum R1215VRules {
    static let feature = "voicesplit"
    static let path = "voice-split"
    /// 端末の中で作る「この声は誰？」の id の頭（母艦へは送らない）
    static let localPrefix = "r1215v-"
    static let mixedLabel = "2 人以上が混ざっている"
    /// 移す行がこれより少なければ分けない（家の PC と端末の記録がずれているとき）
    static let minLines = 5
    /// PC の時刻と端末の行の時刻を同じとみなす秒
    static let matchSeconds: TimeInterval = 0.5
    static let defaultChoices: [String] = ["自分", "知らない人"]

    private struct Feed: Decodable {
        var available: Bool?
        var items: [LossyRow<R1215VSplitItem>]?
    }

    /// GET /voice-split の中身（読めない・available false なら nil）
    static func parse(_ data: Data) -> [R1215VSplitItem]? {
        guard let feed = try? JSONDecoder().decode(Feed.self, from: data), feed.available == true else { return nil }
        return (feed.items ?? []).compactMap(\.value).filter { HomeFeeds.isID($0.id) && isNumber($0.speaker_id) }
    }

    static func isNumber(_ text: String) -> Bool {
        !text.isEmpty && text.count <= 12 && text.allSatisfy { $0.isASCII && $0.isNumber }
    }

    /// "2026-12-11T15:13:23.040Z"（小数の秒は省ける）
    static func date(_ iso: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: iso) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: iso)
    }

    /// 分けてよい声か: 端末にいる、名前の無い人（自分・記録に出さない人でない）。自動の分は「もう聞かない」の声も分けない
    static func canSplit(_ number: String, asked: Bool, people: [SpeakerLabeler.Person]) -> Bool {
        guard let p = people.first(where: { $0.id == number }) else { return false }
        if p.isNamed || p.isSelf || p.hidden == true { return false }
        return asked || p.quiet != true
    }

    /// 移す行: その人物N の行（放送の行でない）で、PC の時刻に matchSeconds 以内で合うもの
    static func pick(_ lines: [ConversationLog.Line], source: String, wanted: [Date]) -> [ConversationLog.Line] {
        let sorted = wanted.sorted()
        guard !sorted.isEmpty else { return [] }
        return lines.filter { line in
            guard line.speakerID == source, line.media == nil else { return false }
            return near(line.time, in: sorted)
        }
    }

    /// 並べた時刻の中に、t に matchSeconds 以内のものがあるか（二分探し）
    static func near(_ t: Date, in sorted: [Date]) -> Bool {
        var lo = 0
        var hi = sorted.count
        while lo < hi {
            let mid = (lo + hi) / 2
            if sorted[mid] < t { lo = mid + 1 } else { hi = mid }
        }
        for i in [lo - 1, lo] where i >= 0 && i < sorted.count {
            if abs(sorted[i].timeIntervalSince(t)) <= matchSeconds { return true }
        }
        return false
    }

    /// 分けたあとの 2 つの「この声は誰？」（端末の中だけ。元の問いの名前のボタンを引き継ぐ）
    static func localItems(record: R1215VRecord, item: R1215VSplitItem, base: ReviewItem?, today: Date,
                           calendar: Calendar = .current) -> [ReviewItem] {
        let end = calendar.date(byAdding: .day, value: ReviewRules.lifeDays, to: today) ?? today
        let expires = ReviewRules.dayKey(end, calendar: calendar)
        let choices = choicesFrom(base)
        let keep = ReviewItem(id: localPrefix + record.id + "-a", kind: "voice",
                              question: "人物\(record.source) の声を 2 人に分けました（仮）。残ったほうの声は誰ですか？",
                              answer: "pick", choices: choices, expires: expires,
                              speaker_id: record.source, samples: samples(item.keep_samples))
        let moved = ReviewItem(id: localPrefix + record.id + "-b", kind: "voice",
                               question: "人物\(record.source) から分けた声（人物\(record.target)）は誰ですか？",
                               answer: "pick", choices: choices, expires: expires,
                               speaker_id: record.target, samples: samples(item.move_samples))
        return [keep, moved]
    }

    /// 元の問いの名前のボタン（「人物N」のボタンは外す）。無ければ「自分」「知らない人」
    static func choicesFrom(_ base: ReviewItem?) -> [String] {
        let list = (base?.choices ?? []).filter { !$0.contains("人物") && !$0.isEmpty }
        return list.isEmpty ? defaultChoices : list
    }

    static func samples(_ list: [R1215VSample]?) -> [ReviewItem.Sample]? {
        let out = (list ?? []).map { ReviewItem.Sample(day: $0.day, time: $0.time, text: $0.text) }
        return out.isEmpty ? nil : out
    }

    /// いま分けている声（戻していない）の番号
    static func activeNumbers(_ records: [R1215VRecord]) -> Set<String> {
        var out = Set<String>()
        for r in records where r.undone != true {
            out.insert(r.source)
            out.insert(r.target)
        }
        return out
    }

    /// 確かめ待ちの列: 分けている声の母艦の「この声は誰？」は出さず、端末の 2 つの問い（戻していないもの）を足す
    static func merged(_ items: [ReviewItem], records: [R1215VRecord], locals: [ReviewItem]) -> [ReviewItem] {
        let active = activeNumbers(records)
        let kept = items.filter { item in
            guard S29NReviewLink.isNameAsk(item), let n = S26VVoice.number(item) else { return true }
            return !active.contains(n)
        }
        let known = Set(kept.map(\.id))
        let liveLocals = locals.filter { item in
            guard let n = item.speaker_id else { return false }
            return active.contains(n) && !known.contains(item.id)
        }
        return kept + liveLocals
    }

    /// 「2 人以上が混ざっている」を出す問いか（話し手を聞く問いで、番号の人が端末の名前の無い人）
    static func mixedOffered(_ item: ReviewItem, people: [SpeakerLabeler.Person]) -> Bool {
        guard S26VVoice.isVoiceAsk(item), let n = S26VVoice.number(item) else { return false }
        return canSplit(n, asked: true, people: people)
    }

    /// POST /voice-split の中身
    static func askBody(number: String, at: Date, timeZone: TimeZone = .current) -> Data? {
        guard isNumber(number) else { return nil }
        let object: [String: String] = ["speaker_id": number, "at": MothershipOutbox.isoString(at, timeZone: timeZone)]
        return try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    /// 元に戻せるか（戻していない・2 人とも端末にいて、どちらにも名前が付いていない）
    static func canUndo(_ record: R1215VRecord, people: [SpeakerLabeler.Person]) -> Bool {
        guard record.undone != true,
              let s = people.first(where: { $0.id == record.source }),
              let t = people.first(where: { $0.id == record.target }) else { return false }
        return !s.isNamed && !t.isNamed
    }

    // MARK: 人の画面「この人かもしれない声」

    /// 名前のボタンにこの人がいる、名前の無い声の問い（「違う」と答えた組は除く）
    static func candidates(for name: String, items: [ReviewItem], notThis: Set<String>) -> [ReviewItem] {
        let key = S29NRules.nameKey(name)
        guard !key.isEmpty else { return [] }
        return items.filter { item in
            guard S26VVoice.isVoiceAsk(item), !notThis.contains(notThisKey(item.id, name)) else { return false }
            return choice(for: name, in: item) != nil
        }
    }

    /// その人を表す名前のボタン（名前を聞く問い）か「はい」（「この声は ◯◯ さんですか」）。当たらなければ nil
    static func choice(for name: String, in item: ReviewItem) -> String? {
        let key = S29NRules.nameKey(name)
        if S22Rules.answerStyle(answer: item.answer, choices: item.choices) == "pick" {
            return (item.choices ?? []).first { S29NRules.nameKey($0) == key }
        }
        if item.kind == "speaker_line", item.question.contains(name) { return "yes" }
        return nil
    }

    static func notThisKey(_ id: String, _ name: String) -> String { id + "|" + S29NRules.nameKey(name) }
}

// MARK: - 動き

@MainActor
@Observable
final class R1215VBook {
    static let shared = R1215VBook()

    private(set) var records: [R1215VRecord] = []
    private(set) var locals: [ReviewItem] = []
    /// 頼んだ声（番号 → 頼んだ問いの id）
    private(set) var pending: [String: String] = [:]
    /// 分けられなかった声（番号 → ひとこと）
    private(set) var notes: [String: String] = [:]
    /// 「違う」と答えた組（問いの id|名前）
    private(set) var notThis: Set<String> = []
    /// 片付けた案の id（当てた・当てられなかった・戻した）
    @ObservationIgnored private var seen: Set<String> = []
    @ObservationIgnored private var fetchedAt: Date?
    @ObservationIgnored private var working = false

    private static let recordsKey = "r1215v.records"
    private static let localsKey = "r1215v.locals"
    private static let pendingKey = "r1215v.pending"
    private static let notesKey = "r1215v.notes"
    private static let notThisKey = "r1215v.notThis"
    private static let seenKey = "r1215v.seen"
    /// 家の PC を読む間（秒。仮 10 分）
    static let every: TimeInterval = 600

    init() {
        let d = UserDefaults.standard
        records = Self.load([R1215VRecord].self, Self.recordsKey) ?? []
        locals = Self.load([ReviewItem].self, Self.localsKey) ?? []
        pending = d.dictionary(forKey: Self.pendingKey) as? [String: String] ?? [:]
        notes = d.dictionary(forKey: Self.notesKey) as? [String: String] ?? [:]
        notThis = Set(d.stringArray(forKey: Self.notThisKey) ?? [])
        seen = Set(d.stringArray(forKey: Self.seenKey) ?? [])
    }

    /// 確かめ待ちの列に足すもの・隠すもの（S20Book.openItems から）
    func merged(_ items: [ReviewItem]) -> [ReviewItem] {
        R1215VRules.merged(items, records: records, locals: locals)
    }

    func local(_ id: String) -> ReviewItem? { locals.first { $0.id == id } }

    func record(for number: String) -> R1215VRecord? {
        records.last { $0.undone != true && ($0.source == number || $0.target == number) }
    }

    // MARK: 家の PC を読む

    func refresh(_ pipeline: Pipeline, force: Bool = false) async {
        let pc = pipeline.homePC
        guard pc.isConfigured, pc.features.contains(R1215VRules.feature), !working else { return }
        if !force, let fetchedAt, Date.now.timeIntervalSince(fetchedAt) < Self.every { return }
        fetchedAt = .now
        working = true
        defer { working = false }
        guard let data = try? await pc.getJSONData(R1215VRules.path, timeout: 10),
              let items = R1215VRules.parse(data) else { return }
        Tally.add("r1215v.read")
        for item in items where !seen.contains(item.id) {
            await handle(item, pipeline: pipeline)
        }
    }

    private func handle(_ item: R1215VSplitItem, pipeline: Pipeline) async {
        let asked = item.asked == true
        guard item.status == "split" else {
            // 頼んだ声を分けられなかった: 元の問いを戻し、ひとこと添える
            if asked, let askedID = pending[item.speaker_id] {
                S20Book.shared.setHandledLocally(askedID, false)
                pending[item.speaker_id] = nil
                notes[item.speaker_id] = "分けられませんでした（声の行が少ないか、2 つに分かれませんでした）。"
                Tally.add("r1215v.ask.tooFew")
            }
            markSeen(item.id)
            return
        }
        let applied = await apply(item, pipeline: pipeline)
        if asked, !applied, let askedID = pending[item.speaker_id] {
            S20Book.shared.setHandledLocally(askedID, false)
            notes[item.speaker_id] = "分けられませんでした（端末の記録と合いませんでした）。"
        }
        if asked { pending[item.speaker_id] = nil }
        markSeen(item.id)
    }

    /// 1 つの案を当てる（新しい人物N を作り、移す行だけをその人にする）。当てたら true
    func apply(_ item: R1215VSplitItem, pipeline: Pipeline, now: Date = .now) async -> Bool {
        let source = item.speaker_id
        let asked = item.asked == true
        guard R1215VRules.canSplit(source, asked: asked, people: pipeline.people),
              !records.contains(where: { $0.id == item.id }) else { return false }
        let moves = item.move ?? []
        let wanted: [Date] = moves.compactMap { R1215VRules.date($0.time) }
        var days: [String] = []
        for m in moves where !days.contains(m.day) { days.append(m.day) }
        var lines: [ConversationLog.Line] = []
        for day in days {
            let all: [ConversationLog.Line] = pipeline.conversations(on: day).flatMap(\.lines)
            lines += R1215VRules.pick(all, source: source, wanted: wanted)
        }
        guard lines.count >= R1215VRules.minLines else {
            Tally.add("r1215v.split.noLines")
            return false
        }
        let context = pipeline.people.first { $0.id == source }?.context
        let target = await pipeline.speakers.newUnnamed(context: context)
        let clips: [Pipeline.SplitClip] = lines.map { Pipeline.SplitClip(line: $0, end: 0, embedding: []) }
        _ = await pipeline.applySplit(source, keep: [], moved: clips, to: target)
        let record = R1215VRecord(id: item.id, source: source, target: target,
                                  times: lines.map { $0.time.timeIntervalSince1970 }, days: days,
                                  on: ReviewRules.dayKey(now), asked: asked)
        records.append(record)
        records = Array(records.suffix(50))
        let base = S20Book.shared.review?.items?.first { S29NReviewLink.isNameAsk($0) && S26VVoice.number($0) == source }
        locals += R1215VRules.localItems(record: record, item: item, base: base, today: now)
        locals = Array(locals.suffix(40))
        notes[source] = nil
        save()
        Tally.add(asked ? "r1215v.split.asked" : "r1215v.split.auto")
        return true
    }

    /// 元に戻す（移した行を元の人物N に戻し、作った人物N に行が残っていなければ消す）
    func undo(_ record: R1215VRecord, pipeline: Pipeline) async {
        guard R1215VRules.canUndo(record, people: pipeline.people),
              let i = records.firstIndex(where: { $0.id == record.id }) else { return }
        let wanted = record.times.map { Date(timeIntervalSince1970: $0) }
        var lines: [ConversationLog.Line] = []
        var left = 0
        for day in record.days {
            let all: [ConversationLog.Line] = pipeline.conversations(on: day).flatMap(\.lines)
            let back = R1215VRules.pick(all, source: record.target, wanted: wanted)
            lines += back
            left += all.filter { $0.speakerID == record.target }.count - back.count
        }
        if !lines.isEmpty {
            let clips: [Pipeline.SplitClip] = lines.map { Pipeline.SplitClip(line: $0, end: 0, embedding: []) }
            _ = await pipeline.applySplit(record.target, keep: [], moved: clips, to: record.source)
        }
        if left == 0 { await pipeline.removePerson(record.target) }
        records[i].undone = true
        locals.removeAll { $0.id.hasPrefix(R1215VRules.localPrefix + record.id) }
        save()
        Tally.add("r1215v.undo")
    }

    // MARK: 「2 人以上が混ざっている」

    /// 家の PC に、この声をゆるい決まりで分ける頼みを送る列に入れる。問いは答えた扱い（母艦へは送らない）
    func ask(_ item: ReviewItem, pipeline: Pipeline, now: Date = .now) {
        guard let number = S26VVoice.number(item), R1215VRules.canSplit(number, asked: true, people: pipeline.people),
              let body = R1215VRules.askBody(number: number, at: now) else { return }
        MothershipOutbox.enqueue(path: R1215VRules.path, body: body, now: now)
        pending[number] = item.id
        notes[number] = nil
        S20Book.shared.setHandledLocally(item.id, true, now: now)
        save()
        Tally.add("r1215v.ask")
        let pc = pipeline.homePC
        Task { await MothershipOutbox.send(pc) }
    }

    func isPending(_ number: String) -> Bool { pending[number] != nil }

    // MARK: 人の画面の「違う」

    func markNotThis(_ item: ReviewItem, name: String) {
        notThis.insert(R1215VRules.notThisKey(item.id, name))
        UserDefaults.standard.set(Array(notThis.suffix(300)), forKey: Self.notThisKey)
        Tally.add("r1215v.person.notThis")
    }

    // MARK: 控え

    private func markSeen(_ id: String) {
        seen.insert(id)
        save()
    }

    private func save() {
        let d = UserDefaults.standard
        if let data = try? JSONEncoder().encode(records) { d.set(data, forKey: Self.recordsKey) }
        if let data = try? JSONEncoder().encode(locals) { d.set(data, forKey: Self.localsKey) }
        d.set(pending, forKey: Self.pendingKey)
        d.set(notes, forKey: Self.notesKey)
        d.set(Array(seen.suffix(300)), forKey: Self.seenKey)
    }

    private static func load<T: Decodable>(_ type: T.Type, _ key: String) -> T? {
        guard let data = UserDefaults.standard.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }
}
