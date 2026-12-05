import Foundation
import SwiftUI

/// s55（2026-12-05）: 人物ノートとアプリの人のページの二重管理をやめる。正本は母艦の人物ノート（people/<名前>.md）。
/// - 読む: GET /people-pages の各項目に省ける "note"（{"name","sections":[{"title","auto","lines"}]}）。人のページの下に「ノート」として出す。
///   auto は機械が書き直す箱（本人が中を直しても次の更新で消える）なので、題の横に「自動」の小さな札を付ける。
///   行は markdown の 1 行のまま届く（"- "・"  - "・"### "・"| a | b |"）。ここでは書き方を読み分けて、文として見せるだけ。
/// - 書く: 「メモを足す」→ POST /people-pages/memo {"id","name","text"}（features の "personmemo" があるときだけ欄を出す）。
///   家の PC が母艦の inbox/person_memo/ に置き、母艦が次の更新でノートに書き足す。
/// 中身の文（ノート・メモ）は記録（ログ）に書かない。

// MARK: - 形

struct PersonNoteSection: Codable, Equatable {
    var title: String
    /// 機械が書き直す箱か
    var auto: Bool = false
    var lines: [String] = []
}

struct PersonNote: Codable, Equatable {
    var name: String = ""
    var sections: [PersonNoteSection] = []
}

/// ノートの 1 行の読み分け
enum PersonNoteLine: Equatable {
    /// ふつうの文
    case text(String)
    /// 箇条書き（"- " を外したもの。level は字下げの深さ。0 が一番上）
    case bullet(String, level: Int)
    /// 小見出し（"### " を外したもの）
    case heading(String)
    /// 表の 1 行（"| a | b |" のまま。等幅で見せる）
    case table(String)
}

// MARK: - 決まり（決まった入力から決まった出力だけ。テストは LifeLogTests/S55Tests.swift）

enum PersonNoteRules {
    static let sectionLimit = 20
    static let lineLimit = 40
    static let titleMax = 60
    static let lineMax = 300
    static let nameMax = 40
    /// たたんでいるときに見せる行の数
    static let collapsed = 6
    /// メモの長さ（Unicode のスカラーで数える。家の PC の len() と同じ数え方）
    static let memoMax = 500
    /// id・名前の長さ
    static let keyMax = 80
    static let feature = "personmemo"
    static let memoPath = "people-pages/memo"
    static let sentMessage = "送りました。次の更新でノートに入ります"

    struct RawSection: Decodable {
        var title: String?
        var auto: Bool?
        var lines: [LossyRow<String>]?
    }

    struct RawNote: Decodable {
        var name: String?
        var sections: [LossyRow<RawSection>]?
    }

    private static func isControl(_ scalar: Unicode.Scalar) -> Bool {
        scalar.properties.generalCategory == .control
    }

    /// ノートの 1 行。制御文字は空白にし、右の空白を除く（頭の空白は字下げなので残す）。空なら nil
    static func line(_ text: String?) -> String? {
        guard let text else { return nil }
        var out: String = ""
        for scalar in text.unicodeScalars {
            if isControl(scalar) {
                out.append(" ")
            } else {
                out.unicodeScalars.append(scalar)
            }
        }
        while let last = out.last, last.isWhitespace {
            out.removeLast()
        }
        if out.trimmingCharacters(in: .whitespaces).isEmpty { return nil }
        return out.count > lineMax ? String(out.prefix(lineMax)) : out
    }

    /// 届いたノートを確かめる。題の無い節・文でない行は落とす。節が 1 つも無ければ nil
    static func note(_ raw: RawNote?) -> PersonNote? {
        guard let raw else { return nil }
        var sections: [PersonNoteSection] = []
        for row in raw.sections ?? [] {
            guard let s = row.value, let title = MothershipFeeds.cut(s.title, titleMax) else { continue }
            var lines: [String] = []
            for l in s.lines ?? [] {
                if let text = line(l.value) { lines.append(text) }
                if lines.count >= lineLimit { break }
            }
            sections.append(PersonNoteSection(title: title, auto: s.auto == true, lines: lines))
            if sections.count >= sectionLimit { break }
        }
        if sections.isEmpty { return nil }
        return PersonNote(name: MothershipFeeds.cut(raw.name, nameMax) ?? "", sections: sections)
    }

    /// 表の区切りの行（"|---|:--:|"）か
    static func isTableRule(_ text: String) -> Bool {
        var dash = false
        for ch in text {
            if ch == "-" {
                dash = true
            } else if ch != "|" && ch != ":" && ch != " " {
                return false
            }
        }
        return dash
    }

