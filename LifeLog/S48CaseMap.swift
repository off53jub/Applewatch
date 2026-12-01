import Foundation

/// s48（2026-12-02）案件の地図。K2（GET /work）の `case_map`（母艦の scripts/s48lib.py が作る・どれも省ける）。
/// 本人「仕組みの図びっくりするぐらい弱い。案件の全体像からスタートして、何がどう動いていて、この人は何をやっていて、フェーズは何で…」
/// → 5 段: 案件の一枚（card）→ フェーズの帯（phases・road）→ 体制（sides）→ 仕組みの図（systems）→ 柱ごとの動き（pillars）。
/// フェーズの出口・会社の側・詰まりの理由は週 1 回の手引きの読み直しが書く（無いときは「まだ分からない」）。
/// 言語モデルの呼び出し・新しい問い・知らせは無い。画面は S48CaseMapViews.swift、テストは LifeLogTests/S48CaseMapTests.swift。

struct S48CaseMap: Decodable, Equatable, Sendable {
    var version: Int?
    var asOf: String?
    /// 手引きの地図（週 1 回）を書いた日。無ければ規則の側だけ
    var aiDay: String?
    var card: S48Card?
    var phases: [S48Phase] = []
    var road: [S48Milestone] = []
    var sides: [S48Side] = []
    var systems = S48Systems()
    var pillars: [S48Pillar] = []
    var unknown: [String] = []

    enum CodingKeys: String, CodingKey {
        case version, card, phases, road, sides, systems, pillars, unknown
        case asOf = "as_of", aiDay = "ai_day"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = c.s27w(.version)
        asOf = c.s27w(.asOf)
        aiDay = c.s27w(.aiDay)
        card = c.s27w(.card)
        phases = c.s27wList(.phases)
        road = c.s27wList(.road)
        sides = c.s27wList(.sides)
        systems = c.s27w(.systems) ?? S48Systems()
        pillars = c.s27wList(.pillars)
        unknown = c.s27wList(.unknown)
    }

    var isEmpty: Bool {
        card == nil && phases.isEmpty && road.isEmpty && sides.isEmpty && systems.nodes.isEmpty && pillars.isEmpty
    }
}

/// 1. 案件の一枚
struct S48Card: Decodable, Equatable, Sendable {
    var name: String?
    var line: String?
    var state: String?
    var role: String?
    var phase: String?
    var next: S48Next?
    var numbers: [S48Number] = []
    var mine: Int?
    var theirs: Int?
    var dueSoon: Int?
    var stuck: Int?

    enum CodingKeys: String, CodingKey {
        case name, line, state, role, phase, next, numbers, mine, theirs, stuck
        case dueSoon = "due_soon"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.s27w(.name)
        line = c.s27w(.line)
        state = c.s27w(.state)
        role = c.s27w(.role)
        phase = c.s27w(.phase)
        next = c.s27w(.next)
        numbers = c.s27wList(.numbers)
        mine = c.s27w(.mine)
        theirs = c.s27w(.theirs)
        dueSoon = c.s27w(.dueSoon)
        stuck = c.s27w(.stuck)
    }
}

struct S48Next: Decodable, Equatable, Sendable {
    var name: String
    var day: String?
}

struct S48Number: Decodable, Equatable, Sendable {
    var label: String
    var value: String?
    var unit: String?
}

/// 2. フェーズ（手引きの地図から）
struct S48Phase: Decodable, Equatable, Sendable {
    var name: String
    var from: String?
    var to: String?
    var now: Bool?
    var firm: Bool?
    var exit: [String] = []

    enum CodingKeys: String, CodingKey { case name, from, to, now, firm, exit }

    init(name: String, from: String? = nil, to: String? = nil, now: Bool? = nil, firm: Bool? = nil, exit: [String] = []) {
        self.name = name; self.from = from; self.to = to; self.now = now; self.firm = firm; self.exit = exit
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        from = c.s27w(.from)
        to = c.s27w(.to)
        now = c.s27w(.now)
        firm = c.s27w(.firm)
        exit = c.s27wList(.exit)
    }
}

/// 2. 節目（状況の報告の road）
struct S48Milestone: Decodable, Equatable, Sendable {
    var name: String
    var day: String?
    var firm: Bool?
    var done: Bool?
    var next: Bool?
}

