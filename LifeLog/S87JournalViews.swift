import MapKit
import SwiftUI

// s87（2026-12-31）: 日記のページ。大きい写真の上に日付と見出し・行った所の札・文と写真を交互に・元の会話へ飛べる一言・地図。
// 文は家の PC の「1 日のページ」（母艦の日次のまとめから作ったもの）。無い日は過ごし方の見出しで代わりにする。決まりは S87Rules.swift。

struct S87JournalView: View {
    enum Mode: String, CaseIterable, Identifiable {
        case diary = "日記"
        case list = "時間順"
        case map = "地図"
        var id: String { rawValue }
    }

    @Environment(Pipeline.self) private var pipeline
    @Environment(\.displayScale) private var displayScale
    let model: S87DayModel
    @State private var mode: Mode
    /// 大きく見ている写真
    @State private var zoomed: S87Zoom?

    init(model: S87DayModel, mode: Mode = .diary) {
        self.model = model
        _mode = State(initialValue: mode)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: LL.Space.l) {
                S87JournalCover(model: model)
                VStack(alignment: .leading, spacing: LL.Space.l) {
                    let places = S87Journal.places(model.page)
                    if !places.isEmpty {
                        FlowLayout(spacing: LL.Space.xs) {
                            ForEach(places, id: \.self) { S87PlaceChip(name: $0) }
                        }
                    }
                    Picker("見方", selection: $mode) {
                        ForEach(Mode.allCases) { Text($0.rawValue).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    switch mode {
                    case .diary:
                        S87DiaryBody(model: model) { zoomed = S87Zoom(id: $0) }
                    case .list:
                        S87ChunkList(model: model)
                        S87DayLinks(day: model.day, plaudOnly: false)
                    case .map:
                        S87MapBody(model: model)
                    }
                }
                .padding(.horizontal, LL.Space.l)
                .readingWidth()
            }
            .padding(.bottom, LL.Space.xl)
        }
        .background(LL.bg.ignoresSafeArea())
        .navigationTitle("日記")
        .navigationBarTitleDisplayMode(.inline)
        .countsOpen("s87Journal")
        .task {
            // 集めている途中で開いたとき（前の画面の仕事は、開くと止まる）
            if !model.loaded { await model.load(model.day, pipeline: pipeline, scale: displayScale) }
        }
        .sheet(item: $zoomed) { target in
            PhotoPager(photos: model.pagerPhotos, first: target.id)
        }
    }
}

struct S87Zoom: Identifiable {
    let id: String
}

/// 行った所の札
private struct S87PlaceChip: View {
    let name: String

    var body: some View {
        Label(name, systemImage: "mappin")
            .font(LL.TypeScale.note)
            .foregroundStyle(LL.text)
            .padding(.horizontal, LL.Space.s)
            .padding(.vertical, LL.Space.xs)
            .background(LL.surface2, in: Capsule())
    }
}

