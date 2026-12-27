import Foundation
import Security
import SwiftUI

/// s84（2026-12-27）: 本人の頼み「家に帰ったら iPad の録音がオン・時計がオフ、出たら逆」「iPad の声も PC に届くように」。
///
/// - iPad: 録れているかを「LifeLog/同期/家の録音の印（iPad）.json」に 5 分ごとに書く（s61 の外出の印の逆向き。中身は時刻と印だけ）。
///   LifeLog を開いたら録音を始める（iOS は裏からの録音の始めを断ることがあるため）。
/// - iPhone: 家にいて、iPad の印が新しく「録れている」あいだだけ、時計に「この時刻まで休む」を送る（S84HomeRest）。
///   初めはオフ＝休ませずに数だけ数える（s84.would5m）。iPad と時計の文字の正確さを数日比べてからオンにする。
/// - iPad → 家の PC: 家の Wi-Fi の中の住所に直接送る（iPad に Tailscale は要らない）。使うのは音と記録を送る口だけ。
///   Claude・索引・様子・滞在などは今までどおり iPhone だけが送る（料金・知らせ・同じ物の二重を増やさない）。
/// しきい値はどれも仮。docs/s84-home-ipad.md
struct S84PadFlag: Codable, Equatable {
    /// 録れているか（録音中で、休んでいない・止められていない）
    var recording: Bool
    /// 書いた時刻
    var at: Date
    /// いまの状態になった時刻
    var since: Date
    var device: String? = nil
    var v: Int? = 1
}

enum S84Rules {
    /// 印のファイル（「種類-端末.json」の形にしない＝同期の読み込みは読み飛ばす）
    static let fileName = "家の録音の印（iPad）.json"
    /// iPhone: 家では時計を休ませる（初めはオフ＝数えるだけ）
    static let restKey = "s84.watchRest"
    /// iPad: 開いたら録音を始める（初めはオン。「読むだけ」のときは始めない）
    static let openStartKey = "s84.padOpenStart"
    /// iPad の印がこれより古ければ信じない（iPad は 5 分ごとに書く。仮）
    static let freshFor: TimeInterval = 12 * 60
    /// iPad が続けてこれだけ録れてから時計を休ませる（仮）
    static let settle: TimeInterval = 10 * 60
    static let futureSlack: TimeInterval = 10 * 60
    /// iPad で「録音を止める」を押したあと、開いても始めない長さ（仮）
    static let stopHold: TimeInterval = 12 * 3600

    enum Answer: String, Equatable {
        case rest, away, missing, stale, notRecording, settling
    }

    /// iPhone: 時計を休ませてよいか。迷うものは全部「休ませない」（録るほうを選ぶ）
    static func decide(flag: S84PadFlag?, home: Bool, now: Date) -> Answer {
        guard home else { return .away }
        guard let flag else { return .missing }
        let age = now.timeIntervalSince(flag.at)
        guard age <= freshFor, age >= -futureSlack else { return .stale }
        guard flag.recording else { return .notRecording }
        return now.timeIntervalSince(min(flag.since, flag.at)) >= settle ? .rest : .settling
    }

    /// iPad: 開いたときに録音を始めるか
    static func startsOnOpen(isPad: Bool, reader: Bool, on: Bool, recording: Bool, stoppedAt: Date?, now: Date) -> Bool {
        guard isPad, !reader, on, !recording else { return false }
        if let stoppedAt, now.timeIntervalSince(stoppedAt) < stopHold { return false }
        return true
    }

    static func encode(_ flag: S84PadFlag) -> Data? {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        return try? encoder.encode(flag)
    }

    static func decode(_ data: Data) -> S84PadFlag? {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try? decoder.decode(S84PadFlag.self, from: data)
    }
}

/// iPad が家の PC に使ってよい口（音と記録を送る分だけ）
enum S84PadPC {
    static let paths: Set<String> = ["hello", "jobs", "transcribe", "speakers", "scene", "records"]
    static let features: Set<String> = ["jobs", "jobwait", "jobfront", "draft", "vad", "enhance", "speakers", "scene",
                                        "records", "twodevices"]

