import Foundation

// s87（2026-12-31）: 記録を手前に出す。決まりだけ（画面は S87RecordsViews.swift・S87JournalViews.swift、写しは S87Book.swift）。
// 本人の言葉: 「記録が奥の方にあるのがどうかなとは思ってる」「タイムアトラスとかの日付、写真とかと Omi のようなライフログのやつを
// 組み合わせられないか？ あと、Mori のジャーナル画面とか参考にしたい」→「この形で作る」。
// - 下の入口: 今日・記録・仕事・タスク・人。奥は「今日」の右上（消した画面は無い）
// - 記録: 日付の帯・見出し・写真と道と数の箱・その日の過ごし方の一覧
// - 日記: 大きい写真・文と写真を交互に・元の会話へ飛べる引用
// 奥の「記録を下の入口に出す」を切ると、前の形（今日・仕事・タスク・人・奥）に戻る。テストは LifeLogTests/S87Tests.swift。

// MARK: - 下の入口

enum S87Front {
    /// 「記録を下の入口に出す」（初めはオン。奥の一覧の下で戻せる）
    static let key = "s87.front.on"

    /// いまこの形か（前の 5 つの入口＝S36ATabs がオフのときは使わない）
    static var isOn: Bool {
        active((UserDefaults.standard.object(forKey: key) as? Bool) ?? true, tabs: S36ATabs.isOn)
    }

    static func active(_ front: Bool, tabs: Bool) -> Bool { front && tabs }

    /// 画面の自動撮影では、前からある撮影（-r1217SlimOff）は前の形のまま撮る
    static func demoValue(arguments: [String]) -> Bool { !arguments.contains(R1217Slim.demoOffArgument) }

    static let bar: [S30TTabs.Item] = [
        S30TTabs.Item(tab: .today, title: "今日", symbol: "waveform"),
        S30TTabs.Item(tab: .records, title: "記録", symbol: "book"),
        S30TTabs.Item(tab: .work, title: "仕事", symbol: "briefcase"),
        S30TTabs.Item(tab: .tasks, title: "タスク", symbol: "checklist"),
        S30TTabs.Item(tab: .people, title: "人", symbol: "person.2"),
    ]

    /// 下の入口で選ばれて見えるもの（奥と直すは「今日」の中・ふり返りは「記録」の中）
    static func shown(_ tab: AppTab) -> AppTab {
        switch tab {
        case .deep, .fix: .today
        case .lookBack: .records
        default: tab
        }
    }

    static func item(_ tab: AppTab) -> S30TTabs.Item {
        let s = shown(tab)
        return bar.first { $0.tab == s } ?? bar[0]
    }

    /// 「今日」の入口に、奥（か直す）を出すか
    static func showsDeep(_ tab: AppTab) -> Bool { tab == .deep || tab == .fix }
}

// MARK: - 1 日のページ（家の PC の GET /daypage）

struct S87Page: Codable, Equatable, Sendable {
    struct Event: Codable, Equatable, Sendable {
        /// "HH:MM"
        var time: String
        var end: String? = nil
        var text: String
    }

    struct Stay: Codable, Equatable, Sendable {
        var start: String
        var end: String
        var lat: Double
        var lon: Double
        var name: String? = nil
        /// home・work（ほかは nil）
        var kind: String? = nil
    }

    var day: String
    var headline: String? = nil
    var weather: String? = nil
    var summary: String? = nil
    var events: [Event] = []
    var stays: [Stay] = []
    /// 滞在のあいだをまっすぐ結んだ長さ
    var distanceKm: Double? = nil
    var steps: Int? = nil
    var sleepMin: Int? = nil
    /// この端末で家の PC から読めた時刻
    var fetched: Date? = nil
}

enum S87PageRules {
    private struct RawPage: Decodable {
        var available: Bool?
        var day: String?
        var headline: String?
        var weather: String?
        var summary: String?
        var events: [LossyRow<S87Page.Event>]?
        var stays: [LossyRow<S87Page.Stay>]?
        var distance_km: Double?
        var steps: Int?
        var sleep_min: Int?
    }

    private struct RawIndex: Decodable {
        struct Row: Decodable {
            var day: String
            var headline: String
        }

        var available: Bool?
        var days: [LossyRow<Row>]?
    }

