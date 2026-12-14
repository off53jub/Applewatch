import Foundation

// s64（2026-12-06）: 画面の並びを、開いた回数（Tally の screen.*）に合わせる。
// 1. 奥のいちばん上に「よく開くもの」5 つ・開かれない目次の行は「ほか（あまり開いていないもの）」に畳む
// 2. 「今日」にふり返りの入口を 1 行（S64Views.swift）
// 3. 設定の中で何を押したか・何も押さずに閉じたか（s64.settings.*）
// ここは UI を持たない規則だけ（テストは LifeLogTests/S64Tests.swift）。

/// 奥の「前の入口」の 3 行（直す・記録・ふり返り）
enum S64Front: String, CaseIterable, Sendable {
    case fix, records, lookBack

    /// 数える名前（countsOpen の名前）
    var countName: String {
        switch self {
        case .fix: "confirmBox"
        case .records: "recordsDays"
        case .lookBack: "lookBack"
        }
    }

    /// 目次（S33AWhere）の同じ画面の id。押した数（s64.deep.top.<id>）にも使う
    var tocId: String {
        switch self {
        case .fix: "fix"
        case .records: "recordsDays"
        case .lookBack: "lookBack"
        }
    }
}

/// 「よく開くもの」の 1 行（前の入口の 1 行か、目次の 1 行）
struct S64Pick: Equatable, Identifiable, Sendable {
    /// 目次の id（前の入口は fix・recordsDays・lookBack）
    let id: String
    /// 30 日に開いた回数
    let count: Int
    let front: S64Front?
    let entry: S33AWhereEntry?
}

/// 奥の並び
struct S64DeepPlan: Equatable, Sendable {
    /// よく開くもの（出さないときは空）
    var top: [S64Pick]
    /// 前の入口に残す行（よく開くものに出たものは外す）
    var fronts: [S64Front]
    /// 目次（畳んだ行を外したもの。空になった組は出さない）
    var groups: [S33AWhereGroup]
    /// ほか（あまり開いていないもの）
    var rest: [S33AWhereEntry]
}

enum S64Layout {
    /// 数を見る日数
    static let window = 30
    /// よく開くものの数
    static let topCount = 5
    /// 数えた日がこれより少ないうちは、よく開くものを出さない
    static let minDays = 7
    /// 1 回以上開いた候補がこれより少ないときも出さない
    static let minOpened = 3
    /// 30 日でこの回数以下なら「ほか」へ
    static let restMax = 2
    /// 初めて目次に見えてからこの日数がたつまでは畳まない
    static let graceDays = 14

    /// 下の入口にある画面（よく開くものに入れない）
    static let bottom: Set<String> = ["today", "taskBook", "s30w", "s36aPeople", "s36aDeep"]
    /// 設定（よく開くものに入れない）
    static let settings: Set<String> = ["settings", "detailedSettings"]

    /// 目次の id と数える名前が同じもの（奥から開いたときにその名前で数えられるのを確かめたものだけ）
    static let sameName: Set<String> = [
        "today", "recordsDays", "workDigest", "vocabulary", "misheard", "ask", "shopVisits", "speaking", "briefCompare",
        "recordingMap", "accuracy", "hypotheses", "detailedSettings", "diagnostics", "questions", "goodThings", "reviewNudge",
        "proposals", "money", "lookBack",
    ]

    /// 目次の id と数える名前が違うもの（S36ARules.screenAlias に無い分）
    static let otherName: [String: String] = [
        "fix": "confirmBox", "waiting": "s26uWaiting", "naming": "s29nPile", "search": "unifiedSearch", "life": "s33aLife",
        "trends": "s26dTrends", "notices": "noticeHistory", "machine": "s26uMachine", "watchUpdate": "s22WatchUpdate",
        "dataEntry": "s26aSettings", "s33Deep": "s33aDeep", "s34Fixed": "s34aFixed", "s34WorkPhoto": "s34aWorkPhoto",
        "s36Stop": "s36aStop", "s36AskWork": "s36aAskWork",
    ]

    /// 目次の id から数える名前へ。分からないものは nil（その行は畳まない・よく開くものにも入れない）。
    /// 「人」は下の入口を 4 つにしているときは人の入口（s36aPeople）を開くので、どちらで数えるか決まらない → nil。
    /// 「わかったこと帳」は奥から開くと数えていない（ふり返りの中からだけ数える）→ nil。
    /// 「場所」も記録の「場所」の切り替えでは数えず、その先の「登録した場所」で数えている → nil
    static func countName(for id: String) -> String? {
        if let name = otherName[id] { return name }
        if sameName.contains(id) { return id }
        // S36ARules.screenAlias（数える名前 → 目次の id）の逆向き（tasks → taskBook・work → s30w）
        let back = S36ARules.screenAlias.filter { $0.value == id && $0.key != id }.map(\.key).sorted()
        return back.count == 1 ? back[0] : nil
    }

