import Foundation
import Observation
import SwiftUI

/// s60（2026-12-05。項目 9）: 月・年のまとめと「会った記録」をアプリで読む。
/// - 読む: 家の PC の GET /summaries（features の "summaries"）。母艦の Build-SummariesForApp.py が
///   digests/monthly・digests/yearly の md と state/met_ledger.json から作った写しを、家の PC が確かめて渡す。
///   {"months":[{"month","title","sections":[{"title","lines"}]}],"years":[{"year",…}],
///    "met":{"recent":[{"day","person","kind","where","what","talk","sure"}],"by_month":[{"month","met_days","online_days","people"}]}}
///   どの鍵も省ける。行は md の 1 行のまま（"- "・"### "・"| a | b |"）で、人物ノートと同じ読み分け（PersonNoteRules.kind）で描く。
/// - 見せる: 記録→ふり返りの「まとめ」（写しがあるときだけ。家の PC が "summaries" を出していなければ写しができないので出ない）。
/// 写しは端末に置き（同期しない）、家の PC につながらないときも前の写しを見せる。中身の文は記録（ログ）に書かない。

// MARK: - 形（端末の写し）

struct SummarySection: Codable, Equatable {
    var title: String
    var lines: [String] = []
}

/// 月か年の 1 枚。key は "YYYY-MM"（月）か "YYYY"（年）
struct SummaryPage: Codable, Equatable, Identifiable {
    var key: String
    var title: String = ""
    var sections: [SummarySection] = []
    var id: String { key }
}

/// 会った記録の 1 行
struct MetEntry: Codable, Equatable {
    var day: String
    var person: String
    /// 会った・通話・オンライン
    var kind: String
    /// どこで（母艦の "where"）
    var place: String = ""
    var what: String = ""
    /// 話したこと（無ければ空）
    var talk: String = ""
    /// 確か（根拠がそろった）か。false は「たぶん」
    var sure: Bool = false
}

/// 月ごとの会った数
struct MetMonth: Codable, Equatable, Identifiable {
    var month: String
    var met_days: Int = 0
    var online_days: Int = 0
    var people: [String] = []
    var id: String { month }
}

struct MetLog: Codable, Equatable {
    var recent: [MetEntry] = []
    var by_month: [MetMonth] = []
}

struct SummariesFeed: Codable, Equatable {
    var generated_at: String? = nil
    var months: [SummaryPage] = []
    var years: [SummaryPage] = []
    var met: MetLog = MetLog()
}

// MARK: - 決まり（決まった入力から決まった出力だけ。テストは LifeLogTests/S60SummariesTests.swift）

enum SummaryRules {
    static let feature = "summaries"
    static let path = "summaries"
    static let monthLimit = 24
    static let yearLimit = 5
    static let sectionLimit = 20
    static let lineLimit = 80
    static let titleMax = 60
    static let recentLimit = 60
    static let peopleLimit = 20
    static let met = "会った"
    static let online = "通話・オンライン"

    private struct RawSection: Decodable {
        var title: String?
        var lines: [LossyRow<String>]?
    }

    private struct RawPage: Decodable {
        var month: String?
        var year: String?
        var title: String?
        var sections: [LossyRow<RawSection>]?
    }

    private struct RawEntry: Decodable {
        var day: String?
        var person: String?
        var kind: String?
        var `where`: String?
        var what: String?
        var talk: String?
        /// 形が違っても（文の「確か」など）行は落とさず、true のときだけ確かにする
        var sure: LossyRow<Bool>?
    }

    private struct RawMonth: Decodable {
        var month: String?
        var met_days: Int?
        var online_days: Int?
        var people: [LossyRow<String>]?
    }

    private struct RawMet: Decodable {
        var recent: [LossyRow<RawEntry>]?
        var by_month: [LossyRow<RawMonth>]?
    }

    private struct RawFeed: Decodable {
        var available: Bool?
        var generated_at: String?
        var months: [LossyRow<RawPage>]?
        var years: [LossyRow<RawPage>]?
        var met: LossyRow<RawMet>?
    }

    private static func digits(_ text: Substring) -> Bool {
        !text.isEmpty && text.allSatisfy { $0.isASCII && $0.isNumber }
    }

