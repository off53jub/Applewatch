import AVFoundation
import Foundation
import Security

/// 時計から家の PC（LifeLog PC）に区切りを直接送る（2026-11-07）。
///
/// 時計 → iPhone の送り（WatchConnectivity の transferFile）は、iPhone のアプリが止まっていると届くのが遅れる
/// （Apple の決まりで、裏の送りは「急がずに」届き、iPhone のアプリを起こさない。数時間かかる日もある）。そこで、PC にも
/// 同じ区切りを送っておく。PC は区切りの名前（iPhone で付く名前）ごとに仕事を1つにまとめるので、
/// あとから iPhone が同じ区切りを送っても二重には文字にしない。iPhone は音声が届いたら、PC の答えをすぐ使える。
/// iPhone への送りは今までどおり続ける（記録に入れるのは、音声が iPhone に届いてから）。
///
/// - 道は2つ。PC の外の道（Tailscale の Funnel・https://〜.ts.net/w/jobs）があればそちら（家の外からも届く。時計用の合言葉）。
///   無ければ家の中の住所（192.168.… など・/jobs。PC の合言葉）。合言葉は iPhone から受け取って、時計の Keychain に置く（ログには出さない）。
/// - 低電力モード・電池が20%より少ないとき（充電中を除く）は送らない。届かなかったら10分は試さない。
///   外の道で合言葉が違うと言われたら、新しい合言葉が届くまで外の道は使わない。「しばらく受け付けない」なら15分待つ。
/// - モバイル通信でも送る（2026-11-10 本人の決定「外でも送る」。前は送らない決まりで、iPhone がモバイル通信の外では
///   何時間も1つも送れなかった＝と見ている。外にいるあいだは1時間に15MBほど iPhone のデータを使う）。
/// - 送れたとき・区切ったときに、時計に残っていてまだ PC に送っていない古い区切り（24時間より新しいもの）を、
///   古い順に3つまで、1つずつ追いかけて送る（区切ったときに送れなかった分を取り戻す）。
final class WatchPC: @unchecked Sendable {
    /// 送れた区切り（時計のファイルの名前 → 送れた時刻）。1日で忘れる
    private static let sentKey = "pcSent"
    /// そのうち外の道で送れたもの（iPhone の自己点検に数を出す）
    private static let publicSentKey = "pcPublicSent"
    /// 外の道で合言葉が違うと言われた（新しい合言葉が届いたら消す）
    private static let refusedKey = "pcPublicRefused"
    private static let keepSent: TimeInterval = 86400
    private static let keepSentNames: TimeInterval = 2 * 86400

    /// 最後に家の PC に直接送れた時刻（1970 からの秒。直近1日の分から）。iPhone が「家の PC と音沙汰なし」を見るのに使う
    /// （時計の様子の知らせの "pcSentAt"。2026-11-15。強化案 38）
    static var lastSentAt: Double? {
        let list: [String: Double] = UserDefaults.standard.dictionary(forKey: sentKey) as? [String: Double] ?? [:]
        return list.values.max()
    }

    private let lock = NSLock()
    private var lastFailure: Date?
    /// 外の道で「しばらく受け付けない」と言われてから15分
    private var publicBusyUntil: Date?
    /// 家の PC が満杯で「何秒後に来て」と言われた（それまで送らない。2026-12-13。s79 の 33-20。S79PCHandoff）
    private var fullUntil: Date?
    private var sending: Set<String> = []
    /// PC が受け付けなかった区切り（名前・大きさ）。この起動のあいだは送らない
    private var rejected: Set<String> = []
    /// 追いかけて送る残りの数と、追いかけて送っている区切り
    private var catchUpLeft = 0
    private var catchingUp: String?
    private let session: URLSession

    /// 時計に残っている区切り（まだ iPhone に届いていないもの。書いている途中を除く）。WatchSender が渡す
    var candidates: (@Sendable () -> [URL])?
    /// いまの電池の様子（低電力モード・残り・充電中）。WatchSender が渡す
    var power: (@Sendable () -> (lowPower: Bool, battery: Double?, charging: Bool))?