    /// GET /daypage の答え。読めない・{"available": false}・違う日なら nil（前の写しのままにする）
    static func decode(_ data: Data, day: String) -> S87Page? {
        guard let raw = try? JSONDecoder().decode(RawPage.self, from: data), raw.available != false, raw.day == day else { return nil }
        var page = S87Page(day: day)
        page.headline = MothershipFeeds.cut(raw.headline, 40)
        page.weather = MothershipFeeds.cut(raw.weather, 40)
        page.summary = MothershipFeeds.cut(raw.summary, 1500)
        for row in raw.events ?? [] {
            guard var e = row.value, OneTimeline.isClock(e.time), let text = MothershipFeeds.cut(e.text, 400) else { continue }
            e.text = text
            if !OneTimeline.isClock(e.end) { e.end = nil }
            page.events.append(e)
        }
        for row in raw.stays ?? [] {
            guard let s = row.value, OneTimeline.isClock(s.start), OneTimeline.isClock(s.end),
                  abs(s.lat) <= 90, abs(s.lon) <= 180 else { continue }
            page.stays.append(s)
        }
        page.distanceKm = raw.distance_km.flatMap { $0 >= 0 && $0 < 40_000 ? $0 : nil }
        page.steps = raw.steps.flatMap { $0 > 0 ? $0 : nil }
        page.sleepMin = raw.sleep_min.flatMap { $0 > 0 ? $0 : nil }
        return page
    }

    /// GET /daypage/index の答え（日 → 見出し）
    static func decodeIndex(_ data: Data) -> [String: String]? {
        guard let raw = try? JSONDecoder().decode(RawIndex.self, from: data), raw.available != false else { return nil }
        var out: [String: String] = [:]
        for row in raw.days ?? [] {
            guard let r = row.value, HomeFeeds.isDay(r.day), let head = MothershipFeeds.cut(r.headline, 40) else { continue }
            out[r.day] = head
        }
        return out
    }

    /// 読み直すまでの間。今日と昨日は 10 分・その前の日は 12 時間（まとめがあとから直ることがある）
    static func again(day: String, now: Date) -> TimeInterval {
        OneTimeline.isTodayOrYesterday(day, now: now) ? 600 : 12 * 3600
    }
}

// MARK: - 日付

enum S87Days {
    /// "yyyy-MM-dd" → その日の 0 時
    static func date(_ day: String, calendar: Calendar = .current) -> Date? {
        let parts = day.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    /// その日の "HH:MM" の時刻
    static func time(_ clock: String, on day: String, calendar: Calendar = .current) -> Date? {
        guard OneTimeline.isClock(clock), let start = date(day, calendar: calendar) else { return nil }
        let parts = clock.split(separator: ":").compactMap { Int($0) }
        return calendar.date(bySettingHour: parts[0], minute: parts[1], second: 0, of: start)
    }

    /// 時間の幅。終わりが始まりより前（日をまたいだ・"00:00"）なら、その日の終わりまで。終わりが無ければ minutes 分
    static func span(_ start: String, _ end: String?, on day: String, minutes: Double = 30, calendar: Calendar = .current) -> ClosedRange<Date>? {
        guard let from = time(start, on: day, calendar: calendar), let midnight = date(day, calendar: calendar) else { return nil }
        let last = calendar.date(byAdding: .day, value: 1, to: midnight) ?? midnight.addingTimeInterval(86400)
        guard let end, let to = time(end, on: day, calendar: calendar) else {
            return from...min(last, from.addingTimeInterval(minutes * 60))
        }
        if to == from { return from...from }
        return from...(to > from ? to : last)
    }

    /// 帯に並べる日（古い日から今日まで、抜けた日も入れて）。長くても limit 日
    static func strip(first: String?, today: String, limit: Int = 400, calendar: Calendar = .current) -> [String] {
        guard let last = date(today, calendar: calendar) else { return [] }
        let week = calendar.date(byAdding: .day, value: -6, to: last) ?? last
        let oldest = calendar.date(byAdding: .day, value: -(limit - 1), to: last) ?? last
        let from = max(oldest, min(week, first.flatMap { date($0, calendar: calendar) } ?? week))
        var out: [String] = []
        var d = from
        while d <= last, out.count < limit {
            out.append(HealthExport.dayKey(d, calendar: calendar))
            guard let next = calendar.date(byAdding: .day, value: 1, to: d) else { break }
            d = next
        }
        return out
    }

    /// 開いたときに見せる日。今日にまだ何も無ければ、記録のあるいちばん新しい日
    static func opening(today: String, hasToday: Bool, recorded: [String]) -> String {
        if hasToday { return today }
        return recorded.filter { $0 < today }.max() ?? today
    }

    static func step(_ day: String, by n: Int, calendar: Calendar = .current) -> String? {
        date(day, calendar: calendar).flatMap { calendar.date(byAdding: .day, value: n, to: $0) }.map { HealthExport.dayKey($0, calendar: calendar) }
    }
}

extension S64DeepPlan {
    /// 記録を下の入口に出しているあいだは、奥の「前の入口」とよく開くものから記録を外す
    var withoutRecords: S64DeepPlan {
        S64DeepPlan(top: top.filter { $0.front != .records }, fronts: fronts.filter { $0 != .records }, groups: groups, rest: rest)
    }
}

// MARK: - 見出し・数の言い方

enum S87Text {
    /// 使い方の「下のタブ」（R1214cHelp.tabLines から）
    static func tabLines(slim: Bool) -> [String] {
        [
            "今日: 上から、録音の状態の 1 行（押すと詳しく）・今日の会話・「次にやること」・「本人の対応が要ること」です。録る・印・会議・ライブ字幕は画面の下の1行です。",
            "記録: 上の日付の帯で日を選ぶと、その日の見出し・写真・通った道・会話が並びます。見出しか写真を押すと日記になります。人・場所・お金・ふり返りは、右上の「…」から。",
            "仕事: 案件の状況・仕事のタスク。職場の Claude の答え（仕事のまとめ）もここから取り込みます。",
            "タスク: 仕事以外のやること・約束。タブの数字は仕事の分も入れた数です。",
            "人: 話した相手ごとのページ。",
            "奥（今日の右上の四角 4 つ）: 直す・ふり返りと、画面の目次（名前で探せます）。直すものがあると点が付きます。",
            slim ? "設定と点検は、奥の右上の歯車から開きます。" : "設定と点検は、どのタブでも右上の歯車から開きます。",
        ]
    }

