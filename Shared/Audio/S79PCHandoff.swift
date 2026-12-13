import Foundation

/// s79（2026-12-13。追記 33 の PC・受け渡しの分。docs/s79-pc.md）: 時計・iPhone と家の PC のあいだの決まり（どれも純粋な関数）。
///
/// - 33-20: PC が満杯（503）のとき「何秒後に来て」（retry_after）を返す。それまで /jobs に送らない。
/// - 33-21: 時計のまとめ送りを小分けにする・PC がもう持っている音は送らない（GET /w/have・/jobs-have）。
/// - 33-13: 時計が溜めている間も、30 分に 1 回だけ「生きている」を PC へ（GET /w/alive・/watch-alive）。
/// - 33-24: 時計が充電中に録った区切りの印（wcharge=1）。
/// - 33-27: PC の列の残りと終わる見込み（GET /hello の queue）を 1 行に。
///
/// 止め方は家の PC の config.json（"queue_retry_after": false・"jobs_have": false・"watch_alive": false・"watch_batch": 0）。
/// 時計は「生きている」の答えで、小分けの数と「持っている？」を聞くかを受け取る（時計に設定の画面は足していない）。
/// 数はどれも仮。
enum S79PCHandoff {
    // MARK: - 33-20: 満杯のとき

    /// 待つ上限と下限（秒。仮）。PC の答えがこれより長くても上限まで
    static let retryCap: TimeInterval = 600
    static let retryMin: TimeInterval = 30
    /// iPhone が覚える「ここまで送らない」（1970 からの秒）
    static let fullUntilKey = "s79.pcFullUntil"

    /// 503 の答えから「何秒後に来て」を読む（体の retry_after を先に、無ければ Retry-After の見出し。無い・変な値は nil）
    static func retryAfter(header: String?, body: Data?) -> TimeInterval? {
        if let body, let object = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
           let value = number(object["retry_after"]) {
            return clamp(value)
        }
        if let header, let value = Double(header.trimmingCharacters(in: .whitespaces)) { return clamp(value) }
        return nil
    }

    /// JSON の数（true・false は数にしない。NSNumber は 0・1 を Bool としても読めてしまうので、型で見分ける）
    static func number(_ any: Any?) -> Double? {
        guard let value = any as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID() else { return nil }
        return value.doubleValue
    }

    private static func clamp(_ seconds: Double) -> TimeInterval? {
        guard seconds.isFinite, seconds > 0 else { return nil }
        return min(retryCap, max(retryMin, seconds))
    }

    /// 満杯と言われたあと、いつまで送らないか（答えが無い 503 は nil ＝ 今までどおり）
    static func fullUntil(status: Int, header: String?, body: Data?, now: Date) -> Date? {
        guard status == 503, let wait = retryAfter(header: header, body: body) else { return nil }
        return now.addingTimeInterval(wait)
    }

    /// いま「満杯なので送らない」あいだか（until は 1970 からの秒。0 や過去なら送る。先すぎる値は壊れているとみなして送る）
    static func holding(until: Double, now: Date) -> Bool {
        let left = until - now.timeIntervalSince1970
        return left > 0 && left <= retryCap + 60
    }

    // MARK: - 33-21: 小分け・もう持っている音

    /// 時計が一度に受け渡しの列へ入れておく数（仮）。0 なら小分けにしない（今までどおり全部）
    static let window = 30
    static let windowKey = "s79.window"
    /// 1 回に聞く名前の数（PC は 50 個まで）と、聞く間隔（秒。仮）
    static let haveBatch = 40
    static let haveGap: TimeInterval = 10 * 60
    /// これより少なければ聞かない（1 つ 2 つなら、そのまま送るほうが早い）
    static let haveMin = 3
    static let haveOnKey = "s79.haveOn"
    static let haveAskedKey = "s79.haveAsked"
    static let haveCountsKey = "s79.haveCounts"

    /// まとめて送るとき、あと何個まで列に入れてよいか（window が 0 以下なら制限なし）
    static func room(window: Int, outstanding: Int, sending: Int) -> Int {
        guard window > 0 else { return Int.max }
        return max(0, window - max(0, outstanding) - max(0, sending))
    }

    /// 受け渡しが 1 つ終わったとき、小分けの続きを列に入れるか（列が半分まで減ったら。小分けにしないなら入れ直さない）
    static func refillDue(window: Int, outstanding: Int) -> Bool {
        window > 0 && outstanding <= window / 2
    }

    /// いま PC に「もう持っている？」と聞くか
    static func haveDue(on: Bool, count: Int, lastAsked: Double, now: Date) -> Bool {
        on && count >= haveMin && now.timeIntervalSince1970 - lastAsked >= haveGap
    }

    /// 聞く名前（古い順に haveBatch 個まで。名前は時刻なので、並べれば古い順）
    static func haveNames(_ names: [String]) -> [String] {
        Array(Set(names).sorted().prefix(haveBatch))
    }

    /// 聞く先（外の道は /w/have、家の中は /jobs-have）
    static func haveURL(base: URL, isPublic: Bool, names: [String]) -> URL? {
        let path = isPublic ? base.appendingPathComponent("w").appendingPathComponent("have") : base.appendingPathComponent("jobs-have")
        var components = URLComponents(url: path, resolvingAgainstBaseURL: false)
        components?.queryItems = [URLQueryItem(name: "names", value: names.joined(separator: ","))]
        return components?.url
    }

    /// 答え {"have": [名前…]} から、聞いた名前のうち PC が持っているもの（聞いていない名前は捨てる）
    static func parseHave(_ body: Data?, asked: [String]) -> Set<String> {
        guard let body, let object = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
              let list = object["have"] as? [Any] else { return [] }
        return Set(list.compactMap { $0 as? String }).intersection(asked)
    }