/// いちばん上。写真があれば、その上に日付と見出し
private struct S87JournalCover: View {
    let model: S87DayModel
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let date = S87Days.date(model.day) ?? .now
        let head = S87Text.headline(model.page, activities: model.activities) ?? "この日の記録"
        let line = [date.formatted(.dateTime.year().month().day().weekday(.wide).locale(LL.ja)), model.page?.weather]
            .compactMap { $0 }.joined(separator: "・")
        if let cover = model.cover, !typeSize.isAccessibilitySize {
            Color.clear
                .frame(maxWidth: .infinity)
                .frame(height: 340)
                .overlay { Image(uiImage: cover).resizable().scaledToFill() }
                .overlay {
                    LinearGradient(colors: [.clear, .black.opacity(0.7)], startPoint: .center, endPoint: .bottom)
                }
                .overlay(alignment: .bottomLeading) {
                    words(line, head, top: .white, note: .white.opacity(0.85)).padding(LL.Space.l)
                }
                .clipped()
        } else {
            VStack(alignment: .leading, spacing: LL.Space.m) {
                // 文字がとても大きいときは、写真の上に重ねない（はみ出して読めなくなる）
                if let cover = model.cover {
                    Color.clear
                        .frame(maxWidth: .infinity)
                        .frame(height: 220)
                        .overlay { Image(uiImage: cover).resizable().scaledToFill() }
                        .clipped()
                }
                words(line, head, top: LL.text, note: LL.dim).padding(.horizontal, LL.Space.l)
            }
            .padding(.top, model.cover == nil ? LL.Space.l : 0)
        }
    }

    private func words(_ line: String, _ head: String, top: Color, note: Color) -> some View {
        VStack(alignment: .leading, spacing: LL.Space.xs) {
            Text(line).font(LL.TypeScale.note).foregroundStyle(note)
            Text(head).font(.title.weight(.bold)).foregroundStyle(top)
        }
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

/// 日記の本文: まとめ → 時間のかたまりごとに 文・写真・会話の一言
private struct S87DiaryBody: View {
    let model: S87DayModel
    let zoom: (String) -> Void

    var body: some View {
        let blocks = S87Journal.placing(S87Journal.blocks(model.page, activities: model.activities, day: model.day),
                                        photos: model.photos.map(\.taken))
        let quotes = S87Journal.quotes(blocks, talks: model.talks)
        VStack(alignment: .leading, spacing: LL.Space.xl) {
            if let summary = model.page?.summary {
                Text(summary)
                    .font(LL.TypeScale.body)
                    .foregroundStyle(LL.text)
                    .lineSpacing(6)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(blocks) { block in
                VStack(alignment: .leading, spacing: LL.Space.s) {
                    Text(block.time).font(LL.TypeScale.note.monospacedDigit()).foregroundStyle(LL.dim)
                    Text(block.text)
                        .font(LL.TypeScale.body)
                        .foregroundStyle(LL.text)
                        .lineSpacing(6)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    if let quote = quotes[block.id] { S87QuoteRow(day: model.day, quote: quote) }
                    S87PhotoGrid(photos: block.photos.compactMap { model.photos.indices.contains($0) ? model.photos[$0] : nil }, zoom: zoom)
                }
            }
            if blocks.isEmpty {
                if model.photos.isEmpty {
                    Text(model.loaded ? "この日の記録はありません。" : "集めています…")
                        .font(LL.TypeScale.detail).foregroundStyle(LL.dim)
                }
                S87PhotoGrid(photos: model.photos, zoom: zoom)
            }
            if model.page?.summary != nil || !blocks.isEmpty {
                Text("この文は AI が記録から書いたものです。「」の中は、記録の文字起こしのままです。")
                    .font(LL.TypeScale.note)
                    .foregroundStyle(LL.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// 会話の一言。押すと、その会話（文字と音）
private struct S87QuoteRow: View {
    let day: String
    let quote: S87Quote

    var body: some View {
        NavigationLink {
            ConversationsView(day: day, range: quote.conversation.addingTimeInterval(-1)...quote.conversation.addingTimeInterval(1))
                .navigationTitle(S87Today.clock(quote.time) + " の会話")
                .onAppear { Tally.add("s87.quote") }
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: LL.Space.s) {
                Text("「" + quote.text + "」")
                    .font(LL.TypeScale.detail)
                    .foregroundStyle(LL.text)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                Text(S87Today.clock(quote.time)).font(LL.TypeScale.note.monospacedDigit()).foregroundStyle(LL.dim)
                Image(systemName: "chevron.forward").font(.caption2).foregroundStyle(LL.dim)
            }
            .padding(LL.Space.m)
            .background(LL.surface, in: RoundedRectangle(cornerRadius: LL.Radius.small))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityHint("元の会話を開きます")
        .accessibilityIdentifier("s87.quote")
    }
}

/// かたまりの写真。1 枚なら大きく・2 枚以上は 2 列
private struct S87PhotoGrid: View {
    let photos: [S87Photo]
    let zoom: (String) -> Void

    var body: some View {
        if photos.count == 1, let only = photos.first {
            cell(only, height: 230)
        } else if !photos.isEmpty {
            LazyVGrid(columns: [GridItem(.flexible(), spacing: LL.Space.s), GridItem(.flexible(), spacing: LL.Space.s)], spacing: LL.Space.s) {
                ForEach(photos) { cell($0, height: 150) }
            }
        }
    }

    private func cell(_ photo: S87Photo, height: CGFloat) -> some View {
        Button {
            if photo.asset != nil { zoom(photo.id) }
        } label: {
            Color.clear
                .frame(maxWidth: .infinity)
                .frame(height: height)
                .overlay { Image(uiImage: photo.image).resizable().scaledToFill() }
                .clipShape(RoundedRectangle(cornerRadius: LL.Radius.small))
                .contentShape(RoundedRectangle(cornerRadius: LL.Radius.small))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(S87Today.clock(photo.taken) + " の写真")
    }
}

/// 地図と、行った所の一覧
private struct S87MapBody: View {
    let model: S87DayModel

    var body: some View {
        let stays = model.page?.stays ?? []
        VStack(alignment: .leading, spacing: LL.Space.m) {
            if model.spots.count >= 2 {
                S87RouteMap(spots: model.spots, fine: model.fineRoute, stays: stays, live: true)
                    .id(model.day + "\(model.spots.count)")
                    .frame(maxWidth: .infinity)
                    .frame(height: 380)
                    .clipShape(RoundedRectangle(cornerRadius: LL.Radius.card))
                Text((model.distanceKm.map { S87Text.distance($0) + "。" } ?? "")
                     + (model.fineRoute ? "線は、この端末に残っている位置をつないだものです。" : "点線は、いた所をまっすぐ結んだだけで、通った道そのものではありません。"))
                    .font(LL.TypeScale.note).foregroundStyle(LL.dim)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text("この日の位置の記録はありません。").font(LL.TypeScale.detail).foregroundStyle(LL.dim)
            }
            if !stays.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(stays.enumerated()), id: \.offset) { _, stay in
                        HStack(alignment: .firstTextBaseline, spacing: LL.Space.m) {
                            Text(stay.start + "〜" + stay.end).font(.subheadline.monospacedDigit()).foregroundStyle(LL.dim)
                            Text(stay.name ?? "名前の分からない所").font(LL.TypeScale.body)
                                .foregroundStyle(stay.name == nil ? LL.dim : LL.text)
                            Spacer(minLength: 0)
                        }
                        .padding(LL.Space.m)
                        .accessibilityElement(children: .combine)
                        Divider().overlay(LL.line).padding(.leading, LL.Space.m)
                    }
                }
                .background(LL.surface, in: RoundedRectangle(cornerRadius: LL.Radius.card))
            }
        }
    }
}
