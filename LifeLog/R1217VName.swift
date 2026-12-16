import SwiftUI

// 2026-12-17: 「この声は誰？」のカードに「名前を書く」欄。
// 名前のボタンは、最近話した名前のある人だけ。初めて名前を付ける人はボタンに出ず、答えようがなかった。
// 書いた名前は、ボタンを押したのと同じ道で送る（S20Book.answer → 母艦。端末の声には S29NReviewApply が当てる）。
// - 端末に同じ名前の人がいれば、その人にまとめる（同じ名前の人が 2 人にならない）
// - いなければ、この声にその名前を付ける（これまでの行も直る）
// 欄の下に、送るとどうなるかを一言出す。テストは LifeLogTests/R1217VNameTests.swift。

enum R1217VName {
    static let placeholder = "候補に無ければ、名前を書く"

    /// 欄を出す問いか（名前を聞く問いで、ボタンで答える形）
    static func offered(_ item: ReviewItem) -> Bool {
        S29NReviewLink.isNameAsk(item) && S22Rules.answerStyle(answer: item.answer, choices: item.choices) == "pick"
    }

    /// 送れる名前。前後の空白を取る。空・20 字を超える・答えでない言葉（分からない など）・「人物N」は nil
    static func value(_ raw: String) -> String? {
        let v = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !v.isEmpty, v.count <= 20 else { return nil }
        if S29NReviewLink.notNames.contains(v) || S29NReviewLink.notNames.contains(v.lowercased()) { return nil }
        if S29NRules.unnamedID(v) != nil || v.hasPrefix("人物") { return nil }
        return v
    }

    /// 送るとどうなるかの一言（送れないときは nil）
    static func preview(_ raw: String, number: String?, people: [SpeakerLabeler.Person]) -> String? {
        guard let v = value(raw) else { return nil }
        switch S29NReviewLink.action(value: v, number: number, people: people) {
        case .assign(let id):
            let name = people.first { $0.id == id }?.displayName ?? v
            return "「\(name)」と同じ人としてまとめます"
        case .rename(let name):
            return "この声に「\(name)」という名前を付けます（これまでの行も直ります）"
        case .quiet:
            return "知らない人として、もう聞きません"
        case .none:
            return "答えとして送ります（この端末の声は変えません）"
        }
    }
}

/// 名前のボタンの下に置く「名前を書く」欄
struct R1217VNameField: View {
    @Environment(Pipeline.self) private var pipeline
    let item: ReviewItem
    let onSend: (String) -> Void
    @State private var text = ""

    var body: some View {
        VStack(alignment: .leading, spacing: LL.Space.xs) {
            HStack {
                TextField(R1217VName.placeholder, text: $text)
                    .textFieldStyle(.roundedBorder)
                    .submitLabel(.send)
                    .onSubmit(send)
                Button("送る", action: send)
                    .buttonStyle(LLPillButtonStyle(filled: true))
                    .disabled(R1217VName.value(text) == nil)
            }
            if let note = R1217VName.preview(text, number: S26VVoice.number(item), people: pipeline.people) {
                Text(note).font(.caption).foregroundStyle(LL.dim).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func send() {
        guard let v = R1217VName.value(text) else { return }
        Tally.add("r1217v.name.typed")
        text = ""
        onSend(v)
    }
}