    /// Tally と同じ日の名前（yyyy-MM-dd）
    static func dayKey(_ date: Date, calendar: Calendar = .current) -> String {
        let c = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    static func daysBefore(_ n: Int, from date: Date, calendar: Calendar = .current) -> Date {
        calendar.date(byAdding: .day, value: -n, to: date) ?? date.addingTimeInterval(-Double(n) * 86400)
    }

    /// 直近 window 日（今日を含む）の screen.* の合計と、数えた日（何か 1 つでも数があった日）の数
    static func screenSums(_ days: [String: [String: Int]], today: Date, window: Int = window,
                           calendar: Calendar = .current) -> (sums: [String: Int], counted: Int) {
        let keys = Set((0..<max(1, window)).map { dayKey(daysBefore($0, from: today, calendar: calendar), calendar: calendar) })
        var sums: [String: Int] = [:]
        var counted = 0
        for (day, counts) in days where keys.contains(day) {
            if counts.values.contains(where: { $0 > 0 }) { counted += 1 }
            for (k, v) in counts where k.hasPrefix("screen.") && v > 0 {
                sums[String(k.dropFirst("screen.".count)), default: 0] += v
            }
        }
        return (sums, counted)
    }

    /// よく開くもの（多い順に 5 つ。数えた日が 7 日未満・1 回以上開いた候補が 3 つ未満なら空）
    static func top(days: [String: [String: Int]], toc: [S33AWhereGroup], today: Date,
                    calendar: Calendar = .current) -> [S64Pick] {
        let (sums, counted) = screenSums(days, today: today, calendar: calendar)
        guard counted >= minDays else { return [] }
        var seen: Set<String> = []
        var picks: [S64Pick] = []
        for f in S64Front.allCases {
            seen.insert(f.countName)
            picks.append(S64Pick(id: f.tocId, count: sums[f.countName] ?? 0, front: f, entry: nil))
        }
        for e in toc.flatMap(\.entries) {
            guard let name = countName(for: e.id), !bottom.contains(name), !settings.contains(name),
                  seen.insert(name).inserted else { continue }
            picks.append(S64Pick(id: e.id, count: sums[name] ?? 0, front: nil, entry: e))
        }
        let opened = picks.enumerated().filter { $0.element.count > 0 }
        guard opened.count >= minOpened else { return [] }
        let sorted = opened.sorted { a, b in a.element.count != b.element.count ? a.element.count > b.element.count : a.offset < b.offset }
        return sorted.prefix(topCount).map { $0.element }
    }

    /// 目次から「ほか」へ畳む行を分ける。畳むのは、数える名前が分かり・30 日で 2 回以下・初めて見えてから 14 日たったものだけ
    /// firstSeen: 目次の id → 初めて奥の目次に出た日（yyyy-MM-dd。端末に覚えておく）
    static func fold(days: [String: [String: Int]], toc: [S33AWhereGroup], firstSeen: [String: String], today: Date,
                     calendar: Calendar = .current) -> (groups: [S33AWhereGroup], rest: [S33AWhereEntry]) {
        let sums = screenSums(days, today: today, calendar: calendar).sums
        let limit = dayKey(daysBefore(graceDays, from: today, calendar: calendar), calendar: calendar)
        var groups: [S33AWhereGroup] = []
        var rest: [S33AWhereEntry] = []
        for g in toc {
            var keep: [S33AWhereEntry] = []
            for e in g.entries {
                if let name = countName(for: e.id), let first = firstSeen[e.id], first <= limit, (sums[name] ?? 0) <= restMax {
                    rest.append(e)
                } else {
                    keep.append(e)
                }
            }
            if !keep.isEmpty { groups.append(S33AWhereGroup(place: g.place, entries: keep)) }
        }
        return (groups, rest)
    }

    /// 奥の並びの全部
    static func plan(days: [String: [String: Int]], toc: [S33AWhereGroup], firstSeen: [String: String], today: Date,
                     calendar: Calendar = .current) -> S64DeepPlan {
        let picks = top(days: days, toc: toc, today: today, calendar: calendar)
        let shown = Set(picks.compactMap(\.front))
        let fronts = S64Front.allCases.filter { !shown.contains($0) }
        let folded = fold(days: days, toc: toc, firstSeen: firstSeen, today: today, calendar: calendar)
        // 同じ一覧の中では 1 回だけ（2026-12-14 の 2 回目のレビュー）: よく開くもの・前の入口に出した行は、目次と「ほか」から外す。
        // 前は前の入口からだけ外していて、「直す」「ふり返り」などが目次や「ほか」にもう一度出ていた（消してはいない。探すでは出る）
        let above = Set(picks.map(\.id)).union(fronts.map(\.tocId))
        let groups = folded.groups.compactMap { g -> S33AWhereGroup? in
            let rows = g.entries.filter { !above.contains($0.id) }
            return rows.isEmpty ? nil : S33AWhereGroup(place: g.place, entries: rows)
        }
        return S64DeepPlan(top: picks, fronts: fronts, groups: groups, rest: folded.rest.filter { !above.contains($0.id) })
    }

    /// 初めて見えた日の帳に、まだ無い id を今日で足す（あるものは変えない）
    static func noteSeen(_ ids: [String], in book: [String: String], today: Date, calendar: Calendar = .current) -> [String: String] {
        var out = book
        let day = dayKey(today, calendar: calendar)
        for id in ids where out[id] == nil { out[id] = day }
        return out
    }

    // MARK: 3. 設定

    /// 設定を開いて何も押さずに閉じた数の名前
    static let lookOnlyKey = "s64.settings.lookOnly"

    /// 設定の中で「何かした」と見なす数（設定そのものを開いた数と、見るだけの数は入れない）
    static func isSettingsAction(_ key: String) -> Bool {
        if key == "screen.settings" || key == lookOnlyKey { return false }
        return key.hasPrefix("s64.settings.") || key.hasPrefix("screen.") || key == "s36a.where.go"
    }

    /// 開いたときと閉じたときの日ごとの数（Tally.days）を比べて、何もしていなければ true
    static func lookedOnly(before: [String: [String: Int]], after: [String: [String: Int]]) -> Bool {
        for (day, counts) in after {
            for (k, v) in counts where isSettingsAction(k) && v > (before[day]?[k] ?? 0) {
                return false
            }
        }
        return true
    }
}
