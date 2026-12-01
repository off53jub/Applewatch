import SwiftUI

/// s48（2026-12-02）案件の地図の画面。決まりと型は S48CaseMap.swift。
/// 仕事タブの「テストの進み」の下に入口の 1 行（あるときだけ）→ 5 段の画面。

@MainActor private var book: S27WBook { S27WBook.shared }

@MainActor private func person(_ name: String) -> String {
    book.maskOn ? (book.mask.person(name) ?? name) : name
}

// MARK: - 入口（仕事タブ）

struct S48CaseMapSection: View {
    var body: some View {
        if let map = book.board?.caseMap, !map.isEmpty {
            Section {
                NavigationLink { S48CaseMapScreen() } label: {
                    LLRow(title: "案件の地図", detail: book.t(S48Rules.entryDetail(map, today: ReviewRules.dayKey(.now))),
                          symbol: "map")
                }
                .accessibilityIdentifier("s48.entry")
            }
        }
    }
}

// MARK: - 画面

struct S48CaseMapScreen: View {
    var body: some View {
        let map: S48CaseMap = book.board?.caseMap ?? S48CaseMap()
        let today = ReviewRules.dayKey(.now)
        LLList {
            if map.isEmpty {
                Section { LLEmpty(title: "まだ届いていません", symbol: "map", detail: "家の AI が案件の地図を作ると、ここに出ます。") }
            } else {
                S48CardSection(map: map)
                S48PhaseSection(map: map, today: today)
                S48SidesSection(sides: map.sides)
                S48SystemsSection(systems: map.systems)
                S48PillarsSection(pillars: map.pillars)
                if !map.unknown.isEmpty {
                    Section {
                        ForEach(Array(map.unknown.enumerated()), id: \.offset) { row in
                            Text(book.t(row.element)).font(LL.TypeScale.detail).foregroundStyle(LL.dim)
                        }
                    } header: {
                        LLHeader(title: "まだ分からないこと", symbol: "questionmark.circle")
                    } footer: {
                        Text("職場の Claude に聞くとよいことです（あなたが答える必要はありません）。")
                    }
                }
                Section {
                    EmptyView()
                } footer: {
                    Text(footer(map))
                }
            }
        }
        .navigationTitle("案件の地図")
        .navigationBarTitleDisplayMode(.inline)
        .accessibilityIdentifier("s48.map")
        .onAppear { Tally.add("s48.map.open") }
    }

    private func footer(_ map: S48CaseMap) -> String {
        var s = "家の AI の見立てです（言語モデルは週 1 回の読み直しだけ）。"
        if let day = map.aiDay {
            s += "フェーズ・会社の側・詰まりの理由は \(S48Rules.shortDay(day) ?? day) の読み直しから。"
        } else {
            s += "フェーズ・会社の側・詰まりの理由は、週 1 回の読み直しで書かれると出ます。"
        }
        return s
    }
}

// MARK: 1. 案件の一枚

private struct S48CardSection: View {
    let map: S48CaseMap