    /// 1 行を読み分ける。見せなくてよい行（表の区切り・中身の無い箇条書き）は nil
    static func kind(_ line: String) -> PersonNoteLine? {
        var spaces: Int = 0
        for ch in line {
            if ch == " " {
                spaces += 1
            } else if ch == "\u{3000}" {
                spaces += 2
            } else {
                break
            }
        }
        let body: String = String(line.drop(while: { $0 == " " || $0 == "\u{3000}" }))
        if body.isEmpty { return nil }
        if body.hasPrefix("#") {
            let hashes: Int = body.prefix(while: { $0 == "#" }).count
            let rest: String = String(body.dropFirst(hashes))
            if rest.hasPrefix(" ") {
                let title: String = rest.trimmingCharacters(in: .whitespaces)
                return title.isEmpty ? nil : .heading(title)
            }
        }
        if body.hasPrefix("|") {
            return isTableRule(body) ? nil : .table(body)
        }
        if body.hasPrefix("- ") || body.hasPrefix("* ") || body == "-" || body == "*" {
            let text: String = String(body.dropFirst(1)).trimmingCharacters(in: .whitespaces)
            return text.isEmpty ? nil : .bullet(text, level: min(spaces / 2, 3))
        }
        return .text(body)
    }

    /// 節の中の見せる行（読み分けたあと）
    static func rows(_ section: PersonNoteSection) -> [PersonNoteLine] {
        var out: [PersonNoteLine] = []
        for l in section.lines {
            if let k = kind(l) { out.append(k) }
        }
        return out
    }

    // MARK: メモ

    /// 送る文（改行は \n にそろえ、前後の空白を除く）。空・500 字を超える・改行のほかの制御文字があれば nil
    static func memoText(_ text: String) -> String? {
        let unified: String = text.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
        let t: String = unified.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, t.unicodeScalars.count <= memoMax else { return nil }
        for scalar in t.unicodeScalars where isControl(scalar) && scalar != "\n" {
            return nil
        }
        return t
    }

    /// いまの長さ（前後の空白を除いて数える）
    static func memoCount(_ text: String) -> Int {
        text.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.count
    }

    /// id・名前として送れるか（1〜80 字・制御文字なし）
    static func isKey(_ text: String) -> Bool {
        guard !text.isEmpty, text.unicodeScalars.count <= keyMax else { return false }
        for scalar in text.unicodeScalars where isControl(scalar) {
            return false
        }
        return true
    }

    private struct MemoBody: Codable {
        let id: String
        let name: String
        let text: String
    }

    /// POST /people-pages/memo の中身。送れない形なら nil
    static func memoBody(id: String, name: String, text: String) -> Data? {
        guard let body = memoText(text) else { return nil }
        let pid: String = id.trimmingCharacters(in: .whitespacesAndNewlines)
        let pname: String = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard isKey(pid), isKey(pname) else { return nil }
        return try? JSONEncoder().encode(MemoBody(id: pid, name: pname, text: body))
    }
}

// MARK: - 画面: ノート

/// 人のページの「ノート」（ノートが届いているときだけ）
struct PersonNoteArea: View {
    let page: PersonPage

    var body: some View {
        if let note = page.note, !note.sections.isEmpty {
            let other: String? = (!note.name.isEmpty && PagesFeeds.nameKey(note.name) != PagesFeeds.nameKey(page.name)) ? note.name : nil
            Section {
                ForEach(Array(note.sections.enumerated()), id: \.offset) { _, section in
                    PersonNoteBlock(section: section)
                }
            } header: {
                LLHeader(title: "ノート", symbol: "note.text", trailing: other)
            } footer: {
                Text("人物ノートをそのまま写しています。「自動」の付いた箱は機械が書き直すところです（書き足すときは下の「メモを足す」から）。")
            }
        }
    }
}

/// ノートの 1 節（題と行。長い節は最初の 6 行だけ見せて「もっと見る」）
struct PersonNoteBlock: View {
    let section: PersonNoteSection
    @State private var open = false

