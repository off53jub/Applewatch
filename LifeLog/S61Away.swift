import Foundation
import UIKit

/// s61（2026-12-05）: 家に置いた iPad は、本人が出かけているあいだ録音を止める（しきい値と数は PR の本文）。
///
/// なぜ: 一人暮らしの家で iPad が 24 時間録っていると、本人が外にいるあいだもテレビ・物音のかけらを拾い、
/// それが同期で iPhone の記録に混ざって、見出しの場所が混ざったり人物N が増えたりする。
///
/// - 案 1（止める）: iPhone は、自分の「家にいる・出ている」（登録した「自宅」の見張りと、新しい位置）を
///   ドライブの「LifeLog/同期/外出の印（iPhone）.json」に 5 分ごとに書く（位置そのものは書かない）。
///   iPad はそれを 5 分ごとに読み、「出ている」が 10 分（仮）続いていれば、今ある「書くのを休む」（SilenceGate.held）で止める。
///   印が古い（40 分。仮）・無い・読めないときは録り続ける（家の会話を落とさないほうを選ぶ）。「家にいる」になったらすぐ戻す。
/// - 案 2（混ぜない）: iPhone は、iPad から届いた行のうち、iPhone の「出ていた」あいだの行を、
///   今ある「放送の行にする」（Pipeline.markMedia）で「家の iPad（外出中）」にする（元の名前は heardSpeaker に残る＝戻せる。音声は消さない）。
///   iPad の行かどうかは音声の名前で見る（iPad が上げた音声の一覧にあり、この端末の音声ではない・時計の音声ではない）。
/// - 案 3（前の分）: 家の PC が夜に、母艦の滞在から同じ行を探し、GET /media-marks で「家の iPad（外出中）」の印を渡す（pc/s61away.py）。
///   アプリは今ある S53MediaBook の道で付ける。
/// 問いも知らせも出さない。数は Tally の s61.*。しきい値はどれも仮。
struct S61Presence: Codable, Equatable {
    /// "home"（家にいる）・"away"（出ている）・"unknown"（自宅を登録していないなど）
    var state: String
    /// 書いた時刻（iPhone の時計）
    var at: Date
    /// いまの状態になった時刻
    var since: Date
    /// 書いた端末の同期の印（省ける）
    var device: String? = nil
    /// 形の版（省ける）
    var v: Int? = 1
}

enum S61AwayRules {
    /// 同期フォルダの印のファイル（DeviceSync の「種類-端末.json」の形にしない＝同期の読み込みは読み飛ばす）
    static let fileName = "外出の印（iPhone）.json"
    /// iPad: 外出中は録音を止める。iPhone: 外出の印を書く（初めはオン）
    static let onKey = "s61.awayPause"
    /// iPhone: iPad の外出中の行を「家の iPad（外出中）」にする（家の PC の前の分の印を当てるのも。初めはオン）
    static let tagKey = "s61.awayTag"
    /// 印をこれより古いとみなしたら録り続ける（仮 40 分。iPhone は 5 分ごとに書く）
    static let staleAfter: TimeInterval = 40 * 60
    /// 「出ている」がこれだけ続いてから止める（仮 10 分。コンビニに行くくらいでは止めない）
    static let settleAway: TimeInterval = 10 * 60
    /// 印の時刻がこれより先（未来）なら信じない（時計のずれ）
    static let futureSlack: TimeInterval = 10 * 60
    /// iPhone の新しい位置とみなす長さ（仮 20 分）と、確かな位置の精度（PlaceLog.unsureAccuracy と同じ 150 m）
    static let freshSample: TimeInterval = 20 * 60
    static let sureAccuracy: Double = 150
    /// 行に印を付けるのは、出てから lead のあと・戻る tail 前まで（仮 10 分・5 分。出がけ・帰りぎわの声は残す）
    static let tagLead: TimeInterval = 10 * 60
    static let tagTail: TimeInterval = 5 * 60
    /// 覚えておく出入りの長さ（30 日）と数
    static let historyDays = 30
    static let historyLimit = 400
    /// 印の種類（話した人の名前にもなる）
    static let kind = "家の iPad（外出中）"

    enum Reason: String, Equatable {
        case off, notPad, missing, stale, home, unknown, settling
    }

