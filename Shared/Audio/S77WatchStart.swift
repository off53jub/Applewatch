import Foundation

/// s77（2026-12-13）時計の録音を「始める」ところを、前の失敗から立ち直れるようにする（下書き・実機で未確認）。
///
/// 本人の訴え: たまに録音が切れて、そのあと再開しようとしても再開できず、再起動する羽目になる。
/// 家の PC に届いた記録（12/9・12/12）で確かめた事: 時計のアプリが裏で起こされた回は、そのあと本人がアプリを開いても
/// 録音が始まらなかった（3 回のアプリで 4 回開いて 0 回）。前で起こし直した回は、すぐ始まっていた（3 回で 3 回）。
/// 裏で起こされたときの 1 回目の「始める」が何かを残し、同じアプリの中の次の「始める」を通さなくしている、と見ている
/// （何が残るかは仮説: マイクを流す部品の使い回し・「始めている途中」の印が戻らない・音を使う許可が中途半端に残る）。
///
/// ここに置くのは、決まった入力から決まった出力だけの決まり（時計の分は LifeLogWatch/S77WatchStartSide.swift）。
/// - Flow: 「始めている途中」の印を券つきで持つ。印が戻らないままでも、時間がたてば次の頼みが取って代わる
/// - 試みの記録: 「始める」のたびに、道・結果・失敗の番号・前に出ていたかを残す
///   （時計の様子 `s77start` → 家の PC の様子 `watchStartTries`。直近 12 個。同じ失敗の繰り返しは 1 つにまとめる）
/// テストは LifeLogTests/S77Tests.swift。
enum S77WatchStart {
    /// 時計 → iPhone の様子の名前
    static let stateKey = "s77start"
    /// iPhone → 家の PC の様子（watchDetail）の名前
    static let detailKey = "watchStartTries"
    /// 残す数
    static let limit = 12

    /// 結果（どこまで進んだか）
    enum Outcome: String {
        /// 始められた
        case ok
        /// マイクが許可されていない
        case permission = "perm"
        /// 音を使う許可（オーディオセッション）を取れなかった
        case session
        /// マイクを流せなかった（部品・書く先のファイル）
        case engine
        /// 始めている途中のまま固まっていた（次の頼みが取って代わった）
        case stuck
    }

    /// 始めている途中の、いまの段
    enum Step: String {
        case permission = "perm"
        case notice
        case session
        case engine
    }

    /// 始めている途中のままこれだけたったら、固まったとみなして次の頼みを通す（秒。仮）。
    /// ふだんは数秒で終わる（12/5・12/9・12/13 の記録では 4〜16 秒）。本人がボタンを押したときは短く待つ
    static func stuckAfter(way: String) -> TimeInterval {
        way == "button" ? 6 : 20
    }

    /// 固まっていた前の試み
    struct Stuck: Equatable {
        let way: String
        let step: Step
        let seconds: TimeInterval
    }

    /// 「始めている途中」の印（WatchRecorder が 1 つ持つ）。
    /// 前は Bool が 1 つで、途中の待ちが戻らないと、ボタンを押しても・開いても黙って何もしないままになり得た
    struct Flow {
        private(set) var ticket = 0
        private(set) var since: Date?
        private(set) var step = Step.permission
        private(set) var way = ""

        /// 始めている途中か
        var isStarting: Bool { since != nil }

        /// 「始める」の頼みが来た。通すなら券を返す（録音中・始めている途中なら nil）。
        /// 前の試みが固まっていたら、それを stuck に入れて、新しい券で取って代わる
        mutating func begin(way: String, recording: Bool, now: Date,
                            stuckAfter: TimeInterval? = nil) -> (ticket: Int?, stuck: Stuck?) {
            guard !recording else { return (nil, nil) }
            var stuck: Stuck?
            if let began = since {
                let waited = now.timeIntervalSince(began)
                guard waited >= (stuckAfter ?? S77WatchStart.stuckAfter(way: way)) else { return (nil, nil) }
                stuck = Stuck(way: self.way, step: step, seconds: waited)
            }
            ticket += 1
            since = now
            step = .permission
            self.way = way
            return (ticket, stuck)
        }

        /// この券がいまの試みか（取って代わられた古い試みは、戻ってきても何も触らない）
        func isCurrent(_ ticket: Int) -> Bool {
            since != nil && ticket == self.ticket
        }

        /// 次の段へ進む。取って代わられていたら false（そこでやめる）
        mutating func advance(_ ticket: Int, to step: Step) -> Bool {
            guard isCurrent(ticket) else { return false }
            self.step = step
            return true
        }

        /// 試みが終わった（いまの券のときだけ、印を戻す）
        mutating func finish(_ ticket: Int) {
            guard ticket == self.ticket else { return }
            since = nil
        }
    }

    // MARK: - 試みの記録

    /// 1 回の試み。
    /// t 時刻(1970 からの秒)・w 道(launch 起動・open 開いた・button ボタン・shortcut・phone・cover・daily・other)・r 結果・
    /// k 固まっていた段・c と d 失敗の番号と種類・fg 画面(2 前に出ている・1 出かけ・0 裏)・up アプリが起きてからの秒・s かかった秒
    static func entry(time: Date, way: String, result: Outcome, step: Step? = nil, code: Int? = nil, domain: String? = nil,
                      front: Int, uptime: TimeInterval, seconds: TimeInterval) -> [String: Any] {
        var out: [String: Any] = [
            "t": Int(time.timeIntervalSince1970.rounded()),
            "w": String(way.prefix(12)),
            "r": result.rawValue,
            "fg": front,
            "up": Int(max(0, uptime).rounded()),
            "s": Int(max(0, seconds).rounded()),
        ]
        if let step { out["k"] = step.rawValue }
        if let code { out["c"] = code }
        if let domain { out["d"] = String(domain.prefix(40)) }
        return out
    }

    /// 同じ失敗か（道・結果・段・番号・種類・画面が同じ）
    static func same(_ a: [String: Any], _ b: [String: Any]) -> Bool {
        for key in ["w", "r", "k", "c", "d", "fg"] where text(a[key]) != text(b[key]) {
            return false
        }
        return true
    }

    private static func text(_ value: Any?) -> String {
        guard let value else { return "" }
        return "\(value)"
    }

    /// 試みを足して、古いものを捨てる。直前と同じ失敗なら増やさず、回数（x）と最後の時刻（e）だけ変える
    /// （開くたびに同じ失敗が並んで、前の記録を押し出さないように）。始められた回はまとめない
    static func adding(_ list: [[String: Any]], _ entry: [String: Any], limit: Int = limit) -> [[String: Any]] {
        var out = list.filter { $0["t"] != nil && $0["r"] != nil }
        let failed = (entry["r"] as? String) != Outcome.ok.rawValue
        if failed, var last = out.last, same(last, entry) {
            last["x"] = (last["x"] as? Int ?? 1) + 1
            if let time = entry["t"] { last["e"] = time }
            out[out.count - 1] = last
        } else {
            out.append(entry)
        }
        return Array(out.suffix(max(0, limit)))
    }

    /// iPhone が家の PC に渡す時計の様子（PCDiag の watchDetail）に、s77 の分を写す（無ければ足さない）
    static func phoneDetail(_ context: [String: Any]) -> [String: Any] {
        guard let tries = context[stateKey] as? [[String: Any]], !tries.isEmpty else { return [:] }
        return [detailKey: tries]
    }
}
