import Foundation

// 「聞き間違いかも」の候補の期限と上限（2026-12-17。続きA）。
//
// 既定: 期限は 21 日（2026-12-18 本人の決定）・上限は 0（切。数は決まっていない）。
// どちらも 0（切）にすると今までどおり:
//   - 候補は、本人が直すか「合っている」にするまで開いたまま。
//   - 1 日のまとめの作り直し（Pipeline.resummarize）は、開いた候補の行がある日をすべて飛ばす。
// 日数（days）を入れると:
//   - 最後に見かけてから days 日たった候補を閉じる（状態 .expired。消さずに残し、片付けたものと同じく 30 日後の prune で消える）。
//     最後に見かけた＝見つけた時刻と、候補の行の時刻のうち新しい方（同じ言葉が別の会話でまた見つかると行が足されるため）。
//   - 作り直しを飛ばすのは、days 日より新しい候補の行がある日だけ（古い行が残っている日は、待たずに作り直す）。
// 上限（cap）を入れると:
//   - 開いた候補を、最後に見かけた新しい順に cap 個までにし、あふれた古い分を同じく .expired で閉じる。
// 期限で閉じるのは本人の判断ではないので、夜の読み直しへの返事（NightReviewRules.note）は送らず、誤変換の一覧にも足さない。

enum MisheardSettings {
    /// 最後に見かけてから閉じるまでの日数（0 で切。2026-12-18 本人の決定で既定 21）
    static let expireDaysKey = "misheard.expireDays"
    static let expireDaysDefault = 21
    /// 開いたままにする候補の数の上限（0 で切。案: 100・300・500・1000。数は決まっていないので切のまま）
    static let openCapKey = "misheard.openCap"
    static let openCapDefault = 0

    static var expireDays: Int {
        MisheardRules.clampDays(UserDefaults.standard.object(forKey: expireDaysKey) as? Int ?? expireDaysDefault)
    }

    static var openCap: Int {
        MisheardRules.clampCap(UserDefaults.standard.object(forKey: openCapKey) as? Int ?? openCapDefault)
    }
}

/// 期限と上限の決まり（通信しない・画面を持たない・テストする部分）
enum MisheardRules {
    /// 日数は 0（切）か 1〜90
    static func clampDays(_ n: Int) -> Int { n <= 0 ? 0 : min(n, 90) }
    /// 上限は 0（切）か 1〜10000
    static func clampCap(_ n: Int) -> Int { n <= 0 ? 0 : min(n, 10_000) }

    /// 最後に見かけた時刻（見つけた時刻と、候補の行の時刻のうち新しい方）
    static func lastSeen(_ s: MisheardBox.Suspect) -> Date {
        s.refs.map(\.time).reduce(s.found) { max($0, $1) }
    }

    /// 閉じる候補の id。days・cap が 0 なら、その決まりは使わない（両方 0 なら空＝今までどおり）
    static func toExpire(_ suspects: [MisheardBox.Suspect], now: Date, days: Int, cap: Int) -> Set<UUID> {
        let days = clampDays(days), cap = clampCap(cap)
        var out = Set<UUID>()
        var alive: [MisheardBox.Suspect] = []
        let limit = now.addingTimeInterval(-Double(days) * 86400)
        for s in suspects where s.state == .open {
            if days > 0 && lastSeen(s) < limit { out.insert(s.id) } else { alive.append(s) }
        }
        if cap > 0 && alive.count > cap {
            let sorted = alive.sorted {
                let a = lastSeen($0), b = lastSeen($1)
                if a != b { return a > b }
                if $0.found != $1.found { return $0.found > $1.found }
                return $0.id.uuidString < $1.id.uuidString
            }
            for s in sorted.dropFirst(cap) { out.insert(s.id) }
        }
        return out
    }

    /// 期限・上限を入れているときだけ、一覧の説明に足す一文（両方 0 なら空）
    static func expiryNote(days: Int, cap: Int) -> String {
        let days = clampDays(days), cap = clampCap(cap)
        var parts: [String] = []
        if days > 0 { parts.append("\(days)日見かけなかった言葉") }
        if cap > 0 { parts.append("\(cap)個を超えた古い言葉") }
        guard !parts.isEmpty else { return "" }
        return "\n" + parts.joined(separator: "と、") + "は、直さずに一覧から外します（記録は変えません）。"
    }

    /// まとめの作り直しで飛ばす日。days が 0 なら今までどおり、開いた候補の行がある日すべて
    static func skippingDays(_ open: [MisheardBox.Suspect], now: Date, days: Int) -> Set<String> {
        let days = clampDays(days)
        let live = open.filter { $0.state == .open }
        guard days > 0 else { return Set(live.flatMap { $0.refs.map(\.day) }) }
        let limit = now.addingTimeInterval(-Double(days) * 86400)
        return Set(live.flatMap { $0.refs.filter { $0.time >= limit }.map(\.day) })
    }
}