    init() {
        let config = URLSessionConfiguration.ephemeral
        // モバイル通信でも送る（2026-11-10。iPhone の Bluetooth を通るときも、iPhone がモバイル通信ならそちらを使う）
        config.allowsCellularAccess = true
        config.allowsExpensiveNetworkAccess = true
        config.allowsConstrainedNetworkAccess = true
        config.waitsForConnectivity = false
        // 家の外では iPhone の Bluetooth を通って送るので遅い（1つ 0.5〜1.2MB）。途切れたら30秒、全部で5分まで待つ
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 300
        session = URLSession(configuration: config)
    }

    // MARK: - iPhone から届く設定

    /// 住所と合言葉・外の道と時計用の合言葉（transferUserInfo で届く。合言葉が空なら消す）。
    /// 届いた知らせに入っている分だけ変える（ほかの知らせでも呼ばれる）
    static func applyCredentials(_ info: [String: Any]) {
        let defaults = UserDefaults.standard
        if let address = info[WatchDelivery.addressKey] as? String {
            defaults.set(address, forKey: WatchDelivery.addressKey)
            let key = (info[WatchDelivery.secretKey] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if key.isEmpty || address.isEmpty { WatchKeychain.delete() } else { WatchKeychain.save(key) }
        }
        if let text = info[WatchDelivery.publicURLKey] as? String {
            let oldURL = defaults.string(forKey: WatchDelivery.publicURLKey) ?? ""
            let oldKey = WatchKeychain.read(account: WatchKeychain.publicAccount)
            let key = (info[WatchDelivery.publicSecretKey] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if let base = WatchDelivery.publicBaseURL(text), !key.isEmpty {
                defaults.set(base.absoluteString, forKey: WatchDelivery.publicURLKey)
                WatchKeychain.save(key, account: WatchKeychain.publicAccount)
            } else {
                defaults.removeObject(forKey: WatchDelivery.publicURLKey)
                WatchKeychain.delete(account: WatchKeychain.publicAccount)
            }
            // 宛先か合言葉が変わったら、「合言葉が違う」を忘れて、また外の道を試す
            let newURL = defaults.string(forKey: WatchDelivery.publicURLKey) ?? ""
            let newKey = WatchKeychain.read(account: WatchKeychain.publicAccount)
            if oldURL != newURL || oldKey != newKey { defaults.removeObject(forKey: refusedKey) }
        }
    }

    /// 直接送るか・ヒント・重み・iPhone の時間帯（applicationContext で届く）
    static func applyContext(_ context: [String: Any]) {
        let defaults = UserDefaults.standard
        if let on = context[WatchDelivery.directKey] as? Bool { defaults.set(on, forKey: WatchDelivery.directKey) }
        if let hints = context[WatchDelivery.hintsKey] as? String { defaults.set(hints, forKey: WatchDelivery.hintsKey) }
        if let weights = context[WatchDelivery.weightsKey] as? String { defaults.set(weights, forKey: WatchDelivery.weightsKey) }
        if let zone = context[WatchDelivery.phoneZoneKey] as? String { defaults.set(zone, forKey: WatchDelivery.phoneZoneKey) }
        // iPhone が、時計の音声を家の PC から受け取れるか（2026-11-15。強化案 64。古い iPhone のアプリは送らない＝オフのまま）
        if let relay = context[WatchDelivery.relayKey] as? Bool { defaults.set(relay, forKey: WatchDelivery.relayKey) }
        // 受け取る準備があるか（いまは受け取れなくても。2026-11-18。無ければ古い iPhone のアプリ＝オフ）
        if context[WatchDelivery.relayKey] != nil {
            defaults.set(context[WatchDelivery.relayLaterKey] as? Bool ?? false, forKey: WatchDelivery.relayLaterKey)
        }
    }

    /// iPhone が「音声は家の PC から受け取れる」と言っているか（2026-11-15。強化案 64）
    static var relayOn: Bool { UserDefaults.standard.bool(forKey: WatchDelivery.relayKey) }

    /// iPhone が「受け取る準備がある」と言っているか（2026-11-18）
    static var relayLater: Bool { UserDefaults.standard.bool(forKey: WatchDelivery.relayLaterKey) }

    /// PC に届いた区切りと時刻（直近1日の分。まとめて見るとき用に、1回だけ読む。2026-11-18）
    static func sentTimes() -> [String: Date] {
        let list = UserDefaults.standard.dictionary(forKey: sentKey) as? [String: Double] ?? [:]
        return list.mapValues { Date(timeIntervalSince1970: $0) }
    }

    /// その区切りが PC に届いた時刻（直近1日の分。届いていなければ nil）
    static func sentAt(_ fileName: String) -> Date? {
        let list = UserDefaults.standard.dictionary(forKey: sentKey) as? [String: Double] ?? [:]
        return list[fileName].map { Date(timeIntervalSince1970: $0) }
    }

    /// その区切りを、いま PC に送っている途中か
    func isSending(_ fileName: String) -> Bool {
        lock.withLock { sending.contains(fileName) }
    }

    /// PC に届いた区切りを iPhone に送らずに待っている数と、iPhone が PC から受け取ってくれた数（直近1日）。
    /// iPhone の自己点検に出す（2026-11-15。強化案 64）
    private static let relayDoneKey = "pcRelayDone"

    static func noteRelayDone(_ fileName: String, now: Date = .now) {
        var list = UserDefaults.standard.dictionary(forKey: relayDoneKey) as? [String: Double] ?? [:]
        let seconds = now.timeIntervalSince1970
        list = list.filter { seconds - $0.value < keepSent }
        list[fileName] = seconds
        UserDefaults.standard.set(list, forKey: relayDoneKey)
    }

    static func relayDoneCount(now: Date = .now) -> Int {
        let list = UserDefaults.standard.dictionary(forKey: relayDoneKey) as? [String: Double] ?? [:]
        let seconds = now.timeIntervalSince1970
        return list.values.filter { seconds - $0 < keepSent }.count
    }

    /// 外の道で合言葉が違うと言われたか
    static var publicRefused: Bool { UserDefaults.standard.bool(forKey: refusedKey) }

    // MARK: - 送らない・届かなかった理由（2026-11-10）
    // 11/10 は外の道が 16 時すぎから何時間も1つも送れず、電池・低電力モード・通信のどれなのか分からなかった。
    // 「いま送らない理由」と「最後に届かなかった理由」を時刻つきで残し、iPhone に知らせる（自己点検の行に出る）

    /// いま直接送らない理由（低電力モード・電池・失敗のあとの待ち）。送れるときは無い
    static let skipKey = "pcSkip"
    /// 最後に直接送って届かなかった時刻と理由
    static let failKey = "pcFail"

    static var skipNote: String? { UserDefaults.standard.string(forKey: skipKey) }
    static var failNote: String? { UserDefaults.standard.string(forKey: failKey) }

    private static let noteFormatter: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "M/d HH:mm"
        return f
    }()

    /// 「11/10 17:05 理由」の形で残す。nil なら消す。
    /// again が false なら、理由が前と同じときは書き直さない（時刻は「その理由になった時刻」のまま。区切るたびに書かないため）
    static func remember(_ key: String, _ text: String?, again: Bool = false) {
        let defaults = UserDefaults.standard
        let old = defaults.string(forKey: key)
        guard let text else {
            if old != nil { defaults.removeObject(forKey: key) }
            return
        }
        if !again, let old, old.hasSuffix(" " + text) { return }
        defaults.set(noteFormatter.string(from: .now) + " " + text, forKey: key)
    }

    /// 外の道の宛先と時計用の合言葉があるか
    static var hasPublicRoute: Bool {
        WatchDelivery.publicBaseURL(UserDefaults.standard.string(forKey: WatchDelivery.publicURLKey) ?? "") != nil
            && WatchKeychain.read(account: WatchKeychain.publicAccount) != nil
    }

    /// 直接送れる設定になっているか（iPhone でオン・外の道か家の中の住所があり、その合言葉がある）
    static var isConfigured: Bool {
        let defaults = UserDefaults.standard
        let route = WatchDelivery.directRoute(
            direct: defaults.object(forKey: WatchDelivery.directKey) as? Bool ?? false,
            publicURL: defaults.string(forKey: WatchDelivery.publicURLKey),
            hasPublicKey: WatchKeychain.read(account: WatchKeychain.publicAccount) != nil, publicUsable: !publicRefused,
            homeAddress: defaults.string(forKey: WatchDelivery.addressKey), hasHomeKey: WatchKeychain.read() != nil)
        return route != nil
    }

    // MARK: - 送った区切り

    /// その区切りを PC に送れたか
    static func wasSent(_ fileName: String) -> Bool {
        (UserDefaults.standard.dictionary(forKey: sentKey) as? [String: Double])?[fileName] != nil
    }

    /// 直近24時間に外の道で送れた数
    static func publicSentCount(now: Date = .now) -> Int {
        let list = UserDefaults.standard.dictionary(forKey: publicSentKey) as? [String: Double] ?? [:]
        let seconds = now.timeIntervalSince1970
        return list.values.filter { seconds - $0 < keepSent }.count
    }

    private static func sentNames() -> Set<String> {
        Set((UserDefaults.standard.dictionary(forKey: sentKey) as? [String: Double] ?? [:]).keys)
    }

    private func noteSent(_ fileName: String, isPublic: Bool) {
        lock.withLock {
            let now = Date.now.timeIntervalSince1970
            var keys = [Self.sentKey]
            if isPublic { keys.append(Self.publicSentKey) }
            // 家の Wi-Fi（家の中の住所）で届いた時刻（30 分以内なら家にいる。2026-11-29。s39）
            if !isPublic { UserDefaults.standard.set(now, forKey: S39WatchPowerSide.lanSentKey) }
            for key in keys {
                var list = UserDefaults.standard.dictionary(forKey: key) as? [String: Double] ?? [:]
                // 届いた区切りは 2 日覚える（1 日を過ぎた返事待ちを片付けるときに使う。2026-11-22。s21 の 速2）。
                // 外の道の数は今までどおり 1 日
                let keep: TimeInterval = key == Self.sentKey ? Self.keepSentNames : Self.keepSent
                list = list.filter { now - $0.value < keep }
                list[fileName] = now
                UserDefaults.standard.set(list, forKey: key)
            }
        }
    }

    // MARK: - 送る

    /// 区切りを PC に送り始めたら true（答えは待たない。答えは iPhone が受け取る）。
    /// 設定が無い・電池の決まりで送らない・もう送った・送っている途中なら false。
    /// catchUp は、残っている古い区切りを追いかけて送るとき（1つずつ）
    func send(_ url: URL, lowPower: Bool, battery: Double?, charging: Bool, catchUp: Bool = false) -> Bool {
        let fileName = url.lastPathComponent
        let defaults = UserDefaults.standard
        guard !Self.wasSent(fileName) else { return false }
        let now = Date.now
        let publicKey = WatchKeychain.read(account: WatchKeychain.publicAccount)
        let homeKey = WatchKeychain.read()
        let busy = lock.withLock { publicBusyUntil.map { now < $0 } ?? false }
        // 家の PC が満杯と言ったあいだは送らない（PC が言った秒数だけ。上限 10 分・仮。s79 の 33-20）
        if lock.withLock({ fullUntil.map { now < $0 } ?? false }) {
            Self.remember(Self.skipKey, "家の PC が満杯（少し待つ）")
            return false
        }
        // 直接送るがオフでも、溜まり続けて時計が自分で送り直したあとの 30 分（仮）は試す（2026-11-24。s24 の 急6。S24WatchRescue）
        let direct = S24Watch.directNow(stored: defaults.object(forKey: WatchDelivery.directKey) as? Bool ?? false,
                                        rescueOn: S24Watch.rescueOn,
                                        rescueUntil: defaults.double(forKey: S24Watch.rescueUntilKey),
                                        now: now.timeIntervalSince1970)
        // 外出中は家の PC に直接送らない（iPhone に渡すだけ）。溜まり続けて時計が自分で送り直したあとの 30 分だけは試す（2026-11-29。s39 の 8）
        let rescueWindow = S24Watch.rescueOn && defaults.double(forKey: S24Watch.rescueUntilKey) > now.timeIntervalSince1970
        // 電池優先（s40）のあいだは直接送らない（充電中と送り直しの窓だけは試す）
        guard S40BatteryFirst.directAllowed(on: S40BatteryFirst.isOn(defaults: defaults), charging: charging, rescueWindow: rescueWindow) else {
            Self.remember(Self.skipKey, "電池優先（iPhone に渡すだけ）")
            return false
        }
        guard S39WatchPower.directAllowed(away: S39WatchPowerSide.away, on: S39WatchPowerSide.on, rescueWindow: rescueWindow) else {
            S39WatchPowerSide.count("pc")
            Self.remember(Self.skipKey, "外出中（iPhone に渡すだけ）")
            return false
        }
        guard let route = WatchDelivery.directRoute(
            direct: direct,
            publicURL: defaults.string(forKey: WatchDelivery.publicURLKey), hasPublicKey: publicKey != nil,
            publicUsable: !busy && !Self.publicRefused,
            homeAddress: defaults.string(forKey: WatchDelivery.addressKey), hasHomeKey: homeKey != nil) else { return false }
        // 送らない理由を残す（iPhone の自己点検に出す。2026-11-10）
        let skip = lock.withLock {
            WatchDelivery.directSkipReason(lowPower: lowPower, battery: battery, charging: charging,
                                           lastFailure: lastFailure, now: now)
        }
        Self.remember(Self.skipKey, skip)
        guard skip == nil else { return false }
        let allowed = lock.withLock { () -> Bool in
            guard !sending.contains(fileName), !rejected.contains(fileName) else { return false }
            if catchUp {
                guard catchingUp == nil else { return false }
                catchingUp = fileName
            }
            sending.insert(fileName)
            return true
        }
        guard allowed else { return false }
        // 送っているあいだに控えに移されても困らないよう、中身を先に読んでおく（1つ 0.5〜1.2MB）
        let isPublic = route.isPublic
        let chosenKey = isPublic ? publicKey : homeKey
        // 書き終わっていない区切りは開けない（PC でも読めない）ので送らない（2026-11-08）
        guard let key = chosenKey, let audio = try? AVAudioFile(forReading: url), audio.length > 0,
              let body = try? Data(contentsOf: url), !body.isEmpty,
              !isPublic || body.count <= WatchDelivery.publicMaxBytes else {
            release(fileName)
            return false
        }
        let watchZone = TimeZone.current
        let phoneZone = defaults.string(forKey: WatchDelivery.phoneZoneKey).flatMap(TimeZone.init(identifier:)) ?? watchZone
        let name = WatchDelivery.phoneName(fileName, watchZone: watchZone, phoneZone: phoneZone)
        let start = WatchDelivery.startDate(fileName, zone: watchZone)
        var end: Date?
        if let start, audio.fileFormat.sampleRate > 0 {
            end = start.addingTimeInterval(Double(audio.length) / audio.fileFormat.sampleRate)
        }
        var components = URLComponents(url: route.uploadURL, resolvingAgainstBaseURL: false)
        components?.queryItems = WatchDelivery.jobQuery(name: name, chunkStart: start, chunkEnd: end, sent: now,
                                                        hints: defaults.string(forKey: WatchDelivery.hintsKey),
                                                        weights: defaults.string(forKey: WatchDelivery.weightsKey),
                                                        car: HolidayRules.inCar(chunkStart: start, chunkEnd: end,
                                                                                carSince: defaults.double(forKey: HolidayRules.carSinceKey)),
                                                        sampleNoVoice: WatchSender.isNoVoiceSample(fileName))
            // 音の大きさの要約（確4）とその区切りの組（確24）（2026-11-22。s22。無ければ付けない）
            + S22WatchSide.queryExtras(fileName)
            // 時計が充電中に録った区切りの印（手首に無いので、本人の声が入っていないかもしれない。s79 の 33-24）
            + (S79WatchSide.wasCharging(fileName) ? [URLQueryItem(name: S79PCHandoff.chargeKey, value: "1")] : [])
        guard let target = components?.url else {
            release(fileName)
            return false
        }
        var request = URLRequest(url: target)
        request.httpMethod = "POST"
        request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        request.setValue("audio/mp4", forHTTPHeaderField: "Content-Type")
        let task = session.uploadTask(with: request, from: body) { [weak self] data, response, error in
            let http = response as? HTTPURLResponse
            let status = http?.statusCode ?? 0
            // 満杯（503）で「何秒後に来て」が付いていたら、それまで送らない（s79 の 33-20）
            let full = S79PCHandoff.fullUntil(status: status, header: http?.value(forHTTPHeaderField: "Retry-After"),
                                              body: data, now: .now)
            // 届かなかった理由を残す（2026-11-10）
            let code = error.map { ($0 as? URLError)?.code.rawValue ?? -1 }
            if let text = WatchDelivery.directFailText(status: status, urlErrorCode: code, isPublic: isPublic) {
                Self.remember(Self.failKey, text, again: true)
            }
            self?.finished(fileName, isPublic: isPublic, status: status, networkError: error != nil, fullUntil: full)
        }
        task.resume()
        return true
    }

    /// いま PC に送っている途中の区切りの数（まとめ送りを小分けにするときに数える。s79 の 33-21）
    var sendingCount: Int { lock.withLock { sending.count } }

    /// 送り始められなかった区切りを、送っている途中から外す
    private func release(_ fileName: String) {
        lock.withLock {
            sending.remove(fileName)
            if catchingUp == fileName { catchingUp = nil }
        }
    }

    private func finished(_ fileName: String, isPublic: Bool, status: Int, networkError: Bool, fullUntil full: Date? = nil) {
        let outcome = WatchDelivery.directOutcome(status: status, networkError: networkError, isPublic: isPublic)
        let wasCatchUp = lock.withLock { () -> Bool in
            sending.remove(fileName)
            let mine = catchingUp == fileName
            if mine { catchingUp = nil }
            switch outcome {
            case .sent:
                lastFailure = nil
                if mine { catchUpLeft = max(0, catchUpLeft - 1) }
            case .failed:
                // 届かなかった（家の外・PC が止まっている・合言葉が違う・PC が混んでいる）ら、しばらく試さない。
                // 満杯で「何秒後に来て」と言われたときは、言われた時刻まで（10 分より短い。s79 の 33-20）
                if let full { fullUntil = full } else { lastFailure = .now }
            case .busy:
                publicBusyUntil = Date.now.addingTimeInterval(WatchDelivery.publicBusyWait)
            case .rejected:
                rejected.insert(fileName)
            case .refused:
                break
            }
            if outcome != .sent, mine { catchUpLeft = 0 }
            return mine
        }
        // 合言葉が違う: 新しい合言葉が届くまで外の道は使わない（家の中の住所があれば、そちらで送る）
        if outcome == .refused { UserDefaults.standard.set(true, forKey: Self.refusedKey) }
        guard outcome == .sent else { return }
        noteSent(fileName, isPublic: isPublic)
        // 送れたら、残っている古い区切りを追いかけて送る（追いかけて送れたときは、残りの数のまま続ける）
        catchUp(fresh: !wasCatchUp)
    }

    // MARK: - 残っている古い区切りを追いかけて送る（2026-11-07）

    /// 時計に残っていて、まだ PC に送っていない古い区切りを1つ送る（送れたら次へ。1回に3つまで）。
    /// fresh なら数を3に戻す（区切ったとき・ふつうの区切りが送れたとき）。ほかの区切りを送っている途中なら、それが終わってから。
    /// limit は fresh のときの数（溜まり続けて時計が自分で送り直すときは多め。2026-11-24。s24 の 急6）
    func catchUp(fresh: Bool = true, limit: Int = WatchDelivery.catchUpLimit) {
        let ready = lock.withLock { () -> Bool in
            if fresh { catchUpLeft = max(catchUpLeft, limit) }
            return catchUpLeft > 0 && catchingUp == nil && sending.isEmpty
        }
        guard ready, let candidates = self.candidates, let power = self.power else { return }
        let files = candidates()
        guard !files.isEmpty else { return }
        let skip = lock.withLock { rejected }.union(Self.sentNames())
        let zone = TimeZone.current
        let listed = files.map { url -> (name: String, start: Date?) in
            (name: url.lastPathComponent, start: WatchDelivery.startDate(url.lastPathComponent, zone: zone))
        }
        let picked = WatchDelivery.catchUpPick(listed, skip: skip, now: .now)
        let state = power()
        for name in picked {
            guard let url = files.first(where: { $0.lastPathComponent == name }) else { continue }
            if send(url, lowPower: state.lowPower, battery: state.battery, charging: state.charging, catchUp: true) { return }
        }
    }
}

// MARK: - s79（2026-12-13。追記 33。決まりは Shared/Audio/S79PCHandoff.swift・docs/s79-pc.md）

extension WatchPC {
    /// 「持っている？」「生きている」を聞く道と合言葉（区切りを送る道と同じ。always なら、直接送るがオフでも聞く）
    private func s79Route(always: Bool, now: Date) -> (base: URL, isPublic: Bool, key: String)? {
        let defaults = UserDefaults.standard
        let publicKey = WatchKeychain.read(account: WatchKeychain.publicAccount)
        let homeKey = WatchKeychain.read()
        let busy = lock.withLock { publicBusyUntil.map { now < $0 } ?? false }
        let direct = always || (defaults.object(forKey: WatchDelivery.directKey) as? Bool ?? false)
        guard let route = WatchDelivery.directRoute(
            direct: direct, publicURL: defaults.string(forKey: WatchDelivery.publicURLKey), hasPublicKey: publicKey != nil,
            publicUsable: !busy && !Self.publicRefused,
            homeAddress: defaults.string(forKey: WatchDelivery.addressKey), hasHomeKey: homeKey != nil) else { return nil }
        switch route {
        case .publicRoute(let base):
            guard let publicKey else { return nil }
            return (base: base, isPublic: true, key: publicKey)
        case .home(let base):
            guard let homeKey else { return nil }
            return (base: base, isPublic: false, key: homeKey)
        }
    }

