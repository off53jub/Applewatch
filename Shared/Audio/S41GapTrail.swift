import Foundation

/// s41（2026-11-29）時計の抜けの原因を、あとから時刻で結べるようにする記録（iPhone と時計の両方で使う。決まった入力から決まった出力だけ）。
///
/// 2026-11-11〜26 の聞き比べで、PLAUD は録れているのに時計の区切りが無い時間が 1,427 分あった。そのうち約 6 割は
/// 今の診断（数だけ）からは原因を分けられなかった（止まっていた・捨てた・届いていない・文字が 0、のどれか）。
/// そこで、時刻と数だけを残して家の PC の診断に載せる（会話の中身は入れない。知らせ・問いは足さない）。
/// 1. 録音の止まりと戻り: 止まった時刻・戻った時刻・きっかけ（今日の分。最大 50 件。古いものから捨てる）
/// 2. 捨てた区間（ほぼ無音・声が無い）と静かで書かなかった区間（1 分以上）、iPhone で文字が 0 だった区切り
/// 3. 届くまでの遅れ（iPhone が受け取った時刻 − 区切りの終わり。中央値・最大・10 分以上の件数）と、届いていない区切りの区間
/// - 時計は出来事のときだけ書き、送るのは今の様子の便り（applicationContext・起こすときの知らせ）に相乗りする（電池はほぼ 0）。
/// - 区間は近いもの（2 分以内）をつなげて [始まり, 終わり] にまとめる（数が多くても小さく済む）。
/// - 古い iPhone・家の PC は知らない鍵を読み飛ばす。
/// テストは LifeLogTests/S41WatchGapTrailTests.swift。docs/s41-watch-gap-trail.md。
enum S41GapTrail {
    // MARK: - 鍵

    /// 時計 → iPhone の様子（applicationContext・起こすときの知らせ）。中身は [String: Any]（stops・drops・rests・unsent・unsentN）
    static let contextKey = "s41"
    /// iPhone が家の PC に渡す時計の様子（PCDiag の watchDetail）での名前の頭（watchS41Stops・watchS41Drops・watchS41Rests・
    /// watchS41Unsent・watchS41UnsentN）
    static let watchDetailKey = "watchS41"
    /// iPhone の分（PCDiag の state）の名前の頭: 届くまでの遅れ（s41PhoneDelay）・文字が 0 だった区切り（s41PhoneEmpty・s41PhoneEmptyN）
    static let phoneStateKey = "s41Phone"

    // MARK: - しきい値（どれも仮）

    /// 止まりの記録の上限（今日）
    static let stopsMax = 50
    /// 区間の一覧の上限
    static let spansMax = 100
    /// これより短い「静かで書かなかった」は残さない
    static let restMin: TimeInterval = 60
    /// これより近い区間はつなげる
    static let joinGap: TimeInterval = 120
    /// これより遅れて届いたら「遅れた」に数える
    static let lateAfter: TimeInterval = 10 * 60

    // MARK: - 1 止まりと戻り

    /// 止まり 1 つ。e が無ければまだ戻っていない。c はきっかけ（下の Cause の rawValue。中断は "int:理由"・止まりかけは "stall:理由" も）
    struct Stop: Equatable, Sendable {
        var start: Double
        var end: Double?
        var cause: String
        /// 本人が止めたので閉じた
        var byUser = false

        var dict: [String: Any] {
            var out: [String: Any] = ["s": start, "c": cause]
            if let end { out["e"] = end }
            if byUser { out["u"] = true }
            return out
        }

        init(start: Double, end: Double? = nil, cause: String, byUser: Bool = false) {
            self.start = start
            self.end = end
            self.cause = cause
            self.byUser = byUser
        }

        init?(dict: [String: Any]) {
            guard let s = Self.number(dict["s"]), let c = dict["c"] as? String else { return nil }
            start = s
            end = Self.number(dict["e"])
            cause = c
            byUser = dict["u"] as? Bool == true
        }

        private static func number(_ value: Any?) -> Double? {
            (value as? Double) ?? (value as? NSNumber)?.doubleValue ?? (value as? Int).map(Double.init)
        }
    }

    /// きっかけ（分かる範囲で）
    enum Cause: String, CaseIterable, Sendable {
        /// 音声セッションの中断（アラーム・電話など。理由が分かれば "int:理由"）
        case interruption = "int"
        /// 音の経路が変わってマイクが止まった
        case route
        /// 音の仕組みが作り直された
        case mediaReset = "media"
        /// アプリが終わっていた（最後に動いていた時刻 → 起き直した時刻）
        case appExit = "exit"
        /// 止まりかけ（マイクの音が来ない・流し直せない。理由が分かれば "stall:理由"）
        case stall
        /// ワークアウトの守りが思いがけず切れた（止まりではなく目印。始まりと終わりが同じ）。
        /// 時計が裏に回ったこと（手首を下ろすたび）は数が多すぎるので残さない
        case guardEnded = "guard"
        case unknown
    }

