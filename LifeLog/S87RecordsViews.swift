import MapKit
import SwiftUI

// s87（2026-12-31）: 「記録」の画面（日付の帯・見出し・写真と道と数の箱・その日の過ごし方の一覧）と、「今日」に出す 2 つ
// （録音の状態の 1 行・今日の会話）、下の入口の組み替え。決まりは S87Rules.swift、材料は S87Book.swift。日記は S87JournalViews.swift。

// MARK: - 下の入口

struct S87TabLabel: View {
    let tab: AppTab

    var body: some View {
        let item = S87Front.item(tab)
        Label(item.title, systemImage: item.symbol)
    }
}

/// 「今日」の入口。奥（か直す）を開いているあいだは、その画面をこの入口の中に出す
struct S87TodayTab: View {
    @Environment(Pipeline.self) private var pipeline
    let fixCount: Int

    var body: some View {
        if S87Front.showsDeep(pipeline.tab) {
            S36ADeepTab(fixCount: fixCount)
        } else {
            TodayView(fixCount: fixCount)
        }
    }
}

/// 奥が「今日」の入口の中にあるときの、今日へ戻るボタン
struct S87BackToToday: ViewModifier {
    @Environment(Pipeline.self) private var pipeline
    @AppStorage(S87Front.key) private var front = true
    @AppStorage(S36ATabs.onKey) private var tabsOn = true

    func body(content: Content) -> some View {
        content.toolbar {
            if S87Front.active(front, tabs: tabsOn) {
                ToolbarItem(placement: .topBarLeading) {
                    Button("今日へ", systemImage: "chevron.backward") { pipeline.tab = .today }
                        .accessibilityIdentifier("s87.deep.back")
                }
            }
        }
    }
}

extension View {
    func s87BackToToday() -> some View { modifier(S87BackToToday()) }
}

/// 前の形に戻すスイッチ（奥の一覧と「下の入口」の設定に出す）
struct S87FrontToggle: View {
    @AppStorage(S87Front.key) private var front = true

    var body: some View {
        Section {
            Toggle("記録を下の入口に出す", isOn: $front)
                .onChange(of: front) { Tally.add(front ? "s87.front.on" : "s87.front.off") }
                .accessibilityIdentifier("s87.front.toggle")
        } footer: {
            Text("オン: " + S87Front.bar.map(\.title).joined(separator: "・") + "（奥は「今日」の右上）。オフ: "
                 + S36ATabs.afterTitles.joined(separator: "・") + "（2026 年 12 月までの形）。初めはオンです。")
        }
    }
}

/// 「今日」の右上の「奥」（設定・直す・ふり返り・ほかの画面。数は直すの今日やる分）
struct S87DeepButton: View {
    @Environment(Pipeline.self) private var pipeline
    let fixCount: Int

    var body: some View {
        Button {
            Tally.add("s87.deep")
            pipeline.tab = .deep
        } label: {
            Label("奥", systemImage: "square.grid.2x2")
                .overlay(alignment: .topTrailing) {
                    if fixCount > 0 {
                        Circle().fill(LL.accent).frame(width: 7, height: 7).offset(x: 3, y: -3)
                    }
                }
        }
        .accessibilityLabel(fixCount > 0 ? "奥（設定・直す \(fixCount) 件・ほかの画面）" : "奥（設定・直す・ほかの画面）")
        .accessibilityIdentifier("s87.deep")
    }
}

/// 「記録」の入口。日ごとは新しい画面・人や場所やお金やふり返りは前の画面（上の切り替えの「日ごと」で戻る）
struct S87RecordsTab: View {
    @AppStorage(S30TTabs.recordsPageKey) private var page = S30TTabs.RecordsPage.days

    var body: some View {
        if page == .days {
            NavigationStack {
                S87RecordsHome { page = $0 }
                    .settingsGear()
            }
        } else {
            RecordsView()
        }
    }
}

// MARK: - 記録

struct S87RecordsHome: View {
    @Environment(Pipeline.self) private var pipeline
    @Environment(\.displayScale) private var displayScale
    let open: (S30TTabs.RecordsPage) -> Void
    @State private var day = ""
    /// この画面を開いた日（日付が変わったら、今日へ戻す）
    @State private var openedOn = ""
    @State private var recorded: [String] = []
    @State private var strip: [String] = []
    @State private var model = S87DayModel()
    @State private var showCalendar = false
    @State private var showOldList = false