    /// "YYYY-MM"（月は 01〜12）か
    static func isMonth(_ text: String?) -> Bool {
        guard let text, text.count == 7 else { return false }
        let parts = text.split(separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 2, parts[0].count == 4, parts[1].count == 2, digits(parts[0]), digits(parts[1]),
              let m = Int(parts[1]) else { return false }
        return (1...12).contains(m)
    }

    /// "YYYY" か
    static func isYear(_ text: String?) -> Bool {
        guard let text, text.count == 4 else { return false }
        return digits(Substring(text))
    }

    private static func sections(_ rows: [LossyRow<RawSection>]?) -> [SummarySection] {
        var out: [SummarySection] = []
        for row in rows ?? [] {
            guard let s = row.value, let title = MothershipFeeds.cut(s.title, titleMax) else { continue }
            var lines: [String] = []
            for l in s.lines ?? [] {
                if let text = PersonNoteRules.line(l.value) { lines.append(text) }
                if lines.count >= lineLimit { break }
            }
            if lines.isEmpty { continue }
            out.append(SummarySection(title: title, lines: lines))
            if out.count >= sectionLimit { break }
        }
        return out
    }

    private static func pages(_ rows: [LossyRow<RawPage>]?, year: Bool, limit: Int) -> [SummaryPage] {
        var out: [SummaryPage] = []
        var seen = Set<String>()
        for row in rows ?? [] {
            guard let r = row.value else { continue }
            let key: String? = year ? r.year : r.month
            guard let key, year ? isYear(key) : isMonth(key), !seen.contains(key) else { continue }
            let secs: [SummarySection] = sections(r.sections)
            if secs.isEmpty { continue }
            seen.insert(key)
            out.append(SummaryPage(key: key, title: MothershipFeeds.cut(r.title, titleMax) ?? "", sections: secs))
            if out.count >= limit { break }
        }
        out.sort { $0.key > $1.key }
        return out
    }

    private static func metLog(_ raw: RawMet?) -> MetLog {
        var log = MetLog()
        for row in raw?.recent ?? [] {
            guard let r = row.value, let day = HomeFeeds.trimmed(r.day), HomeFeeds.isDay(day),
                  let person = MothershipFeeds.cut(r.person, 20), let kind = r.kind, kind == met || kind == online else { continue }
            log.recent.append(MetEntry(day: day, person: person, kind: kind, place: MothershipFeeds.cut(r.`where`, 40) ?? "",
                                       what: MothershipFeeds.cut(r.what, 80) ?? "", talk: MothershipFeeds.cut(r.talk, 80) ?? "",
                                       sure: r.sure?.value == true))
            if log.recent.count >= recentLimit { break }
        }
        // 新しい日から（同じ日の中は届いた順のまま）
        let indexed = Array(log.recent.enumerated())
        log.recent = indexed.sorted { a, b in a.element.day != b.element.day ? a.element.day > b.element.day : a.offset < b.offset }
            .map(\.element)
        var seen = Set<String>()
        for row in raw?.by_month ?? [] {
            guard let r = row.value, let month = r.month, isMonth(month), !seen.contains(month),
                  let days = r.met_days, (0...31).contains(days) else { continue }
            seen.insert(month)
            var online: Int = 0
            if let o = r.online_days, (0...31).contains(o) { online = o }
            log.by_month.append(MetMonth(month: month, met_days: days, online_days: online,
                                         people: PagesFeeds.strings(r.people, 20, peopleLimit)))
            if log.by_month.count >= monthLimit { break }
        }
        log.by_month.sort { $0.month > $1.month }
        return log
    }

    /// GET /summaries の答え。available が false・形が違えば nil（前の写しのまま）
    static func decode(_ data: Data) -> SummariesFeed? {
        guard let raw = try? JSONDecoder().decode(RawFeed.self, from: data), raw.available != false else { return nil }
        guard raw.months != nil || raw.years != nil || raw.met != nil else { return nil }
        return SummariesFeed(generated_at: raw.generated_at,
                             months: pages(raw.months, year: false, limit: monthLimit),
                             years: pages(raw.years, year: true, limit: yearLimit),
                             met: metLog(raw.met?.value))
    }

    /// 見せるものがあるか（無ければ「まとめ」の欄を出さない）
    static func hasAny(_ feed: SummariesFeed?) -> Bool {
        guard let feed else { return false }
        return !feed.months.isEmpty || !feed.years.isEmpty || !feed.met.recent.isEmpty
    }

    /// 「2026 年 10 月」「2026 年」
    static func label(_ key: String) -> String {
        let parts = key.split(separator: "-")
        if parts.count == 2, let y = Int(parts[0]), let m = Int(parts[1]) { return "\(y) 年 \(m) 月" }
        if let y = Int(key) { return "\(y) 年" }
        return key
    }

    /// 節を人物ノートの描き方（PersonNoteBlock）に渡す形へ
    static func noteSection(_ section: SummarySection) -> PersonNoteSection {
        PersonNoteSection(title: section.title, auto: false, lines: section.lines)
    }

    /// 一覧の 2 行目（最初の節の最初の見える行）
    static func preview(_ page: SummaryPage) -> String {
        for section in page.sections {
            for line in PersonNoteRules.rows(noteSection(section)) {
                switch line {
                case .text(let t), .bullet(let t, _), .heading(let t): return t
                case .table: continue
                }
            }
        }
        return ""
    }

    /// 会った記録の名前（「たぶん」は印を付ける）
    static func title(_ entry: MetEntry) -> String {
        entry.sure ? entry.person : entry.person + "（たぶん）"
    }

    /// 会った記録の 2 行目「通話・オンライン・見本の店・食事」
    static func detail(_ entry: MetEntry) -> String {
        var parts: [String] = []
        if entry.kind == online { parts.append(online) }
        if !entry.place.isEmpty { parts.append(entry.place) }
        if !entry.what.isEmpty { parts.append(entry.what) }
        return parts.joined(separator: "・")
    }

    /// 月ごとの 1 行「会った日 3 日・通話だけ 1 日・2 人」
    static func monthLine(_ m: MetMonth) -> String {
        var text: String = "会った日 \(m.met_days) 日"
        if m.online_days > 0 { text += "・通話だけ \(m.online_days) 日" }
        if !m.people.isEmpty { text += "・\(m.people.count) 人" }
        return text
    }
}

// MARK: - 写しの置き場

@MainActor
@Observable
final class SummariesBook {
    static let shared = SummariesBook()
    static let file = "mfeed-summaries.json"
    private static let every: TimeInterval = 30 * 60