    enum Decision: Equatable {
        case record(Reason)
        case pause
        var pauses: Bool { self == .pause }
    }

    // MARK: - 案 1 iPad が止めるか

    /// iPad が録音を止めるか。止めるのは、新しい印が「出ている」で、settleAway 続いているときだけ
    static func decide(flag: S61Presence?, now: Date, isPad: Bool, on: Bool) -> Decision {
        guard on else { return .record(.off) }
        guard isPad else { return .record(.notPad) }
        guard let flag else { return .record(.missing) }
        let age = now.timeIntervalSince(flag.at)
        guard age <= staleAfter, age >= -futureSlack else { return .record(.stale) }
        switch flag.state {
        case "home": return .record(.home)
        case "away": break
        default: return .record(.unknown)
        }
        // since が書いた時刻より後なのはおかしいので、書いた時刻を使う
        let since = min(flag.since, flag.at)
        return now.timeIntervalSince(since) >= settleAway ? .pause : .record(.settling)
    }

    /// 印を読む（読めなければ nil）
    static func decode(_ data: Data) -> S61Presence? {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        guard let flag = try? decoder.decode(S61Presence.self, from: data),
              ["home", "away", "unknown"].contains(flag.state) else { return nil }
        return flag
    }

    static func encode(_ flag: S61Presence) -> Data? {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        return try? encoder.encode(flag)
    }

    // MARK: - iPhone の「家にいる・出ている」

    /// hasHome: 自宅を登録しているか。regionAway: 自宅の見張りの答え（出たら true）。regionAge: 見張りが最後に知らせてから何秒か。
    /// sample: いちばん新しい位置（そこが自宅か・何秒前か・精度 m）。見張りの知らせより新しく確かな位置があればそちらを使う
    static func phoneState(hasHome: Bool, regionAway: Bool, sampleIsHome: Bool?, sampleAge: TimeInterval?,
                           sampleAccuracy: Double?, regionAge: TimeInterval? = nil) -> String {
        guard hasHome else { return "unknown" }
        if let isHome = sampleIsHome, let age = sampleAge, age >= 0, age <= freshSample,
           let accuracy = sampleAccuracy, accuracy >= 0, accuracy <= sureAccuracy,
           regionAge.map({ age < $0 }) ?? true {
            return isHome ? "home" : "away"
        }
        return regionAway ? "away" : "home"
    }

    // MARK: - 出入りの覚え（iPhone）

    struct Change: Codable, Equatable {
        var at: Date
        var state: String
    }

    /// 出入りを足す（同じ状態が続くなら足さない）。古いもの・多すぎるものは捨てる
    static func adding(_ state: String, at: Date, to history: [Change], now: Date) -> [Change] {
        var list = history.sorted { $0.at < $1.at }
        if list.last?.state != state { list.append(Change(at: at, state: state)) }
        let cutoff = now.addingTimeInterval(-Double(historyDays) * 86400)
        // 区切りより前の最後の 1 つは残す（その時の状態が分かるように）
        if let keep = list.lastIndex(where: { $0.at < cutoff }), keep > 0 { list.removeFirst(keep) }
        return Array(list.suffix(historyLimit))
    }

    /// いまの状態になった時刻（覚えが無ければ nil）
    static func since(_ history: [Change]) -> Date? {
        guard let last = history.max(by: { $0.at < $1.at }) else { return nil }
        var start = last.at
        for c in history.sorted(by: { $0.at > $1.at }) {
            guard c.state == last.state else { break }
            start = c.at
        }
        return start
    }

    /// 「出ていた」あいだ（印を付ける幅。lead・tail を除いたもの）。続いている外出は now まで
    static func awayWindows(_ history: [Change], now: Date) -> [DateInterval] {
        let list = history.sorted { $0.at < $1.at }
        var out: [DateInterval] = []
        for (i, c) in list.enumerated() where c.state == "away" && (i == 0 || list[i - 1].state != "away") {
            let end = list[(i + 1)...].first { $0.state != "away" }?.at ?? now
            let from = c.at.addingTimeInterval(tagLead), to = end.addingTimeInterval(-tagTail)
            if to > from { out.append(DateInterval(start: from, end: to)) }
        }
        return out
    }

    // MARK: - 案 2 iPad の行か・印を付けるか