    private var book: S87Book { S87Book.shared }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: LL.Space.l) {
                S87DayStrip(days: strip, marked: Set(recorded), day: day) { pick($0) }
                if !day.isEmpty && model.day == day {
                    VStack(alignment: .leading, spacing: LL.Space.l) {
                        S87DayHead(model: model, newest: strip.last ?? day) { pick($0) }
                        S87Boxes(model: model)
                        S87ChunkList(model: model)
                        S87DayLinks(day: day, plaudOnly: model.talks.isEmpty && pipeline.homeFeeds.fill(for: day) != nil)
                    }
                    .padding(.horizontal, LL.Space.l)
                    .readingWidth()
                }
            }
            .padding(.vertical, LL.Space.s)
        }
        .background(LL.bg.ignoresSafeArea())
        .navigationTitle("記録")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { tools }
        .countsOpen("recordsDays")
        .onAppear { appear() }
        .onChange(of: book.wanted) { takeWanted() }
        .onChange(of: pipeline.recordsVersion) { recorded = pipeline.recordedDays() }
        .task(id: day) {
            guard !day.isEmpty else { return }
            await model.load(day, pipeline: pipeline, scale: displayScale)
        }
        .task {
            await book.refreshHeads(pc: pipeline.homePC)
            strip = S87Days.strip(first: firstDay, today: HealthExport.dayKey(.now))
        }
        .refreshable { await model.load(day, pipeline: pipeline, scale: displayScale, force: true) }
        .navigationDestination(isPresented: $showOldList) { DaysPage() }
        .sheet(isPresented: $showCalendar) {
            S87CalendarSheet(day: day, recorded: recorded) { picked in
                showCalendar = false
                if let picked { pick(picked) }
            }
        }
    }

    @ToolbarContentBuilder
    private var tools: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            NavigationLink {
                UnifiedSearchView()
            } label: {
                Label("探す", systemImage: "magnifyingglass")
            }
        }
        ToolbarItem(placement: .topBarTrailing) {
            Button("日付を選ぶ", systemImage: "calendar") {
                Tally.add("s87.calendar")
                showCalendar = true
            }
            .accessibilityIdentifier("s87.calendar")
        }
        ToolbarItem(placement: .topBarTrailing) {
            Menu("ほかの見方", systemImage: "ellipsis.circle") {
                Button("人", systemImage: "person.2") { open(.people) }
                Button("場所", systemImage: "mappin.and.ellipse") { open(.places) }
                Button("お金", systemImage: "yensign.circle") { open(.money) }
                Button("ふり返り", systemImage: "clock.arrow.circlepath") { open(.lookBack) }
                Button("日付の一覧（前の形）", systemImage: "list.bullet") { showOldList = true }
            }
            .accessibilityIdentifier("s87.more")
        }
    }

    private var firstDay: String? {
        [recorded.min(), book.heads.keys.min()].compactMap { $0 }.min()
    }

    private func pick(_ next: String) {
        guard next != day else { return }
        Tally.add("s87.day")
        day = next
    }

    private func appear() {
        let today = HealthExport.dayKey(.now)
        recorded = pipeline.recordedDays()
        if let first = recorded.first ?? strip.first { book.loadSaved(first) }
        strip = S87Days.strip(first: firstDay, today: today)
        if book.wanted != nil {
            takeWanted()
        } else if day.isEmpty || openedOn != today {
            let has = pipeline.conversations(on: today).contains { !$0.lines.isEmpty }
            day = S87Days.opening(today: today, hasToday: has, recorded: recorded)
        }
        openedOn = today
    }

    private func takeWanted() {
        guard let wanted = book.wanted else { return }
        book.wanted = nil
        day = wanted
    }
}

