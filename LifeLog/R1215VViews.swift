import SwiftUI

// 2026-12-15: 2 人が混ざった声を分ける画面の部品（決まりと動きは R1215VSplit.swift）。
// - 「この声は誰？」のカード（S26VVoiceBlock の下）に「2 人以上が混ざっている」。押すと家の PC に分けてもらう頼みを送る列に入れ、
//   カードは列から外す（分けた 2 つの声を、それぞれあとで聞く）。分けられなければ元のカードが戻る。
// - 人の画面（PersonView）に「この人かもしれない声」: 名前のボタンにこの人がいる、名前の無い声のカード（発言と声）と
//   「この人」「違う」。「この声は誰？」をそのまま開く入口も。分けた声の人の画面には「元に戻す」。
// カードの中身は S26VVoiceBlock と S23ReviewView をそのまま使う（同じ決まりを二重に書かない）。

/// 「この声は誰？」のカードの下に置く（S26VVoiceBlock から）
struct R1215VMixedButton: View {
    @Environment(Pipeline.self) private var pipeline
    let item: ReviewItem

    var body: some View {
        let book = R1215VBook.shared
        let number: String? = S26VVoice.number(item)
        if let number, let note = book.notes[number] {
            Text(note).font(.caption).foregroundStyle(LL.warn).fixedSize(horizontal: false, vertical: true)
        }
        if let number, book.record(for: number) != nil {
            Text("2 人に分けた声です（仮）。人の画面で元に戻せます。")
                .font(.caption2).foregroundStyle(LL.dim)
        } else if let number, book.isPending(number) {
            Label("2 人に分けるよう家の PC に頼みました。分けたら、それぞれを聞きます。", systemImage: "hourglass")
                .font(.caption).foregroundStyle(LL.dim)
        } else if R1215VRules.mixedOffered(item, people: pipeline.people) {
            Button {
                book.ask(item, pipeline: pipeline)
                LLHaptic.confirm.play()
            } label: {
                Label(R1215VRules.mixedLabel, systemImage: "person.2.wave.2")
            }
            .buttonStyle(LLPillButtonStyle(tint: LL.dim))
        }
    }
}

/// 人の画面（PersonView）に置く
struct R1215VPersonSection: View {
    @Environment(Pipeline.self) private var pipeline
    let personID: String

    var body: some View {
        let person: SpeakerLabeler.Person? = pipeline.people.first { $0.id == personID }
        if let record = R1215VBook.shared.record(for: personID) {
            R1215VUndoSection(record: record)
        }
        if let person, person.isNamed {
            R1215VCandidatesSection(name: person.displayName)
        }
    }
}

/// 分けた声の「元に戻す」
private struct R1215VUndoSection: View {
    @Environment(Pipeline.self) private var pipeline
    let record: R1215VRecord
    @State private var working = false
    @State private var confirm = false

    var body: some View {
        let canUndo: Bool = R1215VRules.canUndo(record, people: pipeline.people)
        Section {
            Text("人物\(record.source) の声を、\(record.on) に 2 人に分けました（\(record.times.count) 行を人物\(record.target) へ。仮）。")
                .font(.callout).fixedSize(horizontal: false, vertical: true)
            if canUndo {
                Button(working ? "戻しています…" : "元に戻す") { confirm = true }
                    .disabled(working)
            } else {
                Text("どちらかに名前を付けたあとは戻しません。行ごとに直すときは、記録の行から直してください。")
                    .font(.caption).foregroundStyle(LL.dim)
            }
        } header: {
            Text("2 人に分けた声")
        }
        .confirmationDialog("分けた行を元の人物\(record.source) に戻しますか？", isPresented: $confirm, titleVisibility: .visible) {
            Button("元に戻す") { undo() }
        }
    }

    private func undo() {
        working = true
        Task {
            await R1215VBook.shared.undo(record, pipeline: pipeline)
            working = false
        }
    }
}

/// 「この人かもしれない声」
private struct R1215VCandidatesSection: View {
    let name: String