    private(set) var feed: SummariesFeed?
    @ObservationIgnored private var fetchedAt: Date?
    @ObservationIgnored private var fetching = false

    private static var url: URL { URL.applicationSupportDirectory.appendingPathComponent(file) }

    init() {
        if let data = try? Data(contentsOf: Self.url) {
            feed = try? JSONDecoder().decode(SummariesFeed.self, from: data)
        }
    }

    /// 読み直す（force でなければ 30 分に 1 回まで）。家の PC が "summaries" を出していなければ何もしない（前の写しのまま）
    func refresh(_ pc: HomePC, force: Bool = false) async {
        guard !fetching, pc.isConfigured, pc.features.contains(SummaryRules.feature) else { return }
        if !force, let fetchedAt, Date.now.timeIntervalSince(fetchedAt) < Self.every { return }
        fetching = true
        defer { fetching = false }
        fetchedAt = .now
        guard let body = try? await pc.appFeed(SummaryRules.path, feature: SummaryRules.feature),
              let next = SummaryRules.decode(body) else { return }
        feed = next
        if let data = try? JSONEncoder().encode(next) {
            try? data.write(to: Self.url, options: .atomic)
        }
    }
}

// MARK: - 画面

/// 記録→ふり返りの「まとめ」（写しがあるときだけ）
struct SummariesSection: View {
    var body: some View {
        let feed: SummariesFeed? = SummariesBook.shared.feed
        if SummaryRules.hasAny(feed), let feed {
            Section {
                if !feed.months.isEmpty {
                    NavigationLink {
                        SummaryListView(title: "月のまとめ", pages: feed.months)
                    } label: {
                        LabeledContent {
                            Text("\(feed.months.count) か月")
                        } label: {
                            Label("月のまとめ", systemImage: "calendar")
                        }
                    }
                }
                if !feed.years.isEmpty {
                    NavigationLink {
                        SummaryListView(title: "年のまとめ", pages: feed.years)
                    } label: {
                        LabeledContent {
                            Text("\(feed.years.count) 年")
                        } label: {
                            Label("年のまとめ", systemImage: "books.vertical")
                        }
                    }
                }
                if !feed.met.recent.isEmpty {
                    NavigationLink {
                        MetLogView()
                    } label: {
                        LabeledContent {
                            Text("最近 \(feed.met.recent.count) 件")
                        } label: {
                            Label("会った記録", systemImage: "person.2")
                        }
                    }
                }
            } header: {
                Text("まとめ")
            } footer: {
                Text("家の PCが作った月・年のまとめと、誰といつ会ったかの記録です（「たぶん」は確かめていないもの）。")
            }
        }
    }
}

struct SummaryListView: View {
    @Environment(Pipeline.self) private var pipeline
    let title: String
    let pages: [SummaryPage]