    var body: some View {
        let card = map.card ?? S48Card()
        Section {
            VStack(alignment: .leading, spacing: LL.Space.s) {
                HStack(alignment: .firstTextBaseline) {
                    Text(book.t(card.name ?? "案件")).font(LL.TypeScale.cardTitle).foregroundStyle(LL.text)
                    Spacer()
                    if let label = S48Rules.stateLabel(card.state) {
                        S48Chip(text: label, color: stateColor(card.state))
                    }
                }
                if let line = card.line {
                    Text(book.t(line)).font(LL.TypeScale.detail).foregroundStyle(LL.text)
                }
                HStack(spacing: LL.Space.s) {
                    if let phase = card.phase ?? S48Rules.nowIndex(map.phases, today: ReviewRules.dayKey(.now)).map({ map.phases[$0].name }) {
                        S48Chip(text: "いま " + book.t(phase), color: LL.accent)
                    }
                    if let next = card.next {
                        S48Chip(text: "次 " + [S48Rules.shortDay(next.day), book.t(next.name)].compactMap { $0 }.joined(separator: " "), color: LL.dim)
                    }
                }
                if let role = card.role {
                    Label(book.t(role), systemImage: "person.crop.circle").font(LL.TypeScale.note).foregroundStyle(LL.dim)
                }
            }
            .padding(.vertical, LL.Space.xs)
            if !card.numbers.isEmpty {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 120), alignment: .leading)], alignment: .leading, spacing: LL.Space.s) {
                    ForEach(Array(card.numbers.enumerated()), id: \.offset) { row in
                        VStack(alignment: .leading, spacing: 0) {
                            Text((row.element.value ?? "－") + (row.element.unit ?? "")).font(LL.TypeScale.number).foregroundStyle(LL.text)
                            Text(book.t(row.element.label)).font(LL.TypeScale.note).foregroundStyle(LL.dim)
                        }
                    }
                }
            }
            HStack(spacing: LL.Space.l) {
                S48Count(label: "自分の球", value: card.mine, color: LL.danger)
                S48Count(label: "相手の球", value: card.theirs, color: LL.warn)
                S48Count(label: "3 日以内", value: card.dueSoon, color: LL.danger)
                S48Count(label: "詰まり", value: card.stuck, color: LL.danger)
            }
        } header: {
            LLHeader(title: "案件の一枚", symbol: "doc.text.magnifyingglass")
        }
    }
}

// MARK: 2. フェーズの帯

private struct S48PhaseSection: View {
    let map: S48CaseMap
    let today: String

    var body: some View {
        let now = S48Rules.nowIndex(map.phases, today: today)
        if !map.phases.isEmpty || !map.road.isEmpty {
            Section {
                if !map.phases.isEmpty {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: LL.Space.xs) {
                            ForEach(Array(map.phases.enumerated()), id: \.offset) { row in
                                let isNow = row.offset == now
                                let done = now.map { row.offset < $0 } ?? false
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(book.t(row.element.name)).font(LL.TypeScale.detail.weight(isNow ? .bold : .regular))
                                        .foregroundStyle(done ? LL.dim : LL.text)
                                    if let span = S48Rules.span(row.element) {
                                        Text(span + (row.element.firm == true ? "" : "（仮）")).font(LL.TypeScale.note).foregroundStyle(LL.dim)
                                    }
                                    if isNow { Text("いまここ").font(LL.TypeScale.tag).foregroundStyle(LL.accent) }
                                }
                                .padding(.horizontal, LL.Space.s)
                                .padding(.vertical, LL.Space.xs)
                                .background(isNow ? LL.accent.opacity(0.12) : LL.surface2, in: RoundedRectangle(cornerRadius: LL.Radius.small))
                                .overlay(RoundedRectangle(cornerRadius: LL.Radius.small)
                                    .strokeBorder(isNow ? LL.accent : LL.line, lineWidth: isNow ? LL.Stroke.bold : LL.Stroke.thin))
                                if row.offset < map.phases.count - 1 {
                                    Image(systemName: "chevron.right").font(LL.TypeScale.note).foregroundStyle(LL.dim)
                                }
                            }
                        }
                        .padding(.vertical, LL.Space.xs)
                    }
                    if let now, !map.phases[now].exit.isEmpty {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("「\(book.t(map.phases[now].name))」を抜ける条件").font(LL.TypeScale.note.weight(.semibold)).foregroundStyle(LL.text)
                            ForEach(Array(map.phases[now].exit.enumerated()), id: \.offset) { row in
                                Label(book.t(row.element), systemImage: "checkmark.circle").font(LL.TypeScale.note).foregroundStyle(LL.dim)
                            }
                        }
                    }
                }
                ForEach(Array(map.road.enumerated()), id: \.offset) { row in
                    let m = row.element
                    HStack(spacing: LL.Space.s) {
                        Image(systemName: m.done == true ? "checkmark.circle.fill" : (m.next == true ? "flag.fill" : "circle"))
                            .foregroundStyle(m.done == true ? LL.dim : (m.next == true ? LL.accent : LL.dim))
                        Text(S48Rules.shortDay(m.day) ?? "－").font(LL.TypeScale.rowNumber).foregroundStyle(LL.dim)
                        Text(book.t(m.name)).font(LL.TypeScale.detail).foregroundStyle(m.done == true ? LL.dim : LL.text)
                        Spacer()
                        if m.firm != true { Text("仮").font(LL.TypeScale.tag).foregroundStyle(LL.dim) }
                    }
                }
            } header: {
                LLHeader(title: "フェーズと節目", symbol: "flag.checkered")
            }
        }
    }
}