    static func allows(_ path: String, isPad: Bool) -> Bool {
        guard isPad else { return true }
        return paths.contains(path.split(separator: "/").first.map(String.init) ?? "")
    }

    /// PC にできることのうち、この端末が使う分
    static func usable(_ found: Set<String>, isPad: Bool) -> Set<String> {
        isPad ? found.intersection(features) : found
    }

    /// iPad が送る記録の、いちばん古い日。つないだ日より前は送らない
    /// （iPad にある前の日の記録は iPhone の写しなので、直す前の文を PC に戻さないため）
    static func oldest(_ usual: String, since: String?, isPad: Bool) -> String {
        guard isPad, let since else { return usual }
        return max(usual, since)
    }
}

// MARK: - 動き

@MainActor
enum S84Book {
    private static let phoneUntilKey = "s84.phone.until"
    private static let flagIDKey = "s84.flagFileID"
    private static let writeIDKey = "s84.flagWriteID"
    private static let stoppedKey = "s84.stoppedAt"
    private static let stateKey = "s84.pad.state"
    private static let sinceKey = "s84.pad.since"
    static let padSinceKey = "s84.padSince"

    private static var flag: S84PadFlag?
    private(set) static var answer: S84Rules.Answer = .missing
    private static var lastLookup = Date.distantPast
    private static var lastPublish = Date.distantPast
    private static var publishing = false
    private static var opening = false
    /// 試し（テスト・見本の画面）では動かさない
    static var live = false

    static var restOn: Bool { UserDefaults.standard.object(forKey: S84Rules.restKey) as? Bool ?? false }
    static var openStartOn: Bool { UserDefaults.standard.object(forKey: S84Rules.openStartKey) as? Bool ?? true }

    // MARK: iPhone

    /// いま時計に送る期限（0 なら休ませない）。PhoneReceiver が設定と一緒に送る
    nonisolated static var untilForWatch: Double { UserDefaults.standard.double(forKey: "s84.phone.until") }
    /// 時計が休んでいるはずか
    nonisolated static var watchRests: Bool {
        S84HomeRest.resting(until: untilForWatch, now: Date().timeIntervalSince1970)
    }

    /// 5 分ごとの見回り（S61AwayBook.tick から）
    static func phoneTick(_ pipeline: Pipeline, now: Date) async {
        guard !S22Device.isPad else { return }
        let home = S61AwayBook.currentState(pipeline, now: now) == "home"
        if home { await readFlag(pipeline, now: now) }
        apply(pipeline, home: home, now: .now)
        if home { Tally.add(answer == .rest ? (restOn ? "s84.rest5m" : "s84.would5m") : "s84.no." + answer.rawValue) }
    }

    /// 家を出た・設定を変えたとき。通信を待たずに決め直す
    static func recheck(_ pipeline: Pipeline, now: Date = .now) {
        guard !S22Device.isPad else { return }
        apply(pipeline, home: S61AwayBook.currentState(pipeline, now: now) == "home", now: now)
    }

    private static func apply(_ pipeline: Pipeline, home: Bool, now: Date) {
        answer = S84Rules.decide(flag: flag, home: home, now: now)
        let before = untilForWatch
        let next = S84HomeRest.nextUntil(current: before, rest: restOn && answer == .rest, now: now.timeIntervalSince1970)
        guard next != before else { return }
        UserDefaults.standard.set(next, forKey: phoneUntilKey)
        // 期限が過ぎただけの片づけなら、時計はもう録っているので送らない
        guard next > 0 || S84HomeRest.resting(until: before, now: now.timeIntervalSince1970) else { return }
        if next == 0 { Tally.add("s84.watch.back") }
        pipeline.sendWatchHold()
    }