/// 3. 体制: 会社の側 → チーム → 人
struct S48Side: Decodable, Equatable, Sendable {
    var side: String?
    var label: String?
    var teams: [S48Team] = []

    enum CodingKeys: String, CodingKey { case side, label, teams }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        side = c.s27w(.side)
        label = c.s27w(.label)
        teams = c.s27wList(.teams)
    }
}

struct S48Team: Decodable, Equatable, Sendable {
    var name: String
    var does: String?
    var people: [S48Person] = []

    enum CodingKeys: String, CodingKey { case name, does, people }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        does = c.s27w(.does)
        people = c.s27wList(.people)
    }
}

struct S48Person: Decodable, Equatable, Sendable {
    var name: String
    var team: String?
    var role: String?
    var withMe: String?
    var mine: Int?
    var theirs: Int?
    var recent: [S48Recent] = []

    enum CodingKeys: String, CodingKey {
        case name, team, role, mine, theirs, recent
        case withMe = "with_me"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        team = c.s27w(.team)
        role = c.s27w(.role)
        withMe = c.s27w(.withMe)
        mine = c.s27w(.mine)
        theirs = c.s27w(.theirs)
        recent = c.s27wList(.recent)
    }
}

struct S48Recent: Decodable, Equatable, Sendable {
    var day: String?
    var text: String?
}

/// 4. 仕組みの図
struct S48Systems: Decodable, Equatable, Sendable {
    var nodes: [S48Node] = []
    var edges: [S48Edge] = []

    enum CodingKeys: String, CodingKey { case nodes, edges }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        nodes = c.s27wList(.nodes)
        edges = c.s27wList(.edges)
    }
}

struct S48Node: Decodable, Equatable, Sendable, Identifiable {
    var id: String
    var name: String
    var kind: String?
    var side: String?
    var team: String?
    var does: String?
    var testArea: String?
    var stuck: Bool?
    var open: Int?

    enum CodingKeys: String, CodingKey {
        case id, name, kind, side, team, does, stuck, open
        case testArea = "test_area"
    }
}

struct S48Edge: Decodable, Equatable, Sendable {
    var from: String
    var to: String
    var what: String?
    var stuck: Bool?
    var why: String?
    var firm: Bool?
}

/// 5. 柱ごとの動き
struct S48Pillar: Decodable, Equatable, Sendable {
    var name: String
    var state: String?
    var line: String?
    var mine: Int?
    var theirs: Int?
    var items: [S48PillarItem] = []
    var decided: [S48Decided] = []

    enum CodingKeys: String, CodingKey { case name, state, line, mine, theirs, items, decided }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        state = c.s27w(.state)
        line = c.s27w(.line)
        mine = c.s27w(.mine)
        theirs = c.s27w(.theirs)
        items = c.s27wList(.items)
        decided = c.s27wList(.decided)
    }
}

struct S48PillarItem: Decodable, Equatable, Sendable {
    var id: String?
    var text: String?
    var ball: String?
    var who: String?
    var day: String?
    var due: String?
}

struct S48Decided: Decodable, Equatable, Sendable {
    var day: String?
    var text: String?
    var flipped: Bool?
}

// MARK: - 決まり（入力から出力だけ）

enum S48Rules {
    static func sideLabel(_ side: String?, label: String? = nil) -> String {
        if let label, !label.isEmpty { return label }
        switch side {
        case "client": return "顧客"
        case "ours": return "自社"
        case "vendor": return "ベンダー"
        case "other": return "そのほか"
        default: return "どこの側かまだ分からない"
        }
    }

    static func sideSymbol(_ side: String?) -> String {
        switch side {
        case "client": "building.2"
        case "ours": "person.2"
        case "vendor": "hammer"
        case "other": "circle.grid.2x2"
        default: "questionmark.circle"
        }
    }

    /// 顧客 → 自社 → ベンダー → そのほか → 分からない の順
    static func sideOrder(_ side: String?) -> Int {
        ["client", "ours", "vendor", "other"].firstIndex(of: side ?? "") ?? 9
    }

    static func kindLabel(_ kind: String?) -> String? {
        switch kind {
        case "system": "システム"
        case "team": "チーム"
        case "doc": "帳票・資料"
        case "place": "場所"
        default: nil
        }
    }