/// 日付の帯。横に送ると前の日へ・押すとその日
struct S87DayStrip: View {
    let days: [String]
    let marked: Set<String>
    let day: String
    let pick: (String) -> Void
    @ScaledMetric(relativeTo: .callout) private var height: CGFloat = 66
    @ScaledMetric(relativeTo: .callout) private var width: CGFloat = 46

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(spacing: LL.Space.xs) {
                    ForEach(days, id: \.self) { d in
                        cell(d).id(d)
                    }
                }
                .padding(.horizontal, LL.Space.l)
            }
            .defaultScrollAnchor(.trailing)
            .frame(height: height)
            .onChange(of: day) { withAnimation(LL.Motion.fade) { proxy.scrollTo(day, anchor: .center) } }
            .onChange(of: days.count) { proxy.scrollTo(day, anchor: .center) }
        }
    }

    private func cell(_ d: String) -> some View {
        let date = S87Days.date(d) ?? .now
        let on = d == day
        let has = marked.contains(d)
        return Button {
            pick(d)
        } label: {
            VStack(spacing: 2) {
                Text(date.formatted(.dateTime.weekday(.narrow).locale(LL.ja)))
                    .font(.caption2)
                Text(date.formatted(.dateTime.day(.defaultDigits).locale(Locale(identifier: "en_US_POSIX"))))
                    .font(.callout.weight(on ? .bold : .medium).monospacedDigit())
                Circle().fill(on ? LL.bg : LL.accent).frame(width: 4, height: 4).opacity(has ? 1 : 0)
            }
            .foregroundStyle(on ? LL.bg : (has ? LL.text : LL.dim))
            .frame(width: width, height: height)
            .background(on ? LL.accent : Color.clear, in: RoundedRectangle(cornerRadius: LL.Radius.small))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(date.formatted(.dateTime.month().day().weekday(.wide).locale(LL.ja)) + (has ? "・記録あり" : ""))
        .accessibilityAddTraits(on ? .isSelected : [])
        .accessibilityIdentifier("s87.day." + d)
    }
}

/// 見出しと日付。見出しを押すと日記
struct S87DayHead: View {
    let model: S87DayModel
    let newest: String
    let pick: (String) -> Void

