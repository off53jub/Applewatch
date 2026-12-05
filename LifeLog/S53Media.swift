import Foundation

/// s53（2026-12-04）: 家の PC の夜の Opus が見つけた、テレビ・動画・放送の声の行（GET /media-marks。features の "mediamarks"）。
/// - 今の夜の見分けが見逃した朝のテレビなどが、何十人もの「人物N」に割られていた（12/3 は 428 行・60 種。仮説: 人物N が増える一因）。
/// - アプリは、まだ印の無い・「自分」でも名前のある人でもない行（人物N・名前なし）だけを、今ある「放送の行にする」
///   （Pipeline.markMedia）で付ける。元の名前と番号は heardSpeaker / heardSpeakerID に残る＝戻せる。
/// - 一度見た印（付けた・付けられなかった・本人が戻した）は二度付けない。問いも知らせも出さない。
/// - 止めるのは家の PC の config.json の "s53_opus": false（受け口が {"available": false} を返す）。
struct S53Mark: Equatable {
    var id: String
    var day: String
    var time: Date
    var kind: String
}

enum S53MediaRules {
    static let feature = "mediamarks"
    /// 夜の見分けと同じ種類と「放送」
    /// s61（2026-12-05）: 家の PC が夜に見つけた、外出中に家の iPad が拾った行（pc/s61away.py。S61Away.swift）
    static let kinds: Set<String> = ["テレビ", "動画", "ラジオ・音楽", "放送", S61AwayRules.kind]
    static let itemLimit = 20000
    /// 覚えておく見た印の数
    static let rememberLimit = 30000
    static let selfID = "me"
    /// 読み直す間隔
    static let every: TimeInterval = 3 * 3600

    private struct Raw: Decodable {
        var id: String?
        var day: String?
        var line_time: String?
        var kind: String?
    }

    private struct RawFeed: Decodable {
        var available: Bool?
        var items: [LossyRow<Raw>]?
    }

    /// GET /media-marks の答え。読めない・{"available": false} なら nil
    static func decode(_ data: Data) -> [S53Mark]? {
        guard let raw = try? JSONDecoder().decode(RawFeed.self, from: data), raw.available == true else { return nil }
        var out: [S53Mark] = []
        var seen = Set<String>()
        for row in raw.items ?? [] {
            guard let x = row.value, let id = HomeFeeds.trimmed(x.id), id.count <= 80, seen.insert(id).inserted,
                  let day = HomeFeeds.trimmed(x.day), HomeFeeds.isDay(day),
                  let time = AppFeeds.parseTime(HomeFeeds.trimmed(x.line_time)),
                  let kind = HomeFeeds.trimmed(x.kind), kinds.contains(kind) else { continue }
            out.append(S53Mark(id: id, day: day, time: time, kind: kind))
            if out.count >= itemLimit { break }
        }
        return out
    }

    /// 印を付けてよい行: まだ印が無く・自分でも名前のある人でもない（人物N か 名前なし）
    static func markable(_ line: ConversationLog.Line) -> Bool {
        guard line.media == nil, line.speakerID != selfID else { return false }
        guard let name = line.speaker?.trimmingCharacters(in: .whitespaces), !name.isEmpty else { return true }
        return S29NRules.unnamedID(name) != nil
    }

    /// 行の時刻を 1 ミリ秒単位の数に（PC の記録はアプリが送った時刻そのまま）
    static func key(_ date: Date) -> Int64 {
        Int64((date.timeIntervalSince1970 * 1000).rounded())
    }

    /// 時刻が同じ行か（送るときにミリ秒で切っているので ±1 ミリ秒まで同じと見る）
    static func hits(_ times: Set<Int64>, _ date: Date) -> Bool {
        let k = key(date)
        return times.contains(k) || times.contains(k - 1) || times.contains(k + 1)
    }

    /// まだ見ていない印を、種類ごとの時刻の組に
    static func pending(_ marks: [S53Mark], seen: Set<String>) -> [String: Set<Int64>] {
        var out: [String: Set<Int64>] = [:]
        for m in marks where !seen.contains(m.id) {
            out[m.kind, default: []].insert(key(m.time))
        }
        return out
    }

    /// 覚える見た印（新しいものを後ろに・上限まで）
    static func remember(_ old: [String], adding ids: [String]) -> [String] {
        var known = Set(old)
        var out = old
        for id in ids where known.insert(id).inserted { out.append(id) }
        return Array(out.suffix(rememberLimit))
    }
}

@MainActor
enum S53MediaBook {
    private static let seenKey = "s53.media.seen"
    private static let fetchedKey = "s53.media.fetchedAt"
    private static var running = false

    /// 家の PC から読み、まだの印を付ける（every に 1 回まで）。読めなければ何もしない
    static func refresh(_ pipeline: Pipeline, force: Bool = false) async {
        let pc: HomePC = pipeline.homePC
        guard !running, pc.features.contains(S53MediaRules.feature) else { return }
        let last = UserDefaults.standard.object(forKey: fetchedKey) as? Date ?? .distantPast
        guard force || Date.now.timeIntervalSince(last) >= S53MediaRules.every else { return }
        running = true
        defer { running = false }
        guard let data = try? await pc.appFeed("media-marks", feature: S53MediaRules.feature),
              var marks = S53MediaRules.decode(data) else { return }
        // s61: 「iPad が拾った行に印」を切っていれば、その種類は見ない（見たことにもしない＝入れ直せば当たる）
        if !S61AwayBook.tagOn { marks.removeAll { $0.kind == S61AwayRules.kind } }
        UserDefaults.standard.set(Date.now, forKey: fetchedKey)
        let old = UserDefaults.standard.stringArray(forKey: seenKey) ?? []
        let todo = S53MediaRules.pending(marks, seen: Set(old))
        var count = 0
        for (kind, times) in todo.sorted(by: { $0.key < $1.key }) {
            // s61: 外出中の iPad の行は、自分・名前のある人の行にも付ける（本人はそこにいなかった。時計の行は付けない）
            let away = kind == S61AwayRules.kind
            let added = await pipeline.markMedia(kind) { line in
                (away ? S61AwayRules.markableFromPC(line) : S53MediaRules.markable(line)) && S53MediaRules.hits(times, line.time)
            }
            count += added
            if away && added > 0 { Tally.add("s61.tag.fromPC", added) }
        }
        UserDefaults.standard.set(S53MediaRules.remember(old, adding: marks.map(\.id)), forKey: seenKey)
        if count > 0 { Tally.add("s53.media.applied", count) }
    }
}