    var body: some View {
        let book = S20Book.shared
        let open: [ReviewItem] = book.openVoiceAsks()
        let mine: [ReviewItem] = R1215VRules.candidates(for: name, items: open, notThis: R1215VBook.shared.notThis)
        Section {
            ForEach(mine.prefix(3), id: \.id) { item in
                R1215VCandidateCard(item: item, name: name)
            }
            if mine.isEmpty {
                Text("いまは、この人かもしれない名前の無い声はありません。").font(.caption).foregroundStyle(LL.dim)
            }
            if !open.isEmpty {
                NavigationLink {
                    R1215VAskListView()
                } label: {
                    LabeledContent("「この声は誰？」をぜんぶ見る", value: "\(open.count) 枚")
                }
            }
        } header: {
            Text("この人かもしれない声")
        } footer: {
            Text("名前の無い声のうち、名前の候補に「\(name)」が入っているものです。発言と声を聞いて、この人なら「この人」を押してください（押すまでまとめません）。")
        }
    }
}

private struct R1215VCandidateCard: View {
    @Environment(Pipeline.self) private var pipeline
    let item: ReviewItem
    let name: String
    @State private var done: String?

    var body: some View {
        VStack(alignment: .leading, spacing: LL.Space.s) {
            Text(item.question).font(.callout.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
            S26VVoiceBlock(item: item)
            if let done {
                Label(done, systemImage: "checkmark.circle").font(.caption).foregroundStyle(LL.good)
            } else {
                buttons
            }
            NavigationLink("「この声は誰？」を開く") { S23ReviewView(id: item.id, fallback: item.question) }
                .font(.caption)
        }
        .padding(.vertical, LL.Space.xs)
    }

    private var buttons: some View {
        HStack(spacing: LL.Space.m) {
            Button {
                notThis()
            } label: {
                Label("違う", systemImage: "xmark").frame(maxWidth: .infinity)
            }
            .buttonStyle(LLPillButtonStyle(tint: LL.danger))
            Button {
                isThis()
            } label: {
                Label("この人", systemImage: "checkmark").frame(maxWidth: .infinity)
            }
            .buttonStyle(LLPillButtonStyle(tint: LL.good, filled: true))
        }
    }

    private func isThis() {
        guard let value = R1215VRules.choice(for: name, in: item) else { return }
        S20Book.shared.answer(item, value)
        let pc = pipeline.homePC
        Task { await MothershipOutbox.send(pc) }
        LLHaptic.done.play()
        Tally.add("r1215v.person.isThis")
        done = "「\(name)」と答えました"
    }

    private func notThis() {
        // 「この声は ◯◯ さんですか」は「いいえ」で答える。名前を聞く問いは、この人の候補から外すだけ（問いは残す）
        if item.kind == "speaker_line" {
            S20Book.shared.answer(item, "no")
            let pc = pipeline.homePC
            Task { await MothershipOutbox.send(pc) }
        } else {
            R1215VBook.shared.markNotThis(item, name: name)
        }
        LLHaptic.confirm.play()
        done = "この人ではない、にしました"
    }
}

/// まだ答えていない「この声は誰？」の一覧（押すと 1 問の画面）
struct R1215VAskListView: View {
    var body: some View {
        let items: [ReviewItem] = S20Book.shared.openVoiceAsks()
        LLList {
            Section {
                ForEach(items, id: \.id) { item in
                    NavigationLink {
                        S23ReviewView(id: item.id, fallback: item.question)
                    } label: {
                        Text(item.question).font(.callout).lineLimit(2)
                    }
                }
                if items.isEmpty {
                    Text("いまは、答えていない「この声は誰？」はありません。").foregroundStyle(LL.dim)
                }
            } footer: {
                Text("1 日に出す問いの上限とは別に、まだ答えていないものをぜんぶ並べています。")
            }
        }
        .navigationTitle("この声は誰？")
        .navigationBarTitleDisplayMode(.inline)
    }
}