    /// 33-21: まとめて送る前に、家の PC がもう持っている区切りを聞く（10 分に 1 回まで・3 つより少なければ聞かない。数は仮）。
    /// 聞いたら true（done は、答えが来たとき・届かなかったときに 1 回だけ呼ぶ）。聞かなかったら false（done は呼ばない）。
    /// PC が持っていた区切りは「PC に届いた」と同じに覚える（PC には送り直さない。iPhone は PC から受け取れる）
    func askHave(_ files: [URL], done: @escaping @Sendable () -> Void) -> Bool {
        let defaults = UserDefaults.standard
        let now = Date.now
        let state = power?()
        guard WatchDelivery.directAllowed(lowPower: state?.lowPower ?? false, battery: state?.battery,
                                          charging: state?.charging ?? false, lastFailure: nil, now: now) else { return false }
        // 送っている途中の区切りは聞かない（「ある」と返ると、途中で切れたときに届いたと覚えてしまう。2026-12-14 のレビュー）
        let skip = lock.withLock { rejected.union(sending) }.union(Self.sentNames())
        let watchZone = TimeZone.current
        let phoneZone = defaults.string(forKey: WatchDelivery.phoneZoneKey).flatMap(TimeZone.init(identifier:)) ?? watchZone
        var names: [String: String] = [:]
        for url in files where !skip.contains(url.lastPathComponent) {
            names[WatchDelivery.phoneName(url.lastPathComponent, watchZone: watchZone, phoneZone: phoneZone)] = url.lastPathComponent
        }
        let byPhoneName = names
        guard S79PCHandoff.haveDue(on: defaults.object(forKey: S79PCHandoff.haveOnKey) as? Bool ?? true, count: byPhoneName.count,
                                   lastAsked: defaults.double(forKey: S79PCHandoff.haveAskedKey), now: now),
              let found = s79Route(always: false, now: now) else { return false }
        let asked = S79PCHandoff.haveNames(Array(byPhoneName.keys))
        guard let url = S79PCHandoff.haveURL(base: found.base, isPublic: found.isPublic, names: asked) else { return false }
        defaults.set(now.timeIntervalSince1970, forKey: S79PCHandoff.haveAskedKey)
        var request = URLRequest(url: url)
        request.timeoutInterval = 12
        request.setValue("Bearer \(found.key)", forHTTPHeaderField: "Authorization")
        let isPublic = found.isPublic
        session.dataTask(with: request) { [weak self] data, response, _ in
            if (response as? HTTPURLResponse)?.statusCode == 200 {
                let have = S79PCHandoff.parseHave(data, asked: asked)
                for name in have {
                    if let file = byPhoneName[name] { self?.noteSent(file, isPublic: isPublic) }
                }
                if !have.isEmpty { S79WatchSide.countHave(have.count) }
            }
            done()
        }.resume()
        return true
    }