    /// 音声の名前から iPad の行か。isPeer: ほかの端末が上げた音声の一覧にあるか。isMine: この端末の音声か。
    /// 時計（-w）・取り込んだ音声（-i）は iPad の行ではない
    static func isPadLine(audio: String?, isPeer: (String) -> Bool, isMine: (String) -> Bool) -> Bool {
        guard let audio, !audio.isEmpty, !audio.hasSuffix("-w.m4a"), !audio.hasSuffix("-i.m4a") else { return false }
        return isPeer(audio) && !isMine(audio)
    }

    /// 印を付ける行か: まだ印が無く・出ていたあいだの・iPad の行
    static func shouldTag(_ line: ConversationLog.Line, windows: [DateInterval],
                          isPeer: (String) -> Bool, isMine: (String) -> Bool) -> Bool {
        guard line.media == nil, windows.contains(where: { $0.contains(line.time) }) else { return false }
        return isPadLine(audio: line.audio, isPeer: isPeer, isMine: isMine)
    }

    /// 家の PC の「家の iPad（外出中）」の印を当ててよい行（自分・名前のある人の行も付ける。本人はそこにいなかったので。時計の行は付けない）
    static func markableFromPC(_ line: ConversationLog.Line) -> Bool {
        guard line.media == nil else { return false }
        return !(line.audio?.hasSuffix("-w.m4a") ?? false)
    }

    /// 印を付けて見る日（今日と前の 2 日のうち、出ていたあいだに重なる日。yyyy-MM-dd・この端末の時刻）
    static func days(for windows: [DateInterval], now: Date, calendar: Calendar = .current) -> [String] {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.dateFormat = "yyyy-MM-dd"
        var out: [String] = []
        for k in 0..<3 {
            guard let day = calendar.date(byAdding: .day, value: -k, to: calendar.startOfDay(for: now)),
                  let next = calendar.date(byAdding: .day, value: 1, to: day) else { continue }
            if windows.contains(where: { $0.start < next && $0.end >= day }) { out.append(f.string(from: day)) }
        }
        return out
    }
}

// MARK: - 動き

@MainActor
enum S61AwayBook {
    static weak var pipeline: Pipeline?
    private static var timer: Timer?
    /// iPad: 最後に読めた印と、いまの答え
    private(set) static var flag: S61Presence?
    private(set) static var decision: S61AwayRules.Decision = .record(.missing)
    private static var running = false
    private static var lastPublish = Date.distantPast
    private static var lastTag = Date.distantPast
    private static var lastLookup = Date.distantPast

    private static let historyKey = "s61.history"
    private static let flagIDKey = "s61.flagFileID"
    private static let pausedKey = "s61.paused"
    /// 自宅の見張りが最後に知らせた時刻（それより古い位置は使わない）
    private static let regionAtKey = "s61.regionAt"
    /// iPhone が印を書く間隔・行に印を付ける間隔（ほかの端末から記録が届いたときは間隔を待たない）
    static let publishEvery: TimeInterval = 4.5 * 60
    static let tagEvery: TimeInterval = 30 * 60

    static var isOn: Bool { UserDefaults.standard.object(forKey: S61AwayRules.onKey) as? Bool ?? true }
    static var tagOn: Bool { UserDefaults.standard.object(forKey: S61AwayRules.tagKey) as? Bool ?? true }