    /// 見出し。家の PC の見出し → 過ごし方のうち長いもの 2 つ → nil
    static func headline(_ page: S87Page?, activities: [Activity]) -> String? {
        if let head = page?.headline, !head.isEmpty { return head }
        let long = activities.filter { $0.kind == .recorded && !$0.title.isEmpty }
            .sorted { $0.end.timeIntervalSince($0.start) > $1.end.timeIntervalSince($1.start) }
        var titles: [String] = []
        for a in long where !titles.contains(a.title) {
            titles.append(a.title)
            if titles.count == 2 { break }
        }
        return titles.isEmpty ? nil : titles.joined(separator: "、")
    }

    static func minutes(_ total: Int) -> String {
        if total < 60 { return "\(total)分" }
        return total % 60 == 0 ? "\(total / 60)時間" : "\(total / 60)時間\(total % 60)分"
    }

    static func distance(_ km: Double) -> String {
        if km < 1 { return "約 \(Int((km * 1000 / 100).rounded()) * 100) m" }
        return km < 10 ? String(format: "約 %.1f km", km) : "約 \(Int(km.rounded())) km"
    }

    /// 会話の時間（分）。重なりは 1 回だけ数える
    static func talkMinutes(_ spans: [(start: Date, end: Date)]) -> Int {
        var total: TimeInterval = 0
        var until = Date.distantPast
        for s in spans.sorted(by: { $0.start < $1.start }) where s.end > until {
            total += s.end.timeIntervalSince(max(s.start, until))
            until = s.end
        }
        return Int((total / 60).rounded())
    }

    /// 一覧の行の 2 段目（長さ・場所・相手・写真の数）
    static func chunkDetail(_ a: Activity, photos: Int) -> String {
        var parts: [String] = [a.length]
        if let place = a.place, !place.isEmpty { parts.append(place) }
        if !a.people.isEmpty { parts.append(a.people.joined(separator: "、") + "と") }
        switch a.kind {
        case .plan: parts.append("予定・録音なし")
        case .move: parts.append("移動")
        case .recorded: break
        }
        if photos > 0 { parts.append("写真 \(photos)") }
        return parts.joined(separator: "・")
    }
}

// MARK: - 写真（仕事の画面の写真を大きく出さない）

enum S87Cover {
    /// 職場の前後にこれだけ広げて外す
    static let margin: TimeInterval = 15 * 60

