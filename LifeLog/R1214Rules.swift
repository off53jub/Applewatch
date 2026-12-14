import Foundation

/// 2026-12-14 の外部レビューの直し（iPhone の分）。画面や通信から切り離した、小さな決まりだけを置く
/// （試験は LifeLogTests/R1214Tests.swift）。幅や点の数はどれも仮で、実際の記録で確かめていない。
enum R1214 {
    // MARK: - 1. 母艦の答えの found

    /// 家の PC が「見つからない」ときに返す文（pc/askmother.py の NOT_FOUND と同じ）
    static let mothershipNotFound = "母艦の記録（LINE・写真・予定・お金など）には、合うものが見つかりませんでした。"

    /// 母艦の答えが「見つかった」か。
    /// found が true / false ならそのまま。bool でない（null・オブジェクト・無い）ときは、
    /// 出典があるか、答えの本文が「見つからない」の決まり文でなければ「見つかった」と読む
    /// （直す前の PC は、出典の音声を探した結果で found を上書きしていた）
    static func mothershipFound(flag: Bool?, answer: String, sourceCount: Int) -> Bool {
        if let flag { return flag }
        if sourceCount > 0 { return true }
        let text = answer.trimmingCharacters(in: .whitespacesAndNewlines)
        return !text.isEmpty && text != mothershipNotFound
    }

    // MARK: - 2. PC の文字が届いている区切り

    /// PC から届いた行に、使える文字があるか（空・決まり文句だけなら無いとみなす）
    static func pcHasText(_ texts: [String]?) -> Bool {
        guard let texts else { return false }
        return texts.contains { text in
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            return !trimmed.isEmpty && !CloudTranscriber.isFiller(trimmed)
        }
    }

    /// 端末で何も聞き取れなかった区切りを、ここで「空」として終えるか。
    /// 前は「端末の文字が空で、声が 3 秒未満か測れない」なら、PC の文字が届いていても空で終えていた。
    /// PC の文字が届いていれば、声がほとんど無い（0.5 秒未満と測れた）区切りでないかぎり、先へ進んで PC の文字を使う。
    /// 寝ているあいだ・周りの声を外す判定は、このあとの今までの手順のまま
    static func endsAsQuiet(localEmpty: Bool, voiceSeconds: Double?, pcHasText: Bool) -> Bool {
        guard localEmpty else { return false }
        if (voiceSeconds ?? 0) >= 3 { return false }
        if pcHasText, (voiceSeconds ?? 1) >= 0.5 { return false }
        return true
    }

    // MARK: - 3. 直前の区切りの話題・人名

    /// 直前の区切りと少し重なっていても「直前」とみなす幅（秒・仮）。前は負の差（未来の録音）がどれだけでも通っていた
    static let overlapAllowance: TimeInterval = 5
    /// 覚えておく区切りの数（機器ごと）
    static let recentKeep = 8

    // MARK: - 4. PC の待ち

    /// この秒より長く PC の列で待っている区切りは、待たずにその場で頼む（前からの 20 分）
    static let jobTakeOverAfter: TimeInterval = 20 * 60
    /// 先頭の区切りが PC 待ちで止まったとき、後ろの区切りの答えを見に行く数（仮）
    static let laterPeekLimit = 3

    /// 先頭の区切りが PC 待ちで止まったとき、答えを見に行く後ろの区切り（並びの順・limit まで）。
    /// もう端末に答えを置いてあるもの・skip のもの（PC から先に入れた区切りなど）は見ない
    static func laterNames(after name: String, in ordered: [String], limit: Int = laterPeekLimit,
                           has: (String) -> Bool, skip: (String) -> Bool = { _ in false }) -> [String] {
        guard let at = ordered.firstIndex(of: name) else { return [] }
        var out: [String] = []
        for next in ordered[(at + 1)...] where out.count < limit {
            if next == name || has(next) || skip(next) || out.contains(next) { continue }
            out.append(next)
        }
        return out
    }

    // MARK: - 5. 声の候補の 1 位と 2 位の差