    private static func readFlag(_ pipeline: Pipeline, now: Date) async {
        let defaults = UserDefaults.standard
        var id = defaults.string(forKey: flagIDKey)
        if id == nil, now.timeIntervalSince(lastLookup) >= 15 * 60 {
            lastLookup = now
            id = await pipeline.sync.awayFlagID(named: S84Rules.fileName)
            if let id { defaults.set(id, forKey: flagIDKey) }
        }
        guard let id else { return }
        if let data = await pipeline.sync.readAwayFlag(id: id), let got = S84Rules.decode(data) {
            flag = got
            if now.timeIntervalSince(got.at) > 24 * 3600 { defaults.removeObject(forKey: flagIDKey) }
        } else {
            // 前に読めた印は、時間がたてば古くなって時計が録り始める
            defaults.removeObject(forKey: flagIDKey)
        }
    }

    // MARK: iPad

    /// 5 分ごと（everyFive）と、録音を始めた・止めた・休んだとき
    static func padTick(_ pipeline: Pipeline, now: Date = .now, everyFive: Bool = false) async {
        guard S22Device.isPad, !S22Device.isReader, pipeline.email != nil, !publishing else { return }
        publishing = true
        defer { publishing = false }
        let defaults = UserDefaults.standard
        let recording = pipeline.isRecording && !pipeline.recordingHeld && !pipeline.recorderStalled
        let changed = defaults.object(forKey: stateKey) as? Bool != recording
        if changed {
            defaults.set(recording, forKey: stateKey)
            defaults.set(now, forKey: sinceKey)
        }
        if recording, everyFive { Tally.add("s84.pad.rec5m") }
        guard changed || (recording && now.timeIntervalSince(lastPublish) >= S61AwayBook.publishEvery)
                || lastPublish == .distantPast else { return }
        let since = defaults.object(forKey: sinceKey) as? Date ?? now
        guard let data = S84Rules.encode(S84PadFlag(recording: recording, at: now, since: since,
                                                    device: pipeline.sync.deviceID)) else { return }
        if await pipeline.sync.writeAwayFlag(data, name: S84Rules.fileName, idKey: writeIDKey) {
            lastPublish = now
        } else {
            // 書けなかったら、次の見回りで「変わった」から書き直す
            if changed { defaults.removeObject(forKey: stateKey) }
            Tally.add("s84.pad.publish.fail")
        }
    }

    static func padChanged(_ pipeline: Pipeline) {
        guard S22Device.isPad else { return }
        Task { @MainActor in await S84Book.padTick(pipeline) }
    }

    /// 本人が止めた（画面・ショートカットのどちらでも。次に自分で始めるまで、開いただけでは始めない）
    static func noteStop() { UserDefaults.standard.set(Date.now, forKey: stoppedKey) }
    static func noteStart() { UserDefaults.standard.removeObject(forKey: stoppedKey) }

    /// 家の PC につないだ日（iPad の記録はこの日の分から送る）
    static func connectedDay(_ now: Date) -> String? {
        guard S22Device.isPad else { return nil }
        if let day = UserDefaults.standard.string(forKey: padSinceKey) { return day }
        let day = PCJSON.dayString(now)
        UserDefaults.standard.set(day, forKey: padSinceKey)
        return day
    }

    /// 開いたとき（Pipeline.appBecameActive から）
    static func opened(_ pipeline: Pipeline, now: Date = .now) {
        guard live else { return }
        S84Handoff.sweep()
        guard !opening, S84Rules.startsOnOpen(isPad: S22Device.isPad, reader: S22Device.isReader, on: openStartOn,
                                    recording: pipeline.isRecording,
                                    stoppedAt: UserDefaults.standard.object(forKey: stoppedKey) as? Date, now: now) else { return }
        opening = true
        Task { @MainActor in
            defer { opening = false }
            await pipeline.handle(.startRecordingInApp)
            Tally.add(pipeline.isRecording ? "s84.pad.open.start" : "s84.pad.open.fail")
        }
    }

    // MARK: 画面の一言