    /// 止まりを 1 つ足す。今日（day）でないものは捨て、上限を超えたら古いものから捨てる。
    /// まだ戻っていない止まりがあれば、目印（始まり＝終わり）でない限り重ねない（最初のきっかけを残す）
    static func adding(_ list: [Stop], _ stop: Stop, day: String, calendar: Calendar = .current) -> [Stop] {
        var out = list.filter { dayKey($0.start, calendar: calendar) == day }
        let isMark = stop.end == stop.start
        if !isMark, out.contains(where: { $0.end == nil }) { return out }
        out.append(stop)
        if out.count > stopsMax { out.removeFirst(out.count - stopsMax) }
        return out
    }

    /// まだ戻っていない止まりを閉じる（録音がまた流れた・本人が止めた）
    static func closing(_ list: [Stop], end: Double, byUser: Bool = false) -> [Stop] {
        list.map { stop in
            guard stop.end == nil else { return stop }
            var closed = stop
            closed.end = max(stop.start, end)
            closed.byUser = byUser
            return closed
        }
    }

    /// 中断のきっかけの名前（理由が分かれば足す）
    static func interruptionCause(_ reason: String?) -> String {
        guard let reason, !reason.isEmpty else { return Cause.interruption.rawValue }
        return "\(Cause.interruption.rawValue):\(reason)"
    }

    static func stallCause(_ code: String?) -> String {
        guard let code, !code.isEmpty else { return Cause.stall.rawValue }
        return "\(Cause.stall.rawValue):\(code)"
    }

    // MARK: - 4 アプリが前面に出た・裏に回った（2026-11-29。s41 の 4）

    /// 本人の症状「録音中に竜頭で文字盤に戻したのに、次に見るとアプリが開いている」の原因（watchOS が録音中のアプリを前面に戻すのか、
    /// 何かが起こしているのか）を後で分けるため、画面の段階が変わった時刻を残す。今日の分で最大 100 件（古いものから捨てる）
    static let phasesMax = 100

    /// 段階の変化 1 つ。配列 [時刻, 段階, 録音中(1/0), 画面が暗いまま(1/0/-1＝分からない), 守り中(1/0)] で送る
    struct Phase: Equatable, Sendable {
        /// "a"＝前面（active）・"i"＝inactive・"b"＝裏（background）・"open"＝画面ができた（起動・作り直し）
        var time: Double
        var phase: String
        var recording: Bool
        /// 常時表示で暗いまま（手首を下ろしている）か。nil は分からない
        var dimmed: Bool?
        /// ワークアウト扱いで守っているか（守っているあいだは watchOS がアプリを前に戻すことがある。仮説）
        var guarding: Bool

        var array: [Any] {
            [time.rounded(), phase, recording ? 1 : 0, dimmed.map { $0 ? 1 : 0 } ?? -1, guarding ? 1 : 0]
        }
    }

    static func phaseCode(active: Bool, inactive: Bool) -> String { active ? "a" : inactive ? "i" : "b" }

    /// 1 つ足す（今日でないものは捨て、上限を超えたら古いものから）。すぐ前と段階が同じなら足さない
    static func adding(_ list: [Phase], _ next: Phase, day: String, calendar: Calendar = .current) -> [Phase] {
        var out = list.filter { dayKey($0.time, calendar: calendar) == day }
        if let last = out.last, last.phase == next.phase, next.phase != "open" { return out }
        out.append(next)
        if out.count > phasesMax { out.removeFirst(out.count - phasesMax) }
        return out
    }

    static func phase(array: [Any]) -> Phase? {
        guard array.count >= 5, let t = (array[0] as? Double) ?? (array[0] as? NSNumber)?.doubleValue,
              let p = array[1] as? String else { return nil }
        func int(_ v: Any) -> Int { (v as? Int) ?? (v as? NSNumber)?.intValue ?? -1 }
        let dim = int(array[3])
        return Phase(time: t, phase: p, recording: int(array[2]) == 1, dimmed: dim < 0 ? nil : dim == 1, guarding: int(array[4]) == 1)
    }

    // MARK: - 2・3 区間

    /// 区間 1 つ（[始まり, 終わり] か [始まり, 終わり, 名前]）
    struct Span: Equatable, Sendable {
        var start: Double
        var end: Double
        var kind: String?

        var array: [Any] {
            var out: [Any] = [start.rounded(), end.rounded()]
            if let kind { out.append(kind) }
            return out
        }

        init(start: Double, end: Double, kind: String? = nil) {
            self.start = start
            self.end = max(start, end)
            self.kind = kind
        }

        init?(array: [Any]) {
            guard array.count >= 2, let s = Self.number(array[0]), let e = Self.number(array[1]) else { return nil }
            self.init(start: s, end: e, kind: array.count >= 3 ? array[2] as? String : nil)
        }