    /// 日ごとの数に足す（今日だけ残す）
    static func addingCount(_ counts: [String: Int], day: String, by: Int) -> [String: Int] {
        [day: (counts[day] ?? 0) + by]
    }

    // MARK: - 33-13: 時計の「生きている」

    /// 送る間隔（秒。仮）。見回りは区切るたび（約 5 分）なので、25 分たっていたら送る（30 分を超えないように）
    static let aliveEvery: TimeInterval = 1800
    static let aliveSlack: TimeInterval = 300
    static let aliveSentKey = "s79.aliveSent"
    static let aliveStateKey = "s79.aliveRec"
    /// PC が「見張っていない」と答えたら、この時間は送らない（秒。仮）
    static let aliveOffFor: TimeInterval = 6 * 3600
    static let aliveOffUntilKey = "s79.aliveOffUntil"

    /// いま「生きている」を送るか。録音しているつもり（wanted）のあいだは aliveEvery ごと。
    /// 止めたときは、すぐ 1 回（止めたことを PC に伝えて、見張りをやめてもらう）。始めたときも 1 回（届かないあいだは 1 分に 1 回まで）。
    /// lastWanted は、最後に PC へ届いた「つもり」（まだ届いたことが無ければ nil）
    static func aliveDue(wanted: Bool, lastWanted: Bool?, lastSent: Double, offUntil: Double, now: Date) -> Bool {
        let t = now.timeIntervalSince1970
        if t < offUntil { return false }
        if let lastWanted, lastWanted != wanted { return !wanted || t - lastSent >= 60 }
        guard wanted else { return false }
        return t - lastSent >= aliveEvery - aliveSlack
    }

    /// 送る先（外の道は /w/alive、家の中は /watch-alive）
    static func aliveURL(base: URL, isPublic: Bool, wanted: Bool, holding: Bool, unsent: Int, battery: Double?) -> URL? {
        let path = isPublic ? base.appendingPathComponent("w").appendingPathComponent("alive") : base.appendingPathComponent("watch-alive")
        var items = [URLQueryItem(name: "rec", value: wanted ? "1" : "0"), URLQueryItem(name: "hold", value: holding ? "1" : "0"),
                     URLQueryItem(name: "unsent", value: String(max(0, unsent))),
                     URLQueryItem(name: "every", value: String(Int(aliveEvery)))]
        if let battery, battery >= 0 { items.append(URLQueryItem(name: "bat", value: String(Int((min(1, battery) * 100).rounded())))) }
        var components = URLComponents(url: path, resolvingAgainstBaseURL: false)
        components?.queryItems = items
        return components?.url
    }

    /// 「生きている」の答え。PC の設定で止められるものを一緒に受け取る（無い項目は今のまま）
    struct AliveReply: Equatable, Sendable {
        var watching: Bool?
        var window: Int?
        var have: Bool?
    }

    static func parseAlive(_ body: Data?) -> AliveReply {
        guard let body, let object = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else { return AliveReply() }
        var window: Int?
        if let value = number(object["batch"]), value >= 0, value <= 1000 { window = Int(value) }
        return AliveReply(watching: object["watching"] as? Bool, window: window, have: object["have"] as? Bool)
    }

    // MARK: - 33-24: 時計が充電中に録った区切り

    /// POST /jobs の query と、iPhone への受け渡しに添える印
    static let chargeKey = "wcharge"
    static let chargeNamesKey = "s79.chargeNames"
    static let chargeKeep: TimeInterval = 2 * 86400

    /// 充電中に区切った区切りを覚える（名前 → 時刻。2 日で忘れる）
    static func addingCharge(_ list: [String: Double], name: String, now: Date) -> [String: Double] {
        let t = now.timeIntervalSince1970
        var out = list.filter { t - $0.value < chargeKeep }
        out[name] = t
        return out
    }

    // MARK: - 33-27: PC の列の残りと終わる見込み

    static let queueKey = "s79.pcQueue"
    static let queueAtKey = "s79.pcQueueAt"
    /// これより古い答えは画面に出さない（秒。仮）
    static let queueFresh: TimeInterval = 3600

    struct Queue: Codable, Equatable, Sendable {
        var queued: Int
        var per_hour: Int?
        var eta_minutes: Int?
    }

    /// 「待ち 427 個・約 3 時間 34 分（1 時間に約 120 個）」。待ちが無ければ「待ちなし」
    static func queueText(_ queue: Queue) -> String {
        guard queue.queued > 0 else { return "待ちなし" }
        var text = "待ち \(queue.queued) 個"
        if let minutes = queue.eta_minutes, minutes > 0 {
            let hours = minutes / 60
            text += hours > 0 ? "・約 \(hours) 時間 \(minutes % 60) 分" : "・約 \(minutes) 分"
        } else {
            text += "・見込みはまだ分かりません"
        }
        if let rate = queue.per_hour, rate > 0 { text += "（1 時間に約 \(rate) 個）" }
        return text
    }

    /// 画面に出す 1 行（古い答え・無いときは nil）
    static func queueLine(stored: Data?, at: Double, now: Date) -> String? {
        let age = now.timeIntervalSince1970 - at
        guard let stored, at > 0, age >= -60, age <= queueFresh,
              let queue = try? JSONDecoder().decode(Queue.self, from: stored) else { return nil }
        let minutes = max(0, Int(age / 60))
        return queueText(queue) + (minutes >= 5 ? "・\(minutes) 分前" : "")
    }
}