    static func detailText() -> String {
        if S22Device.isPad { return openStartOn ? "開いたら録音を始めます" : "自分で始めたときだけ録ります" }
        switch answer {
        case .rest: return restOn ? "iPad が録れているので、時計は休んでいます" : "iPad は録れています（まだ時計も録っています）"
        case .away: return "家の外なので、時計が録ります"
        case .missing: return "iPad の印がまだ無いので、時計が録ります"
        case .stale: return "iPad からの便りが止まっているので、時計が録ります"
        case .notRecording: return "iPad が録っていないので、時計が録ります"
        case .settling: return "iPad が録り始めたばかりなので、まだ時計が録ります"
        }
    }
}

// MARK: - iPhone から iPad へ、家の PC のつなぎ先を渡す

/// iPhone で「iPad に渡す」を押したときだけ、つなぎ先と合言葉を本人の iCloud キーチェーンに置く。
/// iPad で「受け取る」を押すと、iPad のキーチェーンに写してから消す。受け取られなくても 1 日で消す。
@MainActor
enum S84Handoff {
    struct Card: Codable, Equatable {
        var address: String
        var key: String
        var at: Date
    }
    nonisolated static let keepFor: TimeInterval = 24 * 3600

    nonisolated static func usable(_ card: Card, now: Date) -> Bool {
        let age = now.timeIntervalSince(card.at)
        return !card.address.isEmpty && !card.key.isEmpty && age <= keepFor && age >= -600
    }

    private static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "com.off53jub.lifelog",
         kSecAttrAccount as String: "home-pc-handoff", kSecAttrSynchronizable as String: true]
    }

    static func put(address: String, key: String) -> Bool {
        remove()
        guard let data = try? JSONEncoder().encode(Card(address: address, key: key, at: .now)) else { return false }
        var item = query
        item[kSecValueData as String] = data
        item[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlocked
        return SecItemAdd(item as CFDictionary, nil) == errSecSuccess
    }

    static func take(now: Date = .now) -> Card? {
        var q = query
        q[kSecReturnData as String] = true
        var item: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &item) == errSecSuccess, let data = item as? Data,
              let card = try? JSONDecoder().decode(Card.self, from: data), usable(card, now: now) else { return nil }
        return card
    }

    static func remove() { SecItemDelete(query as CFDictionary) }

    /// 受け取られないまま 1 日たった分を消す（開いたときに見る）
    static func sweep() { if take() == nil { remove() } }
}

/// 「家の PC」の画面の中の、iPad の分
struct S84HandoffSection: View {
    @Environment(Pipeline.self) private var pipeline
    @State private var note = ""

    var body: some View {
        Section {
            if S22Device.isPad {
                Button("iPhone からつなぎ先を受け取る") { receive() }
            } else {
                Button("iPad につなぎ先を渡す") { send() }
            }
            if !note.isEmpty { Text(note).font(.caption).foregroundStyle(LL.dim) }
        } header: {
            Text("iPad から家の PC へ")
        } footer: {
            Text("iPhone で「渡す」、iPad で「受け取る」の順に押します。宛先（家の Wi-Fi の中の住所）と合言葉を、本人の iCloud キーチェーンで 1 回だけ渡し、受け取ったら消します（受け取らなくても 1 日で使えなくなります）。iPad が送るのは、録った音と記録だけです。")
        }
    }

    private func send() {
        let pc = pipeline.homePC
        guard WatchDelivery.homeBaseURL(pc.homeAddress) != nil else {
            note = "上の「家の中の住所」（192.168.… の番号）を先に入れてください。"
            return
        }
        note = pc.handToPad() ? "渡しました。iPad の LifeLog の同じ画面で「受け取る」を押してください（届くまで 1 分ほどかかることがあります）。"
            : "渡せませんでした。合言葉が入っているかを確かめてください。"
    }

    private func receive() {
        guard let card = S84Handoff.take() else {
            note = "まだ届いていません。iPhone で「渡す」を押したか、iCloud の「パスワードとキーチェーン」がオンかを確かめて、1 分ほど待ってください。"
            return
        }
        let pc = pipeline.homePC
        pc.address = card.address
        pc.setKey(card.key)
        pc.enabled = true
        S84Handoff.remove()
        note = "受け取りました。つながるか試しています…"
        Task { note = "受け取りました。" + (await pc.testConnection()) }
    }
}