// MARK: 3. 体制

private struct S48SidesSection: View {
    let sides: [S48Side]

    var body: some View {
        let sorted = sides.sorted { S48Rules.sideOrder($0.side) < S48Rules.sideOrder($1.side) }
        ForEach(Array(sorted.enumerated()), id: \.offset) { row in
            let side = row.element
            Section {
                ForEach(Array(side.teams.enumerated()), id: \.offset) { t in
                    S48TeamRow(team: t.element)
                }
            } header: {
                LLHeader(title: (row.offset == 0 ? "体制・" : "") + S48Rules.sideLabel(side.side, label: side.label),
                         symbol: S48Rules.sideSymbol(side.side),
                         trailing: "\(side.teams.count) チーム・\(S48Rules.peopleCount(side)) 人")
            }
        }
    }
}

private struct S48TeamRow: View {
    let team: S48Team
    @State private var open = false

    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            ForEach(Array(team.people.enumerated()), id: \.offset) { row in
                S48PersonRow(p: row.element)
            }
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack {
                    Text(book.t(team.name)).font(LL.TypeScale.body).foregroundStyle(LL.text)
                    Spacer()
                    let mine = team.people.reduce(0) { $0 + ($1.mine ?? 0) }
                    if mine > 0 { S48Chip(text: "自分の球 \(mine)", color: LL.danger) }
                }
                if let does = team.does {
                    Text(book.t(does)).font(LL.TypeScale.note).foregroundStyle(LL.dim)
                }
            }
        }
    }
}

private struct S48PersonRow: View {
    let p: S48Person

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: LL.Space.s) {
                Text(person(p.name)).font(LL.TypeScale.detail).foregroundStyle(LL.text)
                if let w = S48Rules.withMeLabel(p.withMe) {
                    Text(w).font(LL.TypeScale.tag).foregroundStyle(LL.dim)
                }
                Spacer()
                if let n = p.mine, n > 0 { S48Chip(text: "自分 \(n)", color: LL.danger) }
                if let n = p.theirs, n > 0 { S48Chip(text: "相手 \(n)", color: LL.warn) }
            }
            if let role = p.role {
                Text(book.t(role)).font(LL.TypeScale.note).foregroundStyle(LL.dim)
            }
            ForEach(Array(p.recent.enumerated()), id: \.offset) { row in
                Text([S48Rules.shortDay(row.element.day), row.element.text.map { book.t($0) }].compactMap { $0 }.joined(separator: " "))
                    .font(LL.TypeScale.note).foregroundStyle(LL.dim).lineLimit(2)
            }
        }
        .padding(.vertical, 2)
    }
}

// MARK: 4. 仕組みの図

private struct S48SystemsSection: View {
    let systems: S48Systems

    var body: some View {
        if !systems.nodes.isEmpty {
            Section {
                ForEach(Array(S48Rules.nodesBySide(systems).enumerated()), id: \.offset) { g in
                    VStack(alignment: .leading, spacing: LL.Space.xs) {
                        Label(S48Rules.sideLabel(g.element.side), systemImage: S48Rules.sideSymbol(g.element.side))
                            .font(LL.TypeScale.note.weight(.semibold)).foregroundStyle(LL.dim)
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), alignment: .leading)], alignment: .leading, spacing: LL.Space.xs) {
                            ForEach(g.element.nodes) { node in
                                NavigationLink { S48NodeScreen(id: node.id) } label: { S48Box(node: node) }
                                    .buttonStyle(.plain)
                            }
                        }
                    }
                    .padding(.vertical, LL.Space.xs)
                }
                ForEach(Array(S48Rules.edgesSorted(systems).enumerated()), id: \.offset) { row in
                    S48EdgeRow(edge: row.element, systems: systems)
                }
            } header: {
                LLHeader(title: "仕組みの図", symbol: "point.3.connected.trianglepath.dotted",
                         trailing: "箱 \(systems.nodes.count)・矢印 \(systems.edges.count)")
            } footer: {
                Text("箱を押すと、何をする箱か・持ち主・テストの範囲・出入りする矢印が出ます。赤い縁が詰まっているところです。")
            }
        }
    }
}