    /// 1 位と 2 位の点の差がこれより小さければ、「◯◯さんかも」を出さずに保留する（仮）
    static let voiceCandMargin = 0.05

    /// 1 位と 2 位が僅差か（決めた人が 1 位のときは僅差とみなさない）
    static func voiceCandTooClose(_ cands: [S68Cand], top: S68Cand) -> Bool {
        if top.decided == true { return false }
        var skipped = false
        var second: Double?
        for cand in cands {
            if !skipped, cand == top {
                skipped = true
                continue
            }
            if cand.id == top.id { continue }
            second = max(second ?? cand.score, cand.score)
        }
        guard let second else { return false }
        return top.score - second < voiceCandMargin
    }

    // MARK: - 6. 店の名前が「今いる」話か

    /// 名前の前後で見る文字数（そろえた文字で）
    static let shopCueBefore = 8
    static let shopCueAfter = 12

    /// 過去・未来・否定の言い方（ShopGuess.normalize でそろえて比べる）
    static let shopElsewhereCues: [String] = [
        // 過去
        "昨日", "おととい", "先週", "先月", "この前", "こないだ", "前に行った", "行った", "行ってた",
        // 未来
        "今度", "次は", "次回", "明日", "来週", "来月", "行こう", "行きたい", "行く予定",
        // 否定
        "行かない", "行ってない", "行ったことない", "閉まって",
    ]

    /// 会話（そろえた文字）で、その名前が出たところが全部「今いる話ではない」言い方の近くか。
    /// 名前が出ていなければ false。1 か所でもそうでない出方があれば false
    static func mentionIsElsewhere(said: String, key: String) -> Bool {
        guard !key.isEmpty, !said.isEmpty else { return false }
        let cues = shopElsewhereCues.map(ShopGuess.normalize).filter { !$0.isEmpty }
        var searchFrom = said.startIndex
        var seen = false
        while searchFrom < said.endIndex, let range = said.range(of: key, range: searchFrom..<said.endIndex) {
            seen = true
            let lower = said.index(range.lowerBound, offsetBy: -shopCueBefore, limitedBy: said.startIndex) ?? said.startIndex
            let upper = said.index(range.upperBound, offsetBy: shopCueAfter, limitedBy: said.endIndex) ?? said.endIndex
            let window = String(said[lower..<upper])
            if !cues.contains(where: { window.contains($0) }) { return false }
            searchFrom = range.upperBound
        }
        return seen
    }
}

/// 機器ごとの、最近の区切りの手がかり（直前の文・聞こえた人）。録音の時刻で「直前」を選ぶ（r1214 の 3）。
/// 前は最後に処理した 1 つだけを覚え、時刻の差が 90 秒（人は 600 秒）未満かだけを見ていたので、
/// 遅れて届いた昔の区切りに、あとの時刻の区切りの文や人名が渡っていた（差が負でも通っていた）
struct R1214Recent<Value> {
    struct Entry {
        let start: Date
        let end: Date
        let value: Value
    }

    private(set) var entries: [Entry] = []

    mutating func add(start: Date, end: Date, value: Value) {
        entries.removeAll { $0.start == start }
        entries.append(Entry(start: start, end: end, value: value))
        entries.sort { $0.end < $1.end }
        if entries.count > R1214.recentKeep { entries.removeFirst(entries.count - R1214.recentKeep) }
    }

    /// start に始まる区切りの直前の手がかり。録音がこの区切りより前に始まり、終わりが within 秒以内のもの
    /// （少しの重なりは overlap 秒まで）。いちばん近いものを返す。無ければ nil
    func before(_ start: Date, within: TimeInterval, overlap: TimeInterval = R1214.overlapAllowance) -> Value? {
        var best: Entry?
        for entry in entries where entry.start < start {
            let gap = start.timeIntervalSince(entry.end)
            guard gap >= -overlap, gap < within else { continue }
            if best.map({ entry.end > $0.end }) ?? true { best = entry }
        }
        return best?.value
    }
}