    var body: some View {
        let date = S87Days.date(model.day) ?? .now
        let head = S87Text.headline(model.page, activities: model.activities)
        let line = [date.formatted(.dateTime.month().day().weekday(.abbreviated).locale(LL.ja)), model.page?.weather]
            .compactMap { $0 }.joined(separator: "・")
        VStack(alignment: .leading, spacing: LL.Space.xs) {
            HStack(alignment: .firstTextBaseline, spacing: LL.Space.s) {
                Text(line).font(LL.TypeScale.note).foregroundStyle(LL.dim)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                arrow("前の日", "chevron.backward", -1)
                arrow("次の日", "chevron.forward", 1)
            }
            NavigationLink {
                S87JournalView(model: model)
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: LL.Space.xs) {
                    Text(head ?? "この日の記録")
                        .font(LL.TypeScale.screenTitle)
                        .foregroundStyle(LL.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Image(systemName: "chevron.forward").font(.footnote.weight(.semibold)).foregroundStyle(LL.dim)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint("日記を開きます")
            .accessibilityIdentifier("s87.journal")
        }
    }

    @ViewBuilder
    private func arrow(_ name: String, _ symbol: String, _ by: Int) -> some View {
        let next = S87Days.step(model.day, by: by)
        Button {
            if let next { pick(next) }
        } label: {
            Image(systemName: symbol).padding(LL.Space.xs).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(LL.accent)
        .disabled(next == nil || (next ?? "") > newest)
        .accessibilityLabel(name)
    }
}

/// 写真・道・数の箱。写真の無い日は道と数だけ・出かけていない日は数だけ
struct S87Boxes: View {
    private struct Number: Identifiable {
        let name: String
        let value: String
        let symbol: String
        var id: String { name }

        static func list(talk: Int, steps: Int?, sleep: Int?) -> [Number] {
            var out: [Number] = []
            if talk > 0 { out.append(Number(name: "会話", value: S87Text.minutes(talk), symbol: "bubble.left")) }
            if let steps { out.append(Number(name: "歩数", value: steps.formatted(), symbol: "figure.walk")) }
            if let sleep { out.append(Number(name: "睡眠", value: S87Text.minutes(sleep), symbol: "moon.zzz")) }
            return out
        }
    }

    let model: S87DayModel
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let stays = model.page?.stays ?? []
        let hasRoute = model.spots.count >= 2 && (stays.isEmpty || S87Route.wentOut(stays))
        VStack(spacing: LL.Space.s) {
            if let cover = model.cover {
                if hasRoute && !typeSize.isAccessibilitySize {
                    HStack(spacing: LL.Space.s) {
                        photo(cover, height: 200)
                        route(stays, height: 200)
                    }
                } else {
                    photo(cover, height: 220)
                    if hasRoute { route(stays, height: 160) }
                }
            } else if hasRoute {
                route(stays, height: 160)
            }
            numbers
        }
    }

    private func photo(_ image: UIImage, height: CGFloat) -> some View {
        NavigationLink {
            S87JournalView(model: model)
        } label: {
            Color.clear
                .overlay { Image(uiImage: image).resizable().scaledToFill() }
                .frame(maxWidth: .infinity)
                .frame(height: height)
                .clipShape(RoundedRectangle(cornerRadius: LL.Radius.card))
                .contentShape(RoundedRectangle(cornerRadius: LL.Radius.card))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("この日の写真。押すと日記")
    }

    private func route(_ stays: [S87Page.Stay], height: CGFloat) -> some View {
        NavigationLink {
            S87JournalView(model: model, mode: .map)
        } label: {
            S87RouteMap(spots: model.spots, fine: model.fineRoute, stays: stays, live: false)
                .id(model.day + "\(model.spots.count)")
                .frame(maxWidth: .infinity)
                .frame(height: height)
                .allowsHitTesting(false)
                .overlay(alignment: .bottomLeading) {
                    if let km = model.distanceKm {
                        Text(S87Text.distance(km))
                            .font(LL.TypeScale.tag)
                            .foregroundStyle(LL.text)
                            .padding(.horizontal, LL.Space.s)
                            .padding(.vertical, LL.Space.xs)
                            .background(.regularMaterial, in: Capsule())
                            .padding(LL.Space.s)
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: LL.Radius.card))
                .contentShape(RoundedRectangle(cornerRadius: LL.Radius.card))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("通った道" + (model.distanceKm.map { "、" + S87Text.distance($0) } ?? "") + "。押すと地図")
    }

    @ViewBuilder
    private var numbers: some View {
        let talk = model.talkMinutes
        let items = Number.list(talk: talk, steps: model.steps, sleep: model.sleepMin)
        if !items.isEmpty {
            let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: LL.Space.s)) : AnyLayout(HStackLayout(spacing: LL.Space.s))
            layout {
                ForEach(items) { item in
                    VStack(alignment: .leading, spacing: 2) {
                        Label(item.name, systemImage: item.symbol).font(LL.TypeScale.note).foregroundStyle(LL.dim)
                        Text(item.value).font(.headline.monospacedDigit()).foregroundStyle(LL.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(LL.Space.m)
                    .background(LL.surface, in: RoundedRectangle(cornerRadius: LL.Radius.card))
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }
}

/// 通った道。細かい点があれば実線・滞在をまっすぐ結んだだけなら点線
struct S87RouteMap: View {
    let spots: [S87Route.Spot]
    let fine: Bool
    let stays: [S87Page.Stay]
    /// 指で動かせるか（箱の中では動かさない）
    let live: Bool

    var body: some View {
        let all = spots.map { CLLocationCoordinate2D(latitude: $0.lat, longitude: $0.lon) }
        let line = fine ? MapRules.thinned(all) : all
        let marks = Array(stays.enumerated())
        Map(initialPosition: MapRules.rect(for: line).map { .rect($0) } ?? .automatic, interactionModes: live ? .all : []) {
            MapPolyline(coordinates: line)
                .stroke(LL.accent, style: StrokeStyle(lineWidth: 3, lineCap: .round, lineJoin: .round, dash: fine ? [] : [6, 6]))
            ForEach(marks, id: \.offset) { _, stay in
                Annotation(live ? (stay.name ?? "") : "", coordinate: CLLocationCoordinate2D(latitude: stay.lat, longitude: stay.lon)) {
                    Circle().fill(LL.accent).frame(width: 9, height: 9)
                        .overlay { Circle().strokeBorder(Color.white, lineWidth: 1.5) }
                }
            }
        }
        .mapStyle(.standard(pointsOfInterest: .excludingAll))
    }
}

/// その日の過ごし方の一覧（時刻・見出し・長さ・場所と相手・写真の数）。押すと、その時間の会話と音
struct S87ChunkList: View {
    let model: S87DayModel

    var body: some View {
        VStack(alignment: .leading, spacing: LL.Space.s) {
            HStack(spacing: LL.Space.s) {
                Text("この日の会話").font(LL.TypeScale.section).foregroundStyle(LL.text).accessibilityAddTraits(.isHeader)
                if model.building { ProgressView().controlSize(.small) }
            }
            VStack(spacing: 0) {
                ForEach(model.activities) { a in
                    if a.kind == .recorded, let first = a.first, let last = a.last {
                        NavigationLink {
                            ConversationsView(day: model.day, range: first...last)
                                .navigationTitle(a.title)
                                .onAppear { Tally.add("s87.chunk") }
                        } label: {
                            row(time: S87Today.clock(a.start), title: a.title,
                                detail: S87Text.chunkDetail(a, photos: model.photoCount(from: a.start, to: a.end)), link: true)
                        }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("s87.chunk")
                    } else {
                        row(time: S87Today.clock(a.start), title: a.title, detail: S87Text.chunkDetail(a, photos: 0), link: false)
                    }
                    Divider().overlay(LL.line).padding(.leading, LL.Space.m)
                }
                if let first = model.newer.first {
                    NavigationLink {
                        ConversationsView(day: model.day, range: first.start...Date.distantFuture)
                            .navigationTitle("まだまとめていない会話")
                    } label: {
                        row(time: S87Today.clock(first.start), title: "まだまとめていない会話",
                            detail: "\(model.newer.count) 件・話が 3 分途切れると、まとめに入ります", link: true)
                    }
                    .buttonStyle(.plain)
                }
                if model.activities.isEmpty && model.newer.isEmpty {
                    Text(model.loaded ? "この日の会話の記録はありません。" : "集めています…")
                        .font(LL.TypeScale.detail).foregroundStyle(LL.dim)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(LL.Space.m)
                }
            }
            .background(LL.surface, in: RoundedRectangle(cornerRadius: LL.Radius.card))
        }
    }

    private func row(time: String, title: String, detail: String, link: Bool) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: LL.Space.m) {
            Text(time).font(.subheadline.monospacedDigit()).foregroundStyle(LL.dim)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(LL.TypeScale.cardTitle).foregroundStyle(link ? LL.text : LL.dim)
                Text(detail).font(LL.TypeScale.note).foregroundStyle(LL.dim)
            }
            .multilineTextAlignment(.leading)
            Spacer(minLength: 0)
            if link { Image(systemName: "chevron.forward").font(.caption2).foregroundStyle(LL.dim) }
        }
        .padding(LL.Space.m)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// この日の、ほかの見方（前からある画面へ）
struct S87DayLinks: View {
    let day: String
    let plaudOnly: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: LL.Space.m) {
            if plaudOnly {
                NavigationLink {
                    PlaudOnlyDayView(day: day)
                } label: {
                    Label("PLAUD の文字起こしを読む", systemImage: "waveform.badge.mic")
                }
            }
            NavigationLink {
                DayView(day: day)
            } label: {
                Label("場所・お金・LINE も入れて見る", systemImage: "list.bullet.indent")
            }
            .accessibilityIdentifier("s87.dayView")
            if let date = S87Days.date(day) {
                NavigationLink {
                    DayBandView(day: date)
                } label: {
                    Label("1 日の帯で選ぶ（消す・書き出す・印）", systemImage: "slider.horizontal.below.rectangle")
                }
            }
        }
        .font(LL.TypeScale.detail)
        .foregroundStyle(LL.accent)
    }
}

/// 日付を選ぶ: カレンダーと、見出しの一覧（見出しの言葉でしぼれる）
struct S87CalendarSheet: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    let day: String
    let recorded: [String]
    let done: (String?) -> Void
    @State private var date = Date.now
    @State private var query = ""

    var body: some View {
        let heads = S87Book.shared.heads
        let all = Set(recorded).union(heads.keys).sorted(by: >)
        let word = query.trimmingCharacters(in: .whitespaces)
        let shown = word.isEmpty ? all : all.filter { ($0 + (heads[$0] ?? "")).localizedCaseInsensitiveContains(word) }
        NavigationStack {
            LLList {
                if word.isEmpty {
                    Section {
                        let from = all.last.flatMap { S87Days.date($0) } ?? .now
                        if typeSize.isAccessibilitySize {
                            DatePicker("日付", selection: $date, in: from...Date.now, displayedComponents: .date)
                                .datePickerStyle(.compact)
                        } else {
                            DatePicker("日付", selection: $date, in: from...Date.now, displayedComponents: .date)
                                .datePickerStyle(.graphical)
                        }
                    }
                    .environment(\.locale, LL.ja)
                }
                Section(word.isEmpty ? "見出し" : "\(shown.count) 日") {
                    ForEach(shown, id: \.self) { d in
                        Button {
                            done(d)
                        } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(heads[d] ?? "（見出しなし）").font(LL.TypeScale.body).foregroundStyle(heads[d] == nil ? LL.dim : LL.text)
                                Text((S87Days.date(d) ?? .now).formatted(.dateTime.year().month().day().weekday(.abbreviated).locale(LL.ja)))
                                    .font(LL.TypeScale.note).foregroundStyle(LL.dim)
                            }
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .searchable(text: $query, prompt: "見出しの言葉（例: 焼肉・旅行）")
            .navigationTitle("日付を選ぶ")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("閉じる") { done(nil) } }
            }
            .onAppear { date = min(S87Days.date(day) ?? .now, .now) }
            .onChange(of: date) {
                let picked = HealthExport.dayKey(date)
                if picked != day { done(picked) }
            }
        }
    }
}

// MARK: - 「今日」に出す 2 つ

/// 録音の状態を 1 行に（時計・iPhone・PLAUD）
struct S87CaptureLine: View {
    @Environment(Pipeline.self) private var pipeline

    var body: some View {
        let now = Date.now
        FlowLayout(spacing: LL.Space.m) {
            ForEach(CaptureDot.allCases) { dot in
                let state = TodayHeroSection.state(dot, pipeline: pipeline, now: now)
                Label {
                    Text(dot.label + " " + S87Capture.word(state)).foregroundStyle(LL.text)
                } icon: {
                    Image(systemName: S87Capture.symbol(state)).foregroundStyle(state.certainty.color)
                }
                .font(LL.TypeScale.note)
                .labelStyle(.titleAndIcon)
            }
        }
        .accessibilityElement(children: .combine)
        // あいさつのカードを畳んだので、朝の「1 年前の今日」の読み込みはここで
        .task { if DayPart.of(.now) == .morning { await OneYearAgoBook.shared.load(pipeline) } }
    }
}

enum S87Capture {
    static func word(_ state: CaptureDotState) -> String {
        switch state {
        case .on: "録っている"
        case .resting: "休み"
        case .stopped: "止まっている"
        case .unknown: "分からない"
        }
    }

    /// 色だけに頼らない印
    static func symbol(_ state: CaptureDotState) -> String {
        switch state {
        case .on: "record.circle"
        case .resting: "pause.circle"
        case .stopped: "exclamationmark.triangle.fill"
        case .unknown: "questionmark.circle"
        }
    }
}

/// 今日の会話（新しい順に 4 つ。押すとその会話・いちばん下から「記録」の今日へ）
struct S87TodayTalks: View {
    @Environment(Pipeline.self) private var pipeline
    let today: String
    let talks: [ConversationLog.Conversation]

    var body: some View {
        let rows = S87Today.rows(talks)
        Section {
            if rows.isEmpty {
                Text("今日の会話はまだありません。").font(LL.TypeScale.detail).foregroundStyle(LL.dim)
            }
            ForEach(rows) { row in
                NavigationLink {
                    ConversationsView(day: today, range: row.start.addingTimeInterval(-1)...row.start.addingTimeInterval(1))
                        .navigationTitle(row.title)
                        .onAppear { Tally.add("s87.today.talk") }
                } label: {
                    LLRow(title: row.title, detail: row.detail)
                }
                .accessibilityIdentifier("s87.today.talk")
            }
            Button {
                Tally.add("s87.today.all")
                UserDefaults.standard.set(S30TTabs.RecordsPage.days.rawValue, forKey: S30TTabs.recordsPageKey)
                S87Book.shared.wanted = today
                pipeline.tab = .records
            } label: {
                HStack {
                    Text("今日の記録を開く").font(LL.TypeScale.body)
                    Spacer()
                    Image(systemName: "chevron.forward").font(.caption2).foregroundStyle(LL.dim)
                }
            }
            .accessibilityIdentifier("s87.today.all")
        } header: {
            LLHeader(title: "今日の会話", symbol: "bubble.left.and.bubble.right")
        }
    }
}