    static func install(_ pipeline: Pipeline, live: Bool) {
        self.pipeline = pipeline
        S84Book.live = live
        guard live, timer == nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: 300, repeats: true) { _ in
            Task { @MainActor in await S61AwayBook.tick() }
        }
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(30))
            await S61AwayBook.tick()
        }
    }

    /// 5 分ごと（裏で録音しているあいだも動く）
    static func tick(now: Date = .now) async {
        guard let pipeline, !running, pipeline.email != nil else { return }
        running = true
        defer { running = false }
        if S22Device.isPad {
            await readFlag(pipeline, now: now)
            pipeline.updateHold()
            await S84Book.padTick(pipeline, now: now, everyFive: true)  // 録れているかの印（2026-12-27。s84）
            // 止めているあいだは、5 分の見回りのあいだにもう 1 回読む（帰ってから戻るまでを短くする）
            if decision.pauses {
                Tally.add("s61.pad.paused5m")  // 5 分ごとの数＝止めていた長さの目安（家の PC が日ごとに見られる）
                Task { @MainActor in
                    try? await Task.sleep(for: .seconds(150))
                    guard !S61AwayBook.running, S61AwayBook.decision.pauses, let pipeline = S61AwayBook.pipeline else { return }
                    S61AwayBook.running = true
                    defer { S61AwayBook.running = false }
                    await S61AwayBook.readFlag(pipeline, now: .now)
                    pipeline.updateHold()
                }
            }
        } else {
            await publish(pipeline, now: now)
            await tag(pipeline, now: now)
            await S84Book.phoneTick(pipeline, now: now)  // 家の iPad が録れていれば時計を休ませる（2026-12-27。s84）
        }
    }

    // MARK: 案 1 iPad

    /// iPad が止めるか（Pipeline.updateHold から。iPad のときだけ true になりうる）
    static func holding(now: Date = .now) -> Bool {
        let next = S61AwayRules.decide(flag: flag, now: now, isPad: S22Device.isPad, on: isOn)
        if next != decision {
            let was = decision.pauses
            decision = next
            if next.pauses != was, S22Device.isPad {
                Tally.add(next.pauses ? "s61.pad.pause" : "s61.pad.resume")
                if case .record(let reason) = next { Tally.add("s61.pad.resume." + reason.rawValue) }
            }
            UserDefaults.standard.set(next.pauses, forKey: pausedKey)
        }
        return next.pauses
    }

    /// iPad: iPhone の印が「出ている」か（家の PC に送るのを休む。S84）
    static var padIsAway: Bool { S22Device.isPad && flag?.state == "away" }

    /// 画面に出す一言（iPad で止めているときだけ）
    static func statusLine() -> String? {
        guard S22Device.isPad, decision.pauses else { return nil }
        return "外出中なので止めています（家に戻れば自動で戻ります）"
    }

    /// 設定の画面に出す、いまの様子
    static func detailText(now: Date = .now) -> String {
        guard S22Device.isPad else {
            if !isOn { return "切っています" }
            let state = (history().last?.state).map(stateName) ?? "まだ書いていません"
            return "いま: " + state
        }
        switch decision {
        case .pause: return "外出中なので止めています"
        case .record(let reason):
            switch reason {
            case .off: return "切っています（いつも録ります）"
            case .notPad: return "iPad ではありません"
            case .missing: return "iPhone の印がまだ無いので、録っています"
            case .stale: return "iPhone の印が古いので、録っています"
            case .home: return "家にいるので、録っています"
            case .unknown: return "iPhone が自宅を知らないので、録っています"
            case .settling: return "出かけたばかりなので、まだ録っています"
            }
        }
    }

    private static func stateName(_ state: String) -> String {
        switch state {
        case "home": "家にいる"
        case "away": "出ている"
        default: "分からない（自宅の登録が要ります）"
        }
    }

    private static func readFlag(_ pipeline: Pipeline, now: Date) async {
        guard isOn else {
            flag = nil
            return
        }
        let defaults = UserDefaults.standard
        var id = defaults.string(forKey: flagIDKey)
        if id == nil, now.timeIntervalSince(lastLookup) >= 15 * 60 {
            lastLookup = now
            id = await pipeline.sync.awayFlagID(named: S61AwayRules.fileName)
            if let id { defaults.set(id, forKey: flagIDKey) }
        }
        guard let id else {
            Tally.add("s61.pad.flag.none")
            return
        }
        switch await pipeline.sync.readAwayFlag(id: id) {
        case .some(let data):
            if let got = S61AwayRules.decode(data) {
                flag = got
                Tally.add("s61.pad.flag.read")
                // 古い印なら、同じ名前の新しいファイルができていないか、次に名前で探し直す（15 分に 1 回まで）
                if now.timeIntervalSince(got.at) > S61AwayRules.staleAfter { defaults.removeObject(forKey: flagIDKey) }
            } else {
                Tally.add("s61.pad.flag.bad")
            }
        case .none:
            // 読めなかった（消された・通信できない）。次は名前で探し直す。前に読めた印は時間がたてば古くなって録り続ける
            defaults.removeObject(forKey: flagIDKey)
            Tally.add("s61.pad.flag.fail")
        }
    }

    // MARK: iPhone

    static func history() -> [S61AwayRules.Change] {
        guard let data = UserDefaults.standard.data(forKey: historyKey),
              let list = try? JSONDecoder().decode([S61AwayRules.Change].self, from: data) else { return [] }
        return list
    }

    private static func saveHistory(_ list: [S61AwayRules.Change]) {
        if let data = try? JSONEncoder().encode(list) { UserDefaults.standard.set(data, forKey: historyKey) }
    }

    /// 自宅の見張りで出た・戻ったとき（Holiday.swift の leftHome・arrivedHome から）。すぐ印を書き直す
    static func regionChanged(at date: Date = .now) {
        guard !S22Device.isPad else { return }
        UserDefaults.standard.set(date, forKey: regionAtKey)
        guard let pipeline else { return }
        S84Book.recheck(pipeline)  // 出たら時計の休みをすぐ終える（2026-12-27。s84）
        Task { @MainActor in
            S61AwayBook.lastPublish = .distantPast
            await S61AwayBook.publish(pipeline, now: .now, eventAt: date)
        }
    }

    /// iPhone のいまの状態（自宅の見張り＋新しい位置）
    static func currentState(_ pipeline: Pipeline, now: Date) -> String {
        let places = pipeline.places
        let hasHome = places.places.contains { $0.isWork != true && ($0.name.contains("自宅") || $0.name == "家" || $0.name == "うち") }
        let latest = places.latestSample()
        let isHome: Bool? = latest.map {
            places.placeKind(latitude: $0.latitude, longitude: $0.longitude, accuracy: $0.accuracy) == "home"
        }
        let regionAt = UserDefaults.standard.object(forKey: regionAtKey) as? Date
        return S61AwayRules.phoneState(hasHome: hasHome, regionAway: UserDefaults.standard.bool(forKey: HolidaySettings.awayKey),
                                       sampleIsHome: isHome, sampleAge: latest.map { now.timeIntervalSince($0.time) },
                                       sampleAccuracy: latest?.accuracy, regionAge: regionAt.map { now.timeIntervalSince($0) })
    }

    private static func publish(_ pipeline: Pipeline, now: Date, eventAt: Date? = nil) async {
        guard isOn else { return }
        let state = currentState(pipeline, now: now)
        var list = history()
        let changed = list.last?.state != state
        // 出た・戻った時刻は、見張りが知らせた時刻（分かれば）
        list = S61AwayRules.adding(state, at: changed ? min(eventAt ?? now, now) : now, to: list, now: now)
        saveHistory(list)
        if changed { Tally.add("s61.phone." + state) }
        guard changed || now.timeIntervalSince(lastPublish) >= publishEvery else { return }
        let flag = S61Presence(state: state, at: now, since: S61AwayRules.since(list) ?? now, device: pipeline.sync.deviceID)
        guard let data = S61AwayRules.encode(flag) else { return }
        if await pipeline.sync.writeAwayFlag(data, name: S61AwayRules.fileName) {
            lastPublish = now
            Tally.add("s61.phone.publish")
        } else {
            Tally.add("s61.phone.publish.fail")
        }
    }

    // MARK: 案 2 iPhone で iPad の外出中の行に印

    /// ほかの端末から記録が届いたとき（DeviceSync の recordsChanged から）
    static func recordsArrived() {
        guard !S22Device.isPad, let pipeline else { return }
        Task { @MainActor in
            S61AwayBook.lastTag = .distantPast
            await S61AwayBook.tag(pipeline, now: .now)
        }
    }

    private static func tag(_ pipeline: Pipeline, now: Date) async {
        guard tagOn, now.timeIntervalSince(lastTag) >= tagEvery else { return }
        lastTag = now
        let windows = S61AwayRules.awayWindows(history(), now: now)
        let days = S61AwayRules.days(for: windows, now: now)
        guard !windows.isEmpty, !days.isEmpty else { return }
        let archive = pipeline.archive
        let count = await pipeline.markMedia(S61AwayRules.kind, only: days) { line in
            S61AwayRules.shouldTag(line, windows: windows, isPeer: { archive.isPeerAudio($0) },
                                   isMine: { archive.isOwnAudio($0) })
        }
        if count > 0 { Tally.add("s61.tag.lines", count) }
    }
}