    /// 大きく出さない時間。家の PC の滞在に職場があればその前後 15 分。滞在が分からない平日は 9〜19 時（仮）
    static func workWindows(_ page: S87Page?, day: String, dayOff: Bool, calendar: Calendar = .current) -> [ClosedRange<Date>] {
        if let stays = page?.stays, !stays.isEmpty {
            return stays.filter { $0.kind == "work" }.compactMap { s in
                S87Days.span(s.start, s.end, on: day, calendar: calendar).map {
                    $0.lowerBound.addingTimeInterval(-margin)...$0.upperBound.addingTimeInterval(margin)
                }
            }
        }
        guard !dayOff, let range = S87Days.span("09:00", "19:00", on: day, calendar: calendar) else { return [] }
        return [range]
    }

    static func allowed(_ taken: Date, windows: [ClosedRange<Date>]) -> Bool { !windows.contains { $0.contains(taken) } }

    /// 表紙にする 1 枚の番号。お気に入り → 30 分ごとのまとまりのうち、いちばん多く撮った所の最初の 1 枚
    static func pick(_ shots: [(taken: Date, favorite: Bool)]) -> Int? {
        if let i = shots.firstIndex(where: \.favorite) { return i }
        var groups: [[Int]] = []
        for i in shots.indices {
            if let last = groups.last?.last, shots[i].taken.timeIntervalSince(shots[last].taken) <= 1800 {
                groups[groups.count - 1].append(i)
            } else {
                groups.append([i])
            }
        }
        var best: [Int] = []
        for g in groups where g.count > best.count { best = g }
        return best.first
    }
}

// MARK: - 日記

/// 日記の 1 かたまり（文・その時間の写真・元の会話の一言）
struct S87Block: Identifiable, Equatable {
    let id: Int
    /// "13:10〜14:13"
    var time: String
    var range: ClosedRange<Date>
    var text: String
    /// 写真の番号（渡した並びの中の番号）
    var photos: [Int] = []
}

/// 日記に挟む、元の会話の一言
struct S87Quote: Equatable {
    /// どの会話か（会話の始まり）
    var conversation: Date
    var time: Date
    var text: String
}

enum S87Journal {
    /// 引用は 1 日に何個まで
    static let quoteLimit = 5
    static let quoteLength = 12...42

    /// 文のかたまり。家の PC の出来事 → 無ければ過ごし方
    static func blocks(_ page: S87Page?, activities: [Activity], day: String, calendar: Calendar = .current) -> [S87Block] {
        var out: [S87Block] = []
        for e in page?.events ?? [] {
            guard let range = S87Days.span(e.time, e.end, on: day, calendar: calendar) else { continue }
            out.append(S87Block(id: out.count, time: e.end.map { e.time + "〜" + $0 } ?? e.time, range: range, text: e.text))
        }
        if !out.isEmpty { return out }
        for a in activities where a.kind == .recorded && a.end >= a.start {
            let did = a.did.map { $0.trimmingCharacters(in: CharacterSet(charactersIn: "。 ")) }.filter { !$0.isEmpty }
            let text = did.isEmpty ? a.title : a.title + "。" + did.joined(separator: "。") + "。"
            out.append(S87Block(id: out.count, time: a.timeRange, range: a.start...a.end, text: text))
        }
        return out
    }

    /// 写真をかたまりに分ける。時間の中のものはそこへ・外のものは、その前のかたまりへ（最初より前は先頭へ）
    static func placing(_ blocks: [S87Block], photos: [Date]) -> [S87Block] {
        guard !blocks.isEmpty else { return blocks }
        var out = blocks
        for (i, taken) in photos.enumerated() {
            let at = blocks.firstIndex { $0.range.contains(taken) } ?? blocks.lastIndex { $0.range.lowerBound <= taken } ?? 0
            out[at].photos.append(i)
        }
        return out
    }

    /// 話し手の分かっている行か（人物N・たぶん は分からないほうに数える）。画面には名前を出さない（話し手の札は外れることがある）
    static func knownSpeaker(_ raw: String?) -> Bool {
        guard let raw, !raw.isEmpty else { return false }
        return !raw.hasPrefix("人物") && !raw.contains("たぶん")
    }