private struct S48Box: View {
    let node: S48Node

    var body: some View {
        let stuck = node.stuck == true
        VStack(alignment: .leading, spacing: 0) {
            Text(book.t(node.name)).font(LL.TypeScale.detail).foregroundStyle(LL.text).lineLimit(2)
            HStack(spacing: LL.Space.xs) {
                if let k = S48Rules.kindLabel(node.kind) { Text(k).font(LL.TypeScale.tag).foregroundStyle(LL.dim) }
                if let n = node.open, n > 0 { Text("開 \(n)").font(LL.TypeScale.tag).foregroundStyle(LL.warn) }
                if stuck { Text("詰まり").font(LL.TypeScale.tag).foregroundStyle(LL.danger) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, LL.Space.s)
        .padding(.vertical, LL.Space.xs)
        .background(LL.surface2, in: RoundedRectangle(cornerRadius: LL.Radius.small))
        .overlay(RoundedRectangle(cornerRadius: LL.Radius.small)
            .strokeBorder(stuck ? LL.danger : LL.line, lineWidth: stuck ? LL.Stroke.bold : LL.Stroke.thin))
        .accessibilityElement(children: .combine)
    }
}

private struct S48EdgeRow: View {
    let edge: S48Edge
    let systems: S48Systems

    var body: some View {
        let stuck = edge.stuck == true
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: LL.Space.xs) {
                Text(book.t(S48Rules.nodeName(edge.from, in: systems))).font(LL.TypeScale.detail).foregroundStyle(LL.text)
                Image(systemName: "arrow.right").foregroundStyle(stuck ? LL.danger : LL.dim)
                Text(book.t(S48Rules.nodeName(edge.to, in: systems))).font(LL.TypeScale.detail).foregroundStyle(LL.text)
                Spacer()
                if stuck { S48Chip(text: "詰まり", color: LL.danger) }
            }
            if let what = edge.what {
                Text(book.t(what)).font(LL.TypeScale.note).foregroundStyle(LL.dim)
            }
            if let why = edge.why {
                Text("理由: " + book.t(why)).font(LL.TypeScale.note).foregroundStyle(stuck ? LL.danger : LL.dim)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct S48NodeScreen: View {
    let id: String

    var body: some View {
        let systems = book.board?.caseMap?.systems ?? S48Systems()
        let node = systems.nodes.first { $0.id == id }
        LLList {
            if let node {
                Section {
                    if let does = node.does { Text(book.t(does)).font(LL.TypeScale.body) }
                    LLRow(title: "会社の側", value: S48Rules.sideLabel(node.side))
                    if let k = S48Rules.kindLabel(node.kind) { LLRow(title: "種類", value: k) }
                    if let team = node.team { LLRow(title: "持ち主のチーム", value: book.t(team)) }
                    if let area = node.testArea { LLRow(title: "テストの範囲", detail: book.t(area)) }
                    if let n = node.open { LLRow(title: "名前が出てくる開いた項目", value: "\(n)") }
                }
                let list = S48Rules.edges(of: id, in: systems)
                if !list.isEmpty {
                    Section {
                        ForEach(Array(list.enumerated()), id: \.offset) { row in
                            S48EdgeRow(edge: row.element, systems: systems)
                        }
                    } header: {
                        LLHeader(title: "出入りする矢印", symbol: "arrow.left.arrow.right", trailing: "\(list.count)")
                    }
                }
            } else {
                Section { Text("届いている分にありません").foregroundStyle(LL.dim) }
            }
        }
        .navigationTitle(node.map { book.t($0.name) } ?? "箱")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: 5. 柱ごとの動き

private struct S48PillarsSection: View {
    let pillars: [S48Pillar]

    var body: some View {
        if !pillars.isEmpty {
            Section {
                ForEach(Array(pillars.enumerated()), id: \.offset) { row in
                    S48PillarRow(p: row.element)
                }
            } header: {
                LLHeader(title: "柱ごとの動き", symbol: "square.stack.3d.up", trailing: "\(pillars.count)")
            }
        }
    }
}

private struct S48PillarRow: View {
    let p: S48Pillar
    @State private var open = false

    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            ForEach(Array(p.items.enumerated()), id: \.offset) { row in
                let it = row.element
                HStack(alignment: .firstTextBaseline, spacing: LL.Space.s) {
                    Image(systemName: it.ball == "me" ? "circle.fill" : "circle")
                        .font(LL.TypeScale.tag).foregroundStyle(it.ball == "me" ? LL.danger : LL.warn)
                    VStack(alignment: .leading, spacing: 0) {
                        Text(book.t(it.text ?? "")).font(LL.TypeScale.detail).foregroundStyle(LL.text).lineLimit(3)
                        Text([it.who.map { person($0) }, S48Rules.shortDay(it.due).map { "期限 " + $0 }].compactMap { $0 }.joined(separator: "・"))
                            .font(LL.TypeScale.note).foregroundStyle(LL.dim)
                    }
                }
            }
            if !p.decided.isEmpty {
                Text("決まったこと").font(LL.TypeScale.note.weight(.semibold)).foregroundStyle(LL.text).padding(.top, LL.Space.xs)
                ForEach(Array(p.decided.enumerated()), id: \.offset) { row in
                    let d = row.element
                    HStack(alignment: .firstTextBaseline, spacing: LL.Space.s) {
                        Image(systemName: d.flipped == true ? "arrow.uturn.left.circle" : "checkmark.seal")
                            .font(LL.TypeScale.tag).foregroundStyle(d.flipped == true ? LL.warn : LL.good)
                        Text([S48Rules.shortDay(d.day), d.text.map { book.t($0) }].compactMap { $0 }.joined(separator: " ")
                             + (d.flipped == true ? "（あとでひっくり返った）" : ""))
                            .font(LL.TypeScale.note).foregroundStyle(d.flipped == true ? LL.dim : LL.text).lineLimit(3)
                    }
                }
            }
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: LL.Space.s) {
                    Text(book.t(p.name)).font(LL.TypeScale.body).foregroundStyle(LL.text)
                    Spacer()
                    if let label = S48Rules.stateLabel(p.state) { S48Chip(text: label, color: stateColor(p.state)) }
                }
                if let line = p.line {
                    Text(book.t(line)).font(LL.TypeScale.note).foregroundStyle(LL.dim).lineLimit(2)
                }
                Text("自分の球 \(p.mine ?? 0)・相手の球 \(p.theirs ?? 0)" + (p.decided.isEmpty ? "" : "・決まった \(p.decided.count)"))
                    .font(LL.TypeScale.note).foregroundStyle(LL.dim)
            }
        }
    }
}

// MARK: - 小さな部品

private func stateColor(_ state: String?) -> Color {
    switch state {
    case "urgent": LL.danger
    case "mine": LL.accent
    case "theirs": LL.warn
    case "calm": LL.good
    default: LL.dim
    }
}

private struct S48Chip: View {
    let text: String
    let color: Color

    var body: some View {
        Text(text)
            .font(LL.TypeScale.tag)
            .foregroundStyle(color)
            .padding(.horizontal, LL.Space.s)
            .padding(.vertical, 2)
            .background(color.opacity(0.14), in: Capsule())
    }
}

private struct S48Count: View {
    let label: String
    let value: Int?
    let color: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(value.map { "\($0)" } ?? "－").font(LL.TypeScale.number).foregroundStyle((value ?? 0) > 0 ? color : LL.dim)
            Text(label).font(LL.TypeScale.note).foregroundStyle(LL.dim)
        }
        .accessibilityElement(children: .combine)
    }
}