        private static func number(_ value: Any) -> Double? {
            (value as? Double) ?? (value as? NSNumber)?.doubleValue ?? (value as? Int).map(Double.init)
        }
    }

    /// 区間をまとめる: 時刻で並べ、同じ名前で 2 分以内なら 1 つにつなげる。上限を超えたら古いものから捨てる
    static func merged(_ spans: [Span], gap: TimeInterval = joinGap, limit: Int = spansMax) -> [Span] {
        var out: [Span] = []
        for span in spans.sorted(by: { $0.start < $1.start }) {
            if let last = out.last, last.kind == span.kind, span.start - last.end <= gap {
                out[out.count - 1].end = max(last.end, span.end)
            } else {
                out.append(span)
            }
        }
        if out.count > limit { out.removeFirst(out.count - limit) }
        return out
    }

    /// 区間を 1 つ足す（今日でないものは捨てる）
    static func adding(_ spans: [Span], _ span: Span, day: String, calendar: Calendar = .current) -> [Span] {
        merged(spans.filter { dayKey($0.start, calendar: calendar) == day } + [span])
    }

    /// 「静かで書かなかった」を残すか（1 分以上）
    static func keepsRest(start: Double, end: Double) -> Bool { end - start >= restMin }

    /// 捨てた区切りの名前（ほぼ無音・声が無い）
    static let droppedSilent = "silent"
    static let droppedNoVoice = "novoice"

    // MARK: - 3 届くまでの遅れ（iPhone の帳簿から）

    struct Delay: Equatable, Sendable {
        var count: Int
        var median: Double
        var max: Double
        var late: Int

        var dict: [String: Any] { ["n": count, "med": median.rounded(), "max": max.rounded(), "late": late] }
    }

    /// 遅れ（秒）の並び → 中央値・最大・10 分以上の数。空なら nil。負の遅れ（時計の時計がずれている）は 0 にする
    static func delay(_ seconds: [Double]) -> Delay? {
        let values = seconds.map { Swift.max(0, $0) }.sorted()
        guard !values.isEmpty else { return nil }
        let mid = values.count / 2
        let median = values.count % 2 == 1 ? values[mid] : (values[mid - 1] + values[mid]) / 2
        return Delay(count: values.count, median: median, max: values.last ?? 0,
                     late: values.filter { $0 >= lateAfter }.count)
    }

    /// iPhone の帳簿の区切り（時計の分）1 つ分の時刻と行の数
    struct LedgerItem: Equatable, Sendable {
        var start: Date
        var end: Date?
        var received: Date?
        var transcribed: Date?
        var lines: Int?
    }

    /// iPhone の分（家の PC の state の s41Phone）: 今日の時計の区切りの「届くまでの遅れ」と「文字が 0 だった区切り」の区間。
    /// 遅れ＝ iPhone が受け取った時刻 − 区切りの終わり（終わりが分からなければ始まり）。無ければ空
    static func phoneState(_ items: [LedgerItem], day: String, calendar: Calendar = .current) -> [String: Any] {
        let today = items.filter { dayKey($0.start.timeIntervalSince1970, calendar: calendar) == day }
        var out: [String: Any] = [:]
        let delays = today.compactMap { item in item.received.map { $0.timeIntervalSince(item.end ?? item.start) } }
        if let d = delay(delays) { out["delay"] = d.dict }
        let empty = today.filter { $0.transcribed != nil && $0.lines == 0 }
            .map { Span(start: $0.start.timeIntervalSince1970, end: ($0.end ?? $0.start).timeIntervalSince1970) }
        if !empty.isEmpty {
            out["empty"] = merged(empty).map(\.array)
            out["emptyN"] = empty.count
        }
        return out
    }

    // MARK: - iPhone → 家の PC

    /// 時計の様子（applicationContext）の s41 を、家の PC への watchDetail に写す（無ければ足さない）。
    /// 家の PC は state の入れ子を 3 段までしか残さないので、1 段目に平らに置く（watchS41Stops・watchS41Drops…）
    static func phoneDetail(_ context: [String: Any]) -> [String: Any] {
        guard let trail = context[contextKey] as? [String: Any], !trail.isEmpty else { return [:] }
        return flattened(trail, prefix: watchDetailKey)
    }

    /// {"stops": …} → {"watchS41Stops": …}（名前の頭を大文字にしてつなげる）
    static func flattened(_ dict: [String: Any], prefix: String) -> [String: Any] {
        var out: [String: Any] = [:]
        for (key, value) in dict {
            out[prefix + key.prefix(1).uppercased() + key.dropFirst()] = value
        }
        return out
    }

    // MARK: - 日

    static func dayKey(_ seconds: Double, calendar: Calendar = .current) -> String {
        let date = Date(timeIntervalSince1970: seconds)
        let c = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }
}
