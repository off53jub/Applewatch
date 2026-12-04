import Foundation
import SwiftUI

/// s57（2026-12-05）: 場所のノート・案件のノートも、アプリのページと二重に持たない。正本は母艦のノート。
/// - 読む: GET /place-pages の各項目と、GET /threads の仕事の糸（案件のノートから来たもの）に省ける "note"
///   （人のページと同じ形 {"name","sections":[{"title","auto","lines"}]}）。確かめ方は PersonNoteRules.note をそのまま使う。
/// - 描く: 人のページの「ノート」と同じ描き方（PersonNoteBlock）を、場所のページ・話題の糸の下で使う。
///   母艦は、ページにだけあった機械の中身（そこでの会話・決まったこと・まだのこと）もノートの「自動」の箱に書いている。
/// 中身の文は記録（ログ）に書かない。

enum EntityNoteRules {
    static let personFooter = "人物ノートをそのまま写しています。「自動」の付いた箱は機械が書き直すところです（書き足すときは下の「メモを足す」から）。"
    static let placeFooter = "場所のノートをそのまま写しています。「自動」の付いた箱（立ち寄り・そこでの会話など）は機械が書き直すところです。"
    static let threadFooter = "案件のノートをそのまま写しています。「自動」の付いた箱（いまの記録・話題の糸など）は機械が書き直すところです。"

    /// 見出しの横に出す名前（ノートの名前がページの名前と違うときだけ）
    static func otherName(_ note: PersonNote, pageName: String) -> String? {
        if note.name.isEmpty { return nil }
        return PagesFeeds.nameKey(note.name) != PagesFeeds.nameKey(pageName) ? note.name : nil
    }

    /// 「ノート」の欄を出すか（節が 1 つ以上あるときだけ）
    static func shows(_ note: PersonNote?) -> Bool {
        guard let note else { return false }
        return !note.sections.isEmpty
    }
}

/// ページの下の「ノート」（人・場所・案件で共通。ノートが届いているときだけ）
struct EntityNoteArea: View {
    let note: PersonNote?
    let pageName: String
    let footer: String

    var body: some View {
        if let note, EntityNoteRules.shows(note) {
            Section {
                ForEach(Array(note.sections.enumerated()), id: \.offset) { _, section in
                    PersonNoteBlock(section: section)
                }
            } header: {
                LLHeader(title: "ノート", symbol: "note.text", trailing: EntityNoteRules.otherName(note, pageName: pageName))
            } footer: {
                Text(footer)
            }
        }
    }
}