    /// そのかたまりの時間の会話から、読んで分かる長さの一言を 1 つ（聞き取りに自信の無い行・テレビの声・話し手の分からない行は使わない）
    static func quote(_ range: ClosedRange<Date>, in talks: [ConversationLog.Conversation]) -> S87Quote? {
        var best: (score: Int, quote: S87Quote)?
        for c in talks where c.media == nil && c.start <= range.upperBound && c.end >= range.lowerBound {
            for line in c.lines where line.media == nil && range.contains(line.time) && !line.isUncertain {
                let text = line.text.trimmingCharacters(in: .whitespacesAndNewlines)
                guard quoteLength.contains(text.count), knownSpeaker(line.speaker) else { continue }
                var score = 20 - abs(text.count - 24)
                if line.marked == true { score += 100 }
                if text.hasSuffix("。") || text.hasSuffix("！") || text.hasSuffix("？") { score += 6 }
                if score > (best?.score ?? Int.min) {
                    best = (score, S87Quote(conversation: c.start, time: line.time, text: text))
                }
            }
        }
        return best?.quote
    }

    /// かたまりごとの引用（1 日に quoteLimit 個まで・同じ文は 1 回。長いかたまりから選ぶ）
    static func quotes(_ blocks: [S87Block], talks: [ConversationLog.Conversation]) -> [Int: S87Quote] {
        var out: [Int: S87Quote] = [:]
        var used: Set<String> = []
        let order = blocks.sorted {
            $0.range.upperBound.timeIntervalSince($0.range.lowerBound) > $1.range.upperBound.timeIntervalSince($1.range.lowerBound)
        }
        for b in order {
            guard out.count < quoteLimit else { break }
            guard let q = quote(b.range, in: talks), used.insert(q.text).inserted else { continue }
            out[b.id] = q
        }
        return out
    }

    /// 札に出す所の名前（自宅と、名前の無い所・「たぶん」は出さない。同じ名前は 1 回）
    static func places(_ page: S87Page?, limit: Int = 6) -> [String] {
        var out: [String] = []
        for s in page?.stays ?? [] {
            guard let name = s.name, s.kind != "home", !name.hasPrefix("たぶん"), !out.contains(name) else { continue }
            out.append(name)
            if out.count == limit { break }
        }
        return out
    }
}

// MARK: - 道（地図に描く線）

enum S87Route {
    struct Spot: Equatable, Sendable {
        var lat: Double
        var lon: Double
    }

    /// 線にする点。端末に細かい点が残っている日（7 日）はそれを、無ければ滞在をまっすぐ結ぶ。fine は細かい点を使ったか
    static func line(points: [LocationExport.Point], stays: [S87Page.Stay]) -> (spots: [Spot], fine: Bool) {
        if points.count >= 10 { return (points.map { Spot(lat: $0.latitude, lon: $0.longitude) }, true) }
        let spots = stays.map { Spot(lat: $0.lat, lon: $0.lon) }
        return spots.count >= 2 ? (spots, false) : ([], false)
    }

    /// 出かけた日か（自宅のほかに名前か座標の違う滞在がある）。1 日家にいた日は、地図の箱を出さない
    static func wentOut(_ stays: [S87Page.Stay]) -> Bool {
        stays.contains { $0.kind != "home" }
    }
}

// MARK: - 今日の会話（「今日」に出す行）

struct S87TalkRow: Identifiable, Equatable {
    var id: Date { start }
    let start: Date
    let title: String
    let detail: String
}

enum S87Today {
    static let limit = 4

    /// 新しい順に limit 個。見出しの無い 1 分未満のものと、テレビ・動画は出さない
    static func rows(_ talks: [ConversationLog.Conversation], limit: Int = limit, calendar: Calendar = .current) -> [S87TalkRow] {
        var out: [S87TalkRow] = []
        for c in talks.sorted(by: { $0.start > $1.start }) where shows(c) {
            let title = c.title.flatMap { $0.isEmpty ? nil : $0 } ?? (c.closed ? "見出しのない会話" : "続いている会話")
            var parts = [clock(c.start, calendar: calendar), S87Text.minutes(max(1, Int(c.end.timeIntervalSince(c.start) / 60)))]
            if let place = c.place, !place.isEmpty { parts.append(place) }
            if !c.people.isEmpty { parts.append(c.people.joined(separator: "、") + "と") }
            out.append(S87TalkRow(start: c.start, title: title, detail: parts.joined(separator: "・")))
            if out.count == limit { break }
        }
        return out
    }

    static func shows(_ c: ConversationLog.Conversation) -> Bool {
        guard c.media == nil, !c.lines.isEmpty else { return false }
        return c.title?.isEmpty == false || !c.closed || c.end.timeIntervalSince(c.start) >= 60
    }

    static func clock(_ date: Date, calendar: Calendar = .current) -> String {
        let c = calendar.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }
}