    static func stateLabel(_ state: String?) -> String? {
        switch state {
        case "urgent": "急ぎ"
        case "mine": "自分の番"
        case "theirs": "相手待ち"
        case "calm": "落ち着いている"
        default: nil
        }
    }

    static func withMeLabel(_ value: String?) -> String? {
        switch value {
        case "ask": "自分が頼む相手"
        case "asked": "自分に頼んでくる相手"
        case "both": "頼み・頼まれ"
        default: nil
        }
    }

    /// いまのフェーズの位置（now の印 → なければ日付が今日を含むもの）
    static func nowIndex(_ phases: [S48Phase], today: String) -> Int? {
        if let i = phases.firstIndex(where: { $0.now == true }) { return i }
        return phases.firstIndex { p in
            guard let from = p.from else { return false }
            return from <= today && (p.to.map { today <= $0 } ?? true)
        }
    }

    /// 「12/10」の形（読めなければそのまま）
    static func shortDay(_ day: String?) -> String? {
        guard let day, day.count >= 10 else { return day }
        let m = day.dropFirst(5).prefix(2), d = day.dropFirst(8).prefix(2)
        guard let mm = Int(m), let dd = Int(d) else { return day }
        return "\(mm)/\(dd)"
    }

    /// 期間「10/1〜11/30」
    static func span(_ p: S48Phase) -> String? {
        switch (shortDay(p.from), shortDay(p.to)) {
        case let (a?, b?): a + "〜" + b
        case let (a?, nil): a + "〜"
        case let (nil, b?): "〜" + b
        default: nil
        }
    }

    /// 入口の 1 行の 2 段目「いま UAT・次 12/10 節目・自分の球 3」
    static func entryDetail(_ map: S48CaseMap, today: String) -> String {
        var parts: [String] = []
        if let i = nowIndex(map.phases, today: today) {
            parts.append("いま " + map.phases[i].name)
        } else if let p = map.card?.phase {
            parts.append("いま " + p)
        }
        if let next = map.card?.next {
            parts.append("次 " + ([shortDay(next.day), next.name].compactMap { $0 }.joined(separator: " ")))
        }
        if let mine = map.card?.mine { parts.append("自分の球 \(mine)") }
        if let stuck = map.card?.stuck, stuck > 0 { parts.append("詰まり \(stuck)") }
        return parts.isEmpty ? "全体像・フェーズ・体制・仕組み・柱" : parts.joined(separator: "・")
    }

    /// 側ごとの箱（側の順・同じ側の中は詰まり → 開いている数の多い順）
    static func nodesBySide(_ systems: S48Systems) -> [(side: String?, nodes: [S48Node])] {
        var groups: [String: [S48Node]] = [:]
        for n in systems.nodes { groups[n.side ?? "unknown", default: []].append(n) }
        return groups.keys.sorted { sideOrder($0) != sideOrder($1) ? sideOrder($0) < sideOrder($1) : $0 < $1 }.map { key in
            let list = (groups[key] ?? []).enumerated().sorted { a, b in
                let x = a.element, y = b.element
                if (x.stuck == true) != (y.stuck == true) { return x.stuck == true }
                if (x.open ?? 0) != (y.open ?? 0) { return (x.open ?? 0) > (y.open ?? 0) }
                return a.offset < b.offset
            }.map(\.element)
            return (key == "unknown" ? nil : key, list)
        }
    }

    static func nodeName(_ id: String, in systems: S48Systems) -> String {
        systems.nodes.first { $0.id == id }?.name ?? id
    }

    /// その箱に出入りする矢印
    static func edges(of id: String, in systems: S48Systems) -> [S48Edge] {
        systems.edges.filter { $0.from == id || $0.to == id }
    }

    /// 詰まりを先に
    static func edgesSorted(_ systems: S48Systems) -> [S48Edge] {
        systems.edges.enumerated().sorted { a, b in
            (a.element.stuck == true) != (b.element.stuck == true) ? a.element.stuck == true : a.offset < b.offset
        }.map(\.element)
    }

    static func peopleCount(_ side: S48Side) -> Int {
        side.teams.reduce(0) { $0 + $1.people.count }
    }
}