    /// 33-13: 「生きている」を家の PC へ（30 分に 1 回・仮。溜めている間・直接送るがオフの間も送る。1 回 200 バイトほど）。
    /// 録音を止めたときは、すぐ 1 回（PC に見張りをやめてもらう）。PC の答えで、小分けの数と「持っている？」を聞くかも受け取る
    func alive(wanted: Bool, holding: Bool, unsent: Int, battery: Double?, now: Date = .now) {
        let defaults = UserDefaults.standard
        guard S79PCHandoff.aliveDue(wanted: wanted, lastWanted: defaults.object(forKey: S79PCHandoff.aliveStateKey) as? Bool,
                                    lastSent: defaults.double(forKey: S79PCHandoff.aliveSentKey),
                                    offUntil: defaults.double(forKey: S79PCHandoff.aliveOffUntilKey), now: now),
              let found = s79Route(always: true, now: now),
              let url = S79PCHandoff.aliveURL(base: found.base, isPublic: found.isPublic, wanted: wanted, holding: holding,
                                              unsent: unsent, battery: battery) else { return }
        // 送り始めた時刻を覚える（届かなくても、次は 25 分後。電池のため）
        defaults.set(now.timeIntervalSince1970, forKey: S79PCHandoff.aliveSentKey)
        var request = URLRequest(url: url)
        request.timeoutInterval = 12
        request.setValue("Bearer \(found.key)", forHTTPHeaderField: "Authorization")
        session.dataTask(with: request) { data, response, _ in
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return }
            let defaults = UserDefaults.standard
            defaults.set(wanted, forKey: S79PCHandoff.aliveStateKey)
            let reply = S79PCHandoff.parseAlive(data)
            if reply.watching == false {
                defaults.set(Date.now.timeIntervalSince1970 + S79PCHandoff.aliveOffFor, forKey: S79PCHandoff.aliveOffUntilKey)
            }
            if let window = reply.window { defaults.set(window, forKey: S79PCHandoff.windowKey) }
            if let have = reply.have { defaults.set(have, forKey: S79PCHandoff.haveOnKey) }
        }.resume()
    }
}

/// 家の PC の合言葉を、時計の Keychain に置く（iPhone の PCKeychain と同じ形。ログやコードには書かない）。
/// 外の道（Funnel）の時計用の合言葉は、別の名前（publicAccount）で置く（2026-11-07）
enum WatchKeychain {
    /// 家の PC の合言葉（家の中の住所で送るとき）
    static let homeAccount = "home-pc-key"
    /// 外の道の時計用の合言葉（送るだけの合言葉。PC の合言葉とは別）
    static let publicAccount = "pc-public-key"

    private static func query(_ account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "com.off53jub.lifelog.watchkitapp",
            kSecAttrAccount as String: account,
        ]
    }

    static func read(account: String = homeAccount) -> String? {
        var q = query(account)
        q[kSecReturnData as String] = true
        var item: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func save(_ value: String, account: String = homeAccount) {
        guard read(account: account) != value else { return }
        delete(account: account)
        var q = query(account)
        q[kSecValueData as String] = Data(value.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }

    static func delete(account: String = homeAccount) {
        SecItemDelete(query(account) as CFDictionary)
    }
}
