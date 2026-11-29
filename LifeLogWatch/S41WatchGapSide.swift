import Foundation

/// s41（2026-11-29）時計の抜けの原因を残す、時計の分（決まりは Shared/Audio/S41GapTrail.swift）。
/// - 書くのは出来事のとき（止まった・戻った・捨てた・休みが終わった）だけ。iPhone へは今の様子の便り（deliveryState）に相乗りする。
/// - 中身の音・文字は残さない（時刻ときっかけだけ）。
enum S41WatchGapSide {
    static let stopsKey = "s41.stops"
    static let dropsKey = "s41.drops"
    static let restsKey = "s41.rests"
    static let phasesKey = "s41.phases"
    private static let lock = NSLock()

    // MARK: 1 止まりと戻り

    static func loadStops() -> [S41GapTrail.Stop] {
        (UserDefaults.standard.array(forKey: stopsKey) as? [[String: Any]] ?? []).compactMap(S41GapTrail.Stop.init(dict:))
    }

    private static func saveStops(_ list: [S41GapTrail.Stop]) {
        UserDefaults.standard.set(list.map(\.dict), forKey: stopsKey)
    }

    /// 録音が止まった（きっかけつき）。まだ戻っていない止まりがあれば、最初のきっかけのまま
    static func stopped(_ cause: String, at time: Date = .now) {
        let now = time.timeIntervalSince1970
        lock.withLock {
            saveStops(S41GapTrail.adding(loadStops(), S41GapTrail.Stop(start: now, cause: cause), day: HolidayRules.dayKey(time)))
        }
    }

    /// 止まっていたあいだが後から分かった（アプリが終わっていた: 最後に動いていた時刻 → 起き直した時刻）
    static func stoppedBetween(_ start: Double, _ end: Double, cause: String) {
        lock.withLock {
            let day = S41GapTrail.dayKey(end)
            var list = loadStops().filter { S41GapTrail.dayKey($0.start) == day }
            list.append(S41GapTrail.Stop(start: start, end: max(start, end), cause: cause))
            if list.count > S41GapTrail.stopsMax { list.removeFirst(list.count - S41GapTrail.stopsMax) }
            saveStops(list)
        }
    }

    /// 目印（止まりではないが、抜けの近くにあれば手がかりになる: 裏に回った・ワークアウトの守りが切れた）
    static func mark(_ cause: String, at time: Date = .now) {
        let now = time.timeIntervalSince1970
        lock.withLock {
            saveStops(S41GapTrail.adding(loadStops(), S41GapTrail.Stop(start: now, end: now, cause: cause), day: HolidayRules.dayKey(time)))
        }
    }

    /// 録音がまた流れた（マイクが動き始めた）・本人が止めた
    static func resumed(at time: Date = .now, byUser: Bool = false) {
        lock.withLock {
            let list = loadStops()
            guard list.contains(where: { $0.end == nil }) else { return }
            saveStops(S41GapTrail.closing(list, end: time.timeIntervalSince1970, byUser: byUser))
        }
    }

    // MARK: 2 捨てた区間・静かで書かなかった区間

    private static func loadSpans(_ key: String) -> [S41GapTrail.Span] {
        (UserDefaults.standard.array(forKey: key) as? [[Any]] ?? []).compactMap(S41GapTrail.Span.init(array:))
    }

    private static func add(_ span: S41GapTrail.Span, to key: String, day: String) {
        lock.withLock {
            UserDefaults.standard.set(S41GapTrail.adding(loadSpans(key), span, day: day).map(\.array), forKey: key)
        }
    }

    /// 区切りを捨てた（ほぼ無音・声が無い）。start は区切りの名前の始まり
    static func dropped(start: Date?, end: Date = .now, kind: String) {
        let s = (start ?? end).timeIntervalSince1970
        add(S41GapTrail.Span(start: min(s, end.timeIntervalSince1970), end: end.timeIntervalSince1970, kind: kind),
            to: dropsKey, day: HolidayRules.dayKey(end))
    }

    /// 静かで書かなかったあいだが終わった（1 分以上だけ残す）
    static func rested(since: Date, until: Date = .now) {
        let s = since.timeIntervalSince1970, e = until.timeIntervalSince1970
        guard S41GapTrail.keepsRest(start: s, end: e) else { return }
        add(S41GapTrail.Span(start: s, end: e), to: restsKey, day: HolidayRules.dayKey(until))
    }

    // MARK: 4 アプリが前面に出た・裏に回った

    /// 画面の段階が変わった（WatchContentView の scenePhase から。出来事のときだけ書く）
    static func phaseChanged(_ phase: String, recording: Bool, dimmed: Bool?, guarding: Bool, at time: Date = .now) {
        let next = S41GapTrail.Phase(time: time.timeIntervalSince1970, phase: phase, recording: recording,
                                     dimmed: dimmed, guarding: guarding)
        lock.withLock {
            let list = (UserDefaults.standard.array(forKey: phasesKey) as? [[Any]] ?? []).compactMap(S41GapTrail.phase(array:))
            UserDefaults.standard.set(S41GapTrail.adding(list, next, day: HolidayRules.dayKey(time)).map(\.array), forKey: phasesKey)
        }
    }

    // MARK: iPhone への様子（WatchSender.deliveryState から。どれも省ける）

    /// unsentStarts: まだ送り終わっていない区切りの始まり（名前から）
    static func extraState(unsentStarts: [Date], now: Date = .now) -> [String: Any] {
        let day = HolidayRules.dayKey(now)
        var trail: [String: Any] = [:]
        let (stops, drops, rests) = lock.withLock {
            (loadStops(), loadSpans(dropsKey), loadSpans(restsKey))
        }
        let phases = lock.withLock {
            (UserDefaults.standard.array(forKey: phasesKey) as? [[Any]] ?? []).compactMap(S41GapTrail.phase(array:))
        }.filter { S41GapTrail.dayKey($0.time) == day }
        if !phases.isEmpty { trail["phases"] = phases.map(\.array) }
        let todayStops = stops.filter { S41GapTrail.dayKey($0.start) == day }
        if !todayStops.isEmpty { trail["stops"] = todayStops.map(\.dict) }
        let todayDrops = drops.filter { S41GapTrail.dayKey($0.start) == day }
        if !todayDrops.isEmpty { trail["drops"] = todayDrops.map(\.array) }
        let todayRests = rests.filter { S41GapTrail.dayKey($0.start) == day }
        if !todayRests.isEmpty { trail["rests"] = todayRests.map(\.array) }
        if !unsentStarts.isEmpty {
            // 区切りの長さは分からないので、始まりどうしが 2 分以内ならつなげる（45 秒・5 分の区切りの並びが 1 つの区間になる）
            let spans = unsentStarts.map { S41GapTrail.Span(start: $0.timeIntervalSince1970, end: $0.timeIntervalSince1970) }
            trail["unsent"] = S41GapTrail.merged(spans, gap: 6 * 60).map(\.array)
            trail["unsentN"] = unsentStarts.count
        }
        return trail.isEmpty ? [:] : [S41GapTrail.contextKey: trail]
    }
}
