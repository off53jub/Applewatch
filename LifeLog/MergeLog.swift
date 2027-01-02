import Foundation

/// 人をまとめたときの記録（まとめを元に戻すため）。people.json とは別のファイル（merges.json）に置く。
/// まとめる前の人の記録（名前・声）と、まとめた先の名前に書き換えた行の時刻を残す。
@MainActor
enum MergeLog {
    struct Record: Codable, Identifiable {
        var id = UUID()
        let date: Date
        /// まとめる前の人（名前・声ごと）
        let source: SpeakerLabeler.Person
        /// まとめる前の名前（「人物123」など）
        let sourceName: String
        let target: String
        let targetName: String
        /// まとめた先の名前に書き換えた行の時刻
        let lines: [Date]
        /// 自動でまとめたか（会話が終わったときのまとめ直し）
        var automatic: Bool? = nil
        var undone: Bool? = nil
    }

    private static let url = URL.applicationSupportDirectory.appendingPathComponent("merges.json")
    private static let limit = 500

    // 2027-01-02（s88）: 1 件足すたびに 500 件（3.6MB）を書き直していた。足した分は後ろの控えに 1 行だけ書き、50 件で本体に入れる
    static let tailName = "merges-add.jsonl"
    private static let tail = S88Tail<Record>(url: URL.applicationSupportDirectory.appendingPathComponent(tailName), limit: 50)

    static func all() -> [Record] { joined(base(), tail.rows()) }

    private static func base() -> [Record] {
        guard let data = try? Data(contentsOf: url),
              let list = try? JSONDecoder().decode([Record].self, from: data) else { return [] }
        return list
    }

    /// 本体と足した分をつなぐ（本体に入れたあと、控えを消す前に落ちたときの二重は id で除く。本体を残す＝「戻した」の印が本体にある）
    static func joined(_ base: [Record], _ added: [Record]) -> [Record] {
        guard !added.isEmpty else { return base }
        var seen = Set(base.map(\.id))
        return Array((base + added.filter { seen.insert($0.id).inserted }).suffix(limit))
    }

    private static func save(_ list: [Record]) {
        guard let data = try? JSONEncoder().encode(Array(list.suffix(limit))) else { return }
        guard (try? data.write(to: url, options: .atomic)) != nil else { return }
        tail.clear()
        WriteMeter.note("merges", data.count)  // 書き込みの多い所を測る（2026-11-22。s21 の 速5）
    }

    static func add(_ record: Record) {
        // 本体が無い（初めて）・控えが長くなった・控えに書けないときは、本体を書き直す
        guard FileManager.default.fileExists(atPath: url.path), tail.rows().count < tail.limit, tail.append([record]) else {
            save(joined(all(), [record]))
            return
        }
    }

    /// その人にまとめた記録のうち、まだ戻していないもの（新しい順）
    static func records(into target: String) -> [Record] {
        all().filter { $0.target == target && $0.undone != true }.reversed()
    }

    static func markUndone(_ id: UUID) {
        var list = all()
        guard let i = list.firstIndex(where: { $0.id == id }) else { return }
        list[i].undone = true
        save(list)
    }
}