    var body: some View {
        let rows: [PersonNoteLine] = PersonNoteRules.rows(section)
        let shown: [PersonNoteLine] = open ? rows : Array(rows.prefix(PersonNoteRules.collapsed))
        let rest: Int = rows.count - shown.count
        VStack(alignment: .leading, spacing: LL.Space.xs) {
            HStack(spacing: LL.Space.xs) {
                Text(verbatim: section.title)
                    .font(LL.TypeScale.section)
                    .foregroundStyle(LL.text)
                    .accessibilityAddTraits(.isHeader)
                if section.auto {
                    Text("自動")
                        .font(LL.TypeScale.tag)
                        .foregroundStyle(LL.dim)
                        .padding(.horizontal, LL.Space.xs)
                        .padding(.vertical, 1)
                        .background(LL.surface2, in: Capsule())
                        .accessibilityLabel("自動で書き直す箱")
                }
            }
            if rows.isEmpty {
                Text("（まだ何も書いてありません）").font(LL.TypeScale.note).foregroundStyle(LL.dim)
            }
            ForEach(Array(shown.enumerated()), id: \.offset) { _, row in
                PersonNoteLineView(line: row)
            }
            if rest > 0 {
                Button("もっと見る（あと \(rest) 行）") {
                    open = true
                    Tally.add("s55.note.more")
                }
                .font(LL.TypeScale.note)
                .buttonStyle(.borderless)
            } else if open && rows.count > PersonNoteRules.collapsed {
                Button("たたむ") { open = false }
                    .font(LL.TypeScale.note)
                    .buttonStyle(.borderless)
            }
        }
        .padding(.vertical, 2)
    }
}

struct PersonNoteLineView: View {
    let line: PersonNoteLine

    var body: some View {
        switch line {
        case .text(let text):
            Text(verbatim: text).font(.callout)
        case .bullet(let text, let level):
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                if level > 0 {
                    Text("・").foregroundStyle(LL.dim)
                }
                Text(verbatim: text).font(.callout)
            }
            .padding(.leading, CGFloat(level) * LL.Space.l)
        case .heading(let text):
            Text(verbatim: text)
                .font(.callout.weight(.bold))
                .foregroundStyle(LL.text)
                .padding(.top, 2)
        case .table(let text):
            Text(verbatim: text)
                .font(.caption.monospaced())
                .foregroundStyle(LL.text)
        }
    }
}

// MARK: - 画面: メモを足す

/// 「メモを足す」（家の PC が "personmemo" を出しているときだけ）
struct PersonMemoArea: View {
    @Environment(Pipeline.self) private var pipeline
    let page: PersonPage
    @State private var text = ""
    @State private var sending = false
    @State private var result: String?

    var body: some View {
        if pipeline.homePC.features.contains(PersonNoteRules.feature) {
            let count: Int = PersonNoteRules.memoCount(text)
            let ready: Bool = PersonNoteRules.memoText(text) != nil
            Section {
                TextField("この人について覚えておきたいこと", text: $text, axis: .vertical)
                    .lineLimit(3...8)
                HStack {
                    Text("\(count) / \(PersonNoteRules.memoMax)")
                        .font(LL.TypeScale.note)
                        .monospacedDigit()
                        .foregroundStyle(count > PersonNoteRules.memoMax ? LL.warn : LL.dim)
                    Spacer()
                    if sending {
                        ProgressView()
                    } else {
                        Button("送る") {
                            Task { await send() }
                        }
                        .buttonStyle(.borderless)
                        .disabled(!ready)
                    }
                }
                if let result {
                    Text(result).font(LL.TypeScale.note).foregroundStyle(LL.dim)
                }
            } header: {
                LLHeader(title: "メモを足す", symbol: "square.and.pencil")
            } footer: {
                Text("家の PC から母艦に届き、次の更新でこの人のノートに書き足されます（\(PersonNoteRules.memoMax) 字まで）。")
            }
        }
    }

    private func send() async {
        guard let body = PersonNoteRules.memoBody(id: page.id, name: page.name, text: text) else {
            result = "空か、\(PersonNoteRules.memoMax) 字を超えているか、使えない文字があります。"
            return
        }
        sending = true
        defer { sending = false }
        do {
            _ = try await pipeline.homePC.postJSONData(PersonNoteRules.memoPath, body: body, timeout: 15)
            text = ""
            result = PersonNoteRules.sentMessage
            Tally.add("s55.memo.sent")
        } catch {
            if let failure = error as? HomePC.Failure, case .server(let reason) = failure {
                result = "送れませんでした: " + reason + "（文はこのまま残しています）"
            } else {
                result = "送れませんでした: " + HomePC.describe(error) + "（文はこのまま残しています）"
            }
            Tally.add("s55.memo.fail")
        }
    }
}