    var body: some View {
        LLList {
            ForEach(pages) { page in
                NavigationLink {
                    SummaryDetailView(page: page)
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(SummaryRules.label(page.key))
                        let preview: String = SummaryRules.preview(page)
                        if !preview.isEmpty {
                            Text(verbatim: preview).font(.caption).foregroundStyle(LL.dim).lineLimit(2)
                        }
                    }
                }
            }
            Section { LLCopyAgeLabel(at: PagesBook.copiedAt(SummariesBook.file)) }
        }
        .navigationTitle(title)
        .countsOpen("s60SummaryList")
        .refreshable { await SummariesBook.shared.refresh(pipeline.homePC, force: true) }
    }
}

struct SummaryDetailView: View {
    let page: SummaryPage

    var body: some View {
        LLList {
            ForEach(Array(page.sections.enumerated()), id: \.offset) { _, section in
                Section {
                    PersonNoteBlock(section: SummaryRules.noteSection(section))
                }
            }
            Section {
                EmptyView()
            } footer: {
                Text("母艦の機械が作った 1 枚をそのまま写しています。「たぶん:」は確かめていないことです。")
            }
        }
        .navigationTitle(page.title.isEmpty ? SummaryRules.label(page.key) : page.title)
        .countsOpen("s60SummaryDetail")
    }
}

struct MetLogView: View {
    @Environment(Pipeline.self) private var pipeline

    var body: some View {
        let log: MetLog = SummariesBook.shared.feed?.met ?? MetLog()
        LLList {
            if log.recent.isEmpty {
                Text("まだ家の PC から届いていません。つながると読みます。").foregroundStyle(LL.dim)
            }
            if !log.recent.isEmpty {
                Section {
                    ForEach(Array(log.recent.enumerated()), id: \.offset) { _, entry in MetEntryRow(entry: entry) }
                } header: {
                    Text("新しい順")
                } footer: {
                    Text("「たぶん」は根拠が 1 つしかなく、確かめていない記録です。仕事の場で会ったことと LINE だけのやり取りは入れていません。")
                }
            }
            if !log.by_month.isEmpty {
                Section("月ごと") {
                    ForEach(log.by_month) { m in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(SummaryRules.label(m.month))
                            Text(SummaryRules.monthLine(m)).font(.caption).foregroundStyle(LL.dim)
                            if !m.people.isEmpty {
                                Text(verbatim: m.people.joined(separator: "、")).font(.caption).foregroundStyle(LL.dim).lineLimit(3)
                            }
                        }
                    }
                }
            }
        }
        .navigationTitle("会った記録")
        .countsOpen("s60MetLog")
        .refreshable { await SummariesBook.shared.refresh(pipeline.homePC, force: true) }
    }
}

struct MetEntryRow: View {
    let entry: MetEntry

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline) {
                Text(AppFeeds.monthDay(entry.day)).font(.subheadline.monospacedDigit()).foregroundStyle(LL.dim)
                Text(verbatim: SummaryRules.title(entry))
                    .foregroundStyle(entry.sure ? LL.text : LL.dim)
            }
            let detail: String = SummaryRules.detail(entry)
            if !detail.isEmpty {
                Text(verbatim: detail).font(.caption).foregroundStyle(LL.dim).lineLimit(2)
            }
            if !entry.talk.isEmpty {
                Text(verbatim: "話したこと: " + entry.talk).font(.caption).foregroundStyle(LL.dim).lineLimit(2)
            }
        }
    }
}
