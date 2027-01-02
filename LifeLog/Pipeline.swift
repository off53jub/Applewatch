import AVFoundation
import BackgroundTasks
import Observation
import UIKit
import UserNotifications

/// 録音 → 文字起こし → Google ドキュメントへの追記、をつなぐ。
/// 音声は追記に成功してから消すので、圏外や失敗があっても次の機会にやり直せる。
@MainActor
@Observable
final class Pipeline {
    private(set) var isRecording = false
    private(set) var pendingCount = 0
    private(set) var lastLines: [String] = []
    private(set) var message = "" {
        // 進み具合の文（「日本語モデルを確認中…」など）はエラーに残さない（2026-11-22。s21 の 使2）
        didSet { if message != oldValue, !S21Rules.isProgress(message) { diagnostics.problem(message) } }
    }
    /// エラーと処理の時間の記録（自己点検・ドライブの「診断」）
    let diagnostics = DiagnosticsLog()
    private(set) var email: String?
    private(set) var watchStatus = "接続を準備中"
    /// 直近の区切りをどのモデルで文字起こししたか
    private(set) var lastEngine = ""
    let settings = TranscriptionSettings()
    /// 話者の聞き分け（自分の声・話し相手）
    let speakers = SpeakerLabeler()
    private(set) var people: [SpeakerLabeler.Person] = []
    private(set) var hasSelfVoice = false
    var speakerLabelsOn = UserDefaults.standard.bool(forKey: "speakerLabels") {
        didSet {
            UserDefaults.standard.set(speakerLabelsOn, forKey: "speakerLabels")
            if speakerLabelsOn { Task { await loadSpeakers() } }
        }
    }

    /// 聞き分けの厳しさ
    var speakerStrictness = SpeakerLabeler.Strictness(
        rawValue: UserDefaults.standard.object(forKey: "speakerStrictness") as? Int ?? 1) ?? .normal {
        didSet { UserDefaults.standard.set(speakerStrictness.rawValue, forKey: "speakerStrictness") }
    }

    /// 会話ごとの見出しと要約、1日のまとめ（Groq の無料枠）
    var summariesOn = UserDefaults.standard.object(forKey: "summaries") as? Bool ?? true {
        didSet { UserDefaults.standard.set(summariesOn, forKey: "summaries") }
    }
    /// 騒がしい区切りは、Haas-ja に加えてクラウドの Whisper でも聞き、取りこぼしを補う
    var noisyAssistOn = UserDefaults.standard.object(forKey: "noisyAssist") as? Bool ?? true {
        didSet { UserDefaults.standard.set(noisyAssistOn, forKey: "noisyAssist") }
    }
    /// 文字起こしの誤変換を言語モデルで直す（Groq の無料枠）
    var correctionOn = UserDefaults.standard.object(forKey: "correct") as? Bool ?? true {
        didSet { UserDefaults.standard.set(correctionOn, forKey: "correct") }
    }
    /// 直前の区切りの終わり（iPhone・時計それぞれ）。次の区切りの頭の文脈として使う。
    /// 録音の時刻で「直前」を選ぶため、最近の数区切りを覚える（2026-12-14 のレビュー。R1214Rules.swift）
    @ObservationIgnored private var lastTranscript: [Bool: R1214Recent<String>] = [:]
    /// 両方で録っていたら、聞き取りの良いほうを選ぶ
    @ObservationIgnored private let merger = Merger()
    /// 時計が録音中か（時計が知らせてくる）
    @ObservationIgnored private var watchRecording = false
    /// 時計の区切りが、どの時刻の分まで届いているか
    @ObservationIgnored private var lastWatchEnd = Date(
        timeIntervalSince1970: UserDefaults.standard.double(forKey: "lastWatchEnd")) {
        didSet { UserDefaults.standard.set(lastWatchEnd.timeIntervalSince1970, forKey: "lastWatchEnd") }
    }
    /// 時計が静かで書くのを休んでいるなら、休み始めた時刻
    @ObservationIgnored private var watchRestingSince: Date?
    /// 音がしないあいだは録音ファイルに書かない（iPhone と時計）
    /// 録音を休む場所（家など）にいて、書くのを休んでいる
    private(set) var recordingHeld = SilenceGate.held
    /// 家の iPad が、本人の外出中なので書くのを休んでいる（2026-12-05。s61。S61Away.swift。iPad のときだけ）
    private(set) var awayHeld = false

    /// 休む場所にいるかを確かめて、iPhone と時計に伝える
    func updateHold() {
        // 家の iPad は、iPhone の外出の印が「出ている」で 10 分（仮）続いたら休む（iPad のときだけ。2026-12-05。s61）
        let away = S22Device.isPad && S61AwayBook.holding()
        if away != awayHeld { awayHeld = away }
        // 映画館・ライブ会場で休んでいるあいだも（設定がオンのときだけ。2026-11-21。s19 の 休34。Holiday.swift）
        let held = places.atPausePlace() || HolidayBook.shared.venueHolding()
            // 寝ているあいだ（次10）・一緒にいる人のために休む（体37）。どちらも設定で入れるまで動かない（2026-11-21。s20。S20Book.swift）
            || S20Hold.holding() || away
        guard held != recordingHeld || SilenceGate.held != held else { return }
        recordingHeld = held
        SilenceGate.held = held
        receiver.sendSettings(skipSilence: skipSilence, held: held)
        S84Book.padChanged(self)  // iPad の「録れている」の印（2026-12-27。s84）
        if let last = ledger.lastState {
            var state = RecordingLedger.State(at: .now, recording: last.recording, resting: last.resting,
                                              charging: last.charging, battery: last.battery, lowPower: last.lowPower)
            state.held = watchHeld
            ledger.note(state)
        }
    }

    /// 時計が書くのを休んでいるはずか（休む場所にいる・家の iPad が録っている。2026-12-27。s84。S84HomeIPad.swift）
    var watchHeld: Bool { recordingHeld || S84Book.watchRests }
    /// アラーム・電話などで止められて、まだ録り直せていないか
    var recorderStalled: Bool { recorder.waitingResume }

    /// 時計の休みの期限を送る（中身は S84Book.untilForWatch）
    func sendWatchHold() {
        receiver.sendSettings(skipSilence: skipSilence, held: recordingHeld)
    }

    var skipSilence = SilenceGate.enabled {
        didSet {
            UserDefaults.standard.set(skipSilence, forKey: "skipSilence")
            receiver.sendSettings(skipSilence: skipSilence, held: recordingHeld)
        }
    }
    /// 時計で、声らしい音の無い区切りは送らない（初めはオン。時計の次の区切りから効く。2026-11-16。VoiceGate）
    var dropNoVoice = VoiceGate.enabled {
        didSet {
            VoiceGate.enabled = dropNoVoice
            receiver.sendSettings(skipSilence: skipSilence, held: recordingHeld)
        }
    }
    /// 区切りの長さ（短め=2分まで／ふつう=5分まで。初めは短め。iPhone と時計の次の区切りから効く。2026-11-07）
    var chunkLength = ChunkCutter.length {
        didSet {
            ChunkCutter.length = chunkLength
            receiver.sendSettings(skipSilence: skipSilence, held: recordingHeld)
        }
    }
    /// 電池が少ないときは5分に（時計の電池が 30% より下・低電力モードのあいだ、短めの設定でも時計は5分で区切る。初めはオン。2026-11-07）
    var chunkBatterySaver = ChunkCutter.batterySaverOn {
        didSet {
            ChunkCutter.batterySaverOn = chunkBatterySaver
            receiver.sendSettings(skipSilence: skipSilence, held: recordingHeld)
        }
    }
    /// 時計の区切りがこれ以上遅れたら、待たずに iPhone の分だけで書く
    private static let watchWait: TimeInterval = 12 * 60
    @ObservationIgnored private var retry: Task<Void, Never>?

    /// 時計やアプリで付けた印のうち、まだ記録に付けていないもの
    @ObservationIgnored private var marks: [Date] = (UserDefaults.standard.array(forKey: "marks") as? [Double] ?? [])
        .map { Date(timeIntervalSince1970: $0) } {
        didSet { UserDefaults.standard.set(marks.map(\.timeIntervalSince1970), forKey: "marks") }
    }
    /// 最後に印を付けた時刻（画面に出す）
    private(set) var lastMark: Date?
    /// 知らせを押したときに開く画面（2026-11-10。NoticeActions.swift。ContentView がシートで開く）
    var noticeRoute: NoticeRoute?
    /// いま開いている下のタブ（2026-11-12。知らせ・ウィジェット・ほかの画面から切り替える）
    var tab: AppTab = .today

    /// 録音が止まったら通知で知らせる
    var stopAlertsOn = UserDefaults.standard.object(forKey: "stopAlerts") as? Bool ?? true {
        didSet {
            UserDefaults.standard.set(stopAlertsOn, forKey: "stopAlerts")
            if !stopAlertsOn { Self.cancelWatchAlert() }
        }
    }
    /// 時計からこれだけ知らせが無ければ、止まったとみなして通知する（2026-11-22 に 15 分 → 10 分。s21 の 守4）。
    /// 時計が区切りを溜めているあいだは 30 分（仮。2026-12-13。s78。S78WatchHold.swift）
    private static var watchSilence: TimeInterval { S78WatchHold.silenceNow() }
    private static let watchAlertID = "watch-silent"
    /// 音声をドライブにも保存する（Wi-Fi のときだけ上げる）
    var audioBackupOn = UserDefaults.standard.object(forKey: "audioBackup") as? Bool ?? true {
        didSet { UserDefaults.standard.set(audioBackupOn, forKey: "audioBackup") }
    }
    /// まだドライブに上げていない音声の数
    private(set) var backupPending = 0
    let archive: AudioArchive
    /// 登録（覚えた声・言葉・場所など）の毎日の控え
    let backups: BackupKeeper
    /// どこで話したか
    let places = PlaceLog()
    /// 聞き取ってほしい言葉（いつも・職場だけ・職場以外だけ）
    let vocabulary = Vocabulary()
    /// iPhone の中で動く日本語の音声認識（Haas-ja）
    let haas = HaasEngine()
    let homePC = HomePC()
    let calendar = CalendarLink()
    let contacts = ContactsLink()
    let motion = MotionLink()
    /// 車（CarPlay・車の Bluetooth）につないでいた時間
    let carAudio = CarAudioLog()
    let sleep = SleepGuess()
    /// ヘルスケア（睡眠・心拍・歩数。署名に許可があるときだけ）
    let health = HealthLink()
    let officeFilter = OfficeFilter()
    /// 会話に出てきた言葉の数え上げ（人ごとの言葉・言葉の登録の候補）
    let wordStats = WordStats()
    /// 登録した言葉の、最近の出方の点（聞き取りに渡す順を決める。2026-11-10。WordHeat.swift）
    let wordHeat = WordHeat()
    /// 直前の区切りで聞こえた、名前のある人（iPhone・時計それぞれ）。次の区切りのヒントに、その人の言葉を使う
    @ObservationIgnored private var recentPeople: [Bool: R1214Recent<[String]>] = [:]
    /// ほかのアプリ（AUDAY など）の音声の取り込み
    let importer = AudioImporter()
    /// 待機モード：アプリを裏で起こしておき、時計から届いた区切りをすぐ処理する
    private let standby = Standby()
    var standbyOn = UserDefaults.standard.object(forKey: "standby") as? Bool ?? true {
        didSet {
            UserDefaults.standard.set(standbyOn, forKey: "standby")
            updateStandby()
        }
    }

    /// 待機モードは、時計が録音しているあいだだけ動かす（何も届かないあいだに無音を流して電池を使わないように）。
    /// 届くのは後でいい（電池優先）のあいだは動かさない（保存されている待機モードの設定は変えない。2026-11-29。s40）
    /// 電池優先のままでも、危ない時間（時計の版が iPhone と違う・時計が充電中・時計の電池が 30% 未満。仮）だけは待機させる
    /// （時計が止まったとき、代わりの録音を裏から始められるように。設定で戻せる。2026-12-13。s79 の 33-15。S79Rules.swift）
    private func updateStandby() {
        let risk = S79RiskBook.reasonNow()
        let want = S79RiskStandby.wantsStandby(saved: standbyOn, batteryFirst: batteryFirst, watchRecording: watchRecording,
                                               watchWanted: S79WatchSeen.wanted, risky: risk != nil,
                                               on: S79Settings.isOn(S79Settings.riskStandbyKey))
        if want { standby.start() } else { standby.stop() }
        S79RiskBook.note(active: want && batteryFirst, reason: risk)
    }

    /// 時計の様子が変わったとき・アプリを開いたときに、待機を見直す（s79。S79Book.swift）
    func s79RefreshStandby() { updateStandby() }

    /// 届くのは後でいい（電池優先。初めはオフ。iPhone と時計のどちらからでも切り替えられる。2026-11-29。s40。S40BatteryFirst）
    private(set) var batteryFirst = S40BatteryFirst.isOn()

    /// この iPhone で切り替える（時計にも伝える）
    func setBatteryFirst(_ on: Bool) {
        guard on != batteryFirst else { return }
        S40BatteryFirst.set(on)
        batteryFirstChanged()
        Tally.add(on ? "s40.batteryFirst.on" : "s40.batteryFirst.off")
    }

    /// 切り替わったあと（この iPhone でも、時計から届いたときも）: 待機モードを見直し、時計に今の値を送る
    func batteryFirstChanged() {
        batteryFirst = S40BatteryFirst.isOn()
        updateStandby()
        receiver.sendSettings(skipSilence: skipSilence, held: recordingHeld)
    }

    private let recorder = Recorder()
    /// ライブ文字起こし（オンのあいだだけ、iPhone のマイクの声を数秒ごとにクラウドで文字にして流す）
    let live = LiveTranscriber()
    private(set) var liveOn = false
    /// ライブのために録音を始めたか（ライブを切ったら録音も止める）
    @ObservationIgnored private var liveStartedRecording = false
    /// アクションボタンなどから（Live Activity を出して）始めた録音の、始めた時刻
    @ObservationIgnored private var buttonRecordingStarted: Date?
    /// ショートカットから裏で始められなかったわけ（s71。表に出して始め直すまで持っておく）
    @ObservationIgnored private var s71QuietReason: String?
    @ObservationIgnored private var liveAutoOff: Task<Void, Never>?
    private let docs: GoogleDocs
    private let conversations: ConversationLog
    /// iPhone と iPad の記録と登録を合わせる
    @ObservationIgnored private(set) var sync: DeviceSync!
    /// 「こんなのあったけど、どう？」の候補。2026-11-09 からは、出したことのある文を覚えるだけにして、
    /// 中身はタスクの確かめ待ちに入れる（addSummaryCandidates）
    let suggestions = SuggestionBox()
    /// 母艦（家の PC の D:\Lifelog）のやること（2026-11-09。Mothership.swift）
    let mothership = MothershipBook()
    /// 頼まれごと帳（会話・議事録・手書き・写真から）
    let tasks = TaskBook()
    /// 行ったお店（立ち寄り・近くのお店・会話から推測。2026-11-08。ShopVisits.swift）
    let shopVisits = ShopVisitBook()
    /// PayPay の明細（行ったお店の答え合わせ。Payments.swift）
    let payments = PaymentBook()
    /// いいこと帳（2026-11-12。GoodThings.swift）
    let good = GoodBook()
    /// 自分の声の候補・自動取得の新しさ・PLAUD との差（2026-11-12。AppFeeds.swift）
    let appFeeds = AppFeedsBook()
    /// 提案・PLAUD で埋めた所・話し手の疑い（2026-11-13。HomeFeeds.swift）
    let homeFeeds = HomeFeedsBook()
    /// 週のふり返り・会う前の一枚・朝のまとめの比べ・精度の通信簿と、使われ方・夜の10秒の送り（2026-11-13。MothershipFeeds.swift）
    let mothershipFeeds = MothershipFeedsBook()
    /// 1日の年表・反映の見張り・位置を当日のうちに（2026-11-14。強化案 25・30・34。OneTimeline.swift）
    let oneTimeline = OneTimelineBook()
    /// 仕事のまとめ（職場の Claude の答えを写真・貼り付けで取り込む。2026-11-08。WorkDigest.swift）
    let workDigests = WorkDigest()
    /// 言葉の登録の候補（母艦の辞書から。押した言葉だけ登録する。2026-11-10。WordCandidates.swift）
    let wordCandidates = WordCandidateBook()
    /// 退勤の頃の知らせを用意した日（職場の行を書いた日に1回。2026-11-10。WorkDigest.swift）
    @ObservationIgnored var workDigestReminderDay = ""
    /// AI からの質問と、わかったこと帳
    let asks = AskBook()
    /// 正解帳（週に1回の答え合わせ）
    let answerKey = AnswerKey()
    /// 毎朝の「聞いて直す」（自信の低い行を10行ほど聞いて、直す・合っている・飛ばす。2026-11-07。ReviewNudge.swift）
    let reviewNudge = ReviewNudgeBox()
    /// 時計の区切りが届くまでの遅れ
    let watchDelays = WatchDelayLog()
    /// 区切りごとの騒がしさ（しきい値を実際の録音で合わせるため）
    let noiseLog = NoiseLog()
    /// 聞き間違いと思われる言葉の一覧
    let misheard = MisheardBox()
    /// 記録を探すための索引
    let searchIndex = SearchIndex()
    /// 時計が低電力モードか（時計が知らせてくる。まだ知らなければ nil）
    private(set) var watchLowPower: Bool?
    /// 録音の帳簿（抜けの地図・数の照合・毎朝の点検・電池の先回り。2026-11-06）
    let ledger = RecordingLedger()
    /// 帳のドライブへの書き込みを 150 秒まとめる（2026-11-16。強化案 83。DriveWrites.swift）
    let driveWrites = DriveWriteCoalescer()
    /// 会議モード（いま会議中なら、その会議。2026-11-06）
    var meeting: MeetingMode.Session? = MeetingMode.active
    /// 初めての人の印と、名乗った声（名前を付けるのは本人。2026-11-06）
    var newVoices = NewVoiceBox.load()
    /// 音の見張り（こもり・音割れ）を時計に知らせた時刻
    @ObservationIgnored var lastSoundAlert: [String: Date] = [:]
    /// 続けてこもっていた・割れていた区切りの数（時計の分）
    @ObservationIgnored var soundStreak: [String: Int] = [:]
    /// ほかの端末から記録が届くたびに増える（画面を出し直すため）
    private(set) var recordsVersion = 0
    let receiver = PhoneReceiver()
    /// 家の PC の下書き（「仮」。記録には保存しない・同期にも入れない。2026-11-07。Drafts.swift）
    let drafts = JobDrafts()
    /// 処理中の列。二重に走らせないよう、走っていればそれを待つ。
    private var queueTask: Task<Void, Never>?

    private let timeFormatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss"
        return f
    }()
    private let dayFormatter: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    init() {
        // iPad は人の番号を 100000 から付ける（iPhone の番号とぶつからないように）
        if UIDevice.current.userInterfaceIdiom == .pad,
           UserDefaults.standard.integer(forKey: SpeakerLabeler.idFloorKey) < 100_000 {
            UserDefaults.standard.set(100_000, forKey: SpeakerLabeler.idFloorKey)
        }
        let docs = GoogleDocs()
        self.docs = docs
        conversations = ConversationLog(docs: docs)
        let audio = AudioArchive(docs: docs)
        archive = audio
        backups = BackupKeeper(docs: docs, onWiFi: { audio.isOnWiFi })
        archive.enabled = { [weak self] in self?.audioBackupOn ?? false }
        conversations.apiKey = { [weak self] in
            guard let self, summariesOn else { return nil }
            return llmKey
        }
        conversations.isWork = { [weak self] time in self?.vocabularyContext(at: time) == .work }
        conversations.heartInfo = { [weak self] start, end in
            guard let self, let heart = await health.heartRate(from: start, to: end) else { return nil }
            // ふだんの心拍より、平均で20以上か最大で30以上高ければ「心拍が上がっていた」
            let resting = await health.restingHeartRate(before: start)
            let tense = resting.map { Double(heart.average) >= $0 + 20 || Double(heart.max) >= $0 + 30 } ?? false
            return (heart.average, heart.max, tense)
        }
        conversations.healthLine = { [weak self] dayStart in await self?.health.dayLine(dayStart) }
        conversations.placeName = { [weak self] time in await self?.places.name(at: time) }
        places.onChange = { [weak self] in self?.updateHold() }
        shopVisits.attach(self)
        PlaceAssist.shared.attach(self)  // 着いたとき・30 分いたとき（2026-11-16。強化案 88・91・104）
        HolidayNudges.shared.attach(self)  // 休日のライフログ（2026-11-21。s19。Holiday.swift）
        conversations.eventInfo = { [weak self] start, end in
            guard let event = self?.calendar.events(from: start, to: end).first, !event.title.isEmpty else { return nil }
            let detail = event.title + (event.location.map { "（場所: \($0)）" } ?? "")
                + (event.attendees.isEmpty ? "" : "（参加者: " + event.attendees.prefix(8).joined(separator: "、") + "）")
            return (event.title, detail)
        }
        conversations.dayActivities = { [weak self] day in await self?.activities(on: day) ?? [] }
        conversations.spellingHints = { [weak self] c in
            guard let self else { return [] }
            return wordStats.hints(for: c.people, limit: 15) + keywords(for: vocabularyContext(at: c.start))
        }
        conversations.movementName = { [weak self] start, end in
            guard let self else { return nil }
            let move = await motion.movement(from: start, to: end)
            // 車につないでいたなら、電車ではなく車（歩いていた・走っていたときはそちら）
            if carAudio.connected(from: start, to: end), move != .walking, move != .running, move != .cycling {
                return "車で"
            }
            return move?.label
        }
        carAudio.start()
        conversations.forgetVoices = { [weak self] ids in
            guard let self else { return }
            await speakers.forgetUnnamed(ids)
            people = await speakers.people()
        }
        recorder.onChunk = { [weak self] url in
            guard let self else { return }
            // iPhone で録った区切りも、すぐ家の PC に送っておく（2026-11-07）
            if let start = Storage.startDate(of: url) {
                // 文字になるまでの時間を測る（iPhone で録った区切りは、録り終えた時刻が届いた時刻。2026-11-07。Latency.swift）
                let end = start.addingTimeInterval(Self.duration(of: url))
                Latency.noteChunk(url.lastPathComponent, start: start, end: end, arrived: end, watch: false)
                // 車につないでいたあいだの区切りには「車内」の印（2026-11-21。s19 の 休13）
                // どのマイクで録ったか（DJI などの外付けは "external"。家の PC が場面ごとのマイクを比べる。2026-12-02。s51）
                homePC.enqueueJob(url, hints: keywords(for: vocabularyContext(at: start)),
                                  car: carAudio.connected(from: start, to: end), mic: recorder.lastChunkMic)
            }
            processQueue()
        }
        // 中断のあと戻せていない・戻せた（止めずに試し続ける。2026-11-23。Recorder.swift）
        recorder.onStall = { [weak self] reason in
            self?.message = reason
            if self?.stopAlertsOn == true, UIApplication.shared.applicationState != .active {
                // 「録音を戻す」のボタンつき（2026-11-23。s23 の 止8。S23Resume.swift）
                S23Resume.notifyPhoneStalled()
            }
        }
        recorder.onResumed = { [weak self] in
            if self?.message.hasPrefix("アラームや電話のあとで") == true || self?.message.hasPrefix("電話中です") == true {
                self?.message = ""
            }
            UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: ["phone-stopped"])
        }
        // 録音が止まらない（2026-11-23。s23。S23Resume.swift）: 知らせの「録音を戻す」（止8）・毎日の見回り（止11）・
        // 中断の練習（止15）・電話が終わったらすぐ戻す（止4。設定がオンのときだけ）
        S23Resume.resume = { [weak self] way in
            guard let self else { return }
            // 始められなかった録音（裏から始めようとして iOS に断られた）なら、ここで始める（2026-11-24。S23StartFail.swift）
            if !self.isRecording, S23StartFail.isPending() {
                Task { await self.handle(.startRecordingInApp) }
                return
            }
            self.recorder.kick(way)
        }
        S23Resume.drill = { [weak self] in await self?.recorder.drill() ?? (false, 0) }
        S23PhoneBook.dailyKick = { [weak self] in self?.recorder.kick("daily") }
        S23Calls.shared.onChange = { [weak self] inCall in
            guard let self, self.isRecording else { return }
            if inCall, self.recorder.waitingResume, S23Rec.isOn(S23Rec.callKey) {
                self.message = "電話中です。終わったらすぐ録音を戻します"
            } else if !inCall {
                if self.message.hasPrefix("電話中です") { self.message = "" }
                if S23Rec.isOn(S23Rec.callKey) { self.recorder.callEnded() }
            }
        }
        S23Calls.shared.start()
        S23PhoneBook.ensureSince()
        S23PhoneBook.scheduleDailyCheck()
        recorder.onStop = { [weak self] reason in
            self?.endLive()
            self?.isRecording = false
            self?.updateWidgets()  // 止まったことをウィジェットにも出す（2026-11-07。WidgetBridge.swift）
            self?.buttonRecordingStarted = nil
            RecordingActivity.end()
            self?.message = reason
            self?.standby.resume()
            if self?.stopAlertsOn == true, UIApplication.shared.applicationState != .active {
                Self.notify(id: "phone-stopped", title: "iPhone の録音が止まりました",
                            body: reason + " LifeLog を開いて再開してください。")
            }
        }
        live.apiKey = { [weak self] in self?.settings.groqKey }
        // ライブは iPhone 内の Haas-ja を使う（モデルを入れていなければ Groq）
        live.useHaas = { [weak self] in self?.haas.state == .ready }
        live.fixes = { [weak self] in
            guard let self else { return [] }
            return vocabulary.fixes(for: vocabularyContext(at: .now)).map { ($0.wrong, $0.right) }
        }
        live.keywords = { [weak self] in
            guard let self else { return [] }
            return keywords(for: vocabularyContext(at: .now))
        }
        pendingCount = Storage.pendingChunks().count
        receiver.onFile = { [weak self] in
            self?.pendingCount = Storage.pendingChunks().count
            self?.processQueue()
        }
        receiver.onStateChange = { [weak self] in self?.watchStatus = $0 }
        receiver.onArrival = { [weak self] url, time, stamp in
            guard let self, let start = Storage.startDate(of: url) else { return }
            let name = url.lastPathComponent
            switch PCFirst.arrival(transcribed: ledger.isTranscribed(name), pcFirst: ledger.isPCFirst(name)) {
            case .drop:
                // もう文字にした区切りが送り直されてきたら、二重に書かないよう捨てる
                try? FileManager.default.removeItem(at: url)
                return
            case .keepAudio:
                // PC から先に記録に入れた区切りの音声が、あとから届いた（版 10。PCFirst.swift）。
                // 文字にし直さず（行を二重にしない）、聞き直し・話者の確認に使えるよう音声だけ残す。届くまでの遅れは今までどおり数える
                watchDelays.received(name, ended: start.addingTimeInterval(Self.duration(of: url)), at: time,
                                     lowPower: stamp.lowPower ?? watchLowPower, cut: stamp.cut, sent: stamp.sent)
                watchDelays.processed(name)
                pcFirstAudioArrived(url, at: time)
                return
            case .normal:
                break
            }
            let ended = start.addingTimeInterval(Self.duration(of: url))
            // 低電力モードだったかは、時計が送ったときの値を先に使う（2026-11-07）
            watchDelays.received(url.lastPathComponent, ended: ended, at: time, lowPower: stamp.lowPower ?? watchLowPower,
                                 cut: stamp.cut, sent: stamp.sent)
            ledger.received(url, at: time)
            // 文字になるまでの時間を測る（時計の区切りの終わりは「名前の時刻＋音声の長さ」。2026-11-07。Latency.swift）。
            // 時計が添えた「区切った時刻・送り始めた時刻」で、時計で待った時間と受け渡しの時間も分ける
            Latency.noteChunk(url.lastPathComponent, start: start, end: ended, arrived: time, watch: true,
                              watchCut: stamp.cut, watchSent: stamp.sent)
            // 届いたらすぐ、アプリが止まっても続く転送で家の PC に送っておく（2026-11-07）。
            // 時計が家の PC にも直接送っていて、もうでき上がっていれば、その答えをすぐ使う（WatchDirect.swift）
            sendWatchChunkToPC(url, hints: keywords(for: vocabularyContext(at: start)), viaPC: stamp.viaPC,
                               sampleNoVoice: stamp.sampleNoVoice,
                               car: carAudio.connected(from: start, to: ended),
                               extras: S22Watch.queryItems(levels: stamp.levels, recExp: stamp.recExp))
            // 時計が PC に送るときのヒントも、ときどき新しくする（10分に1回まで）
            refreshWatchPCHints()
        }
        receiver.onWatchState = { [weak self] state in
            self?.noteWatchState(state)
            // 時計の最後の様子を覚える・時計を起こす・危ない時間の待機（2026-12-13。s79 の 33-6・33-12・33-15。S79Book.swift）
            self?.s79WatchState(state)
            // 時計の便りが途切れたとき・返事待ちが多いとき（2026-11-22。s21 の 守4・速2。S21Book.swift）
            self?.s21WatchState(state)
            // 時計が戻れないあいだ iPhone で録る（初めはオフ。2026-11-23。s23 の 止9。S23Resume.swift）
            self?.s23WatchState(state)
            // 時計の区切りが届かないときの立て直し（2026-11-07。WatchRescue.swift）
            self?.checkWatchDelivery(state)
        }
        receiver.onNewPerson = { [weak self] time in self?.markNewPerson(at: time) }
        receiver.onMeeting = { [weak self] on in self?.setMeeting(on) }
        // 時計で「電池優先」を切り替えた（2026-11-29。s40）
        receiver.onBatteryFirst = { [weak self] in self?.batteryFirstChanged() }
        receiver.onAsk = { [weak self] _ in self?.recentWords() ?? "" }
        setUpWatchApp()  // 時計のアプリ: 済み・聞く・時計に送る中身（2026-11-07。WatchInfo.swift）
        setUpWatchDirect()  // 時計から家の PC に直接送る設定（2026-11-07。WatchDirect.swift）
        // 時計に起こされたら、待機モードを確かめて、届いた区切りを文字にする（2026-11-06）
        receiver.onWake = { [weak self] in
            guard let self else { return }
            Tally.add("watch.wake")
            // 待機モードが止まっていたら（ほかのアプリの音や電話で切れたなど）入れ直す
            self.updateStandby()
            self.processQueue()
        }
        receiver.onWatchLowPower = { [weak self] in self?.watchLowPower = $0 }
        receiver.onWatchRecording = { [weak self] recording, at in
            guard let self else { return }
            // 時計は区切るたびに知らせてくる。しばらく知らせが無ければ通知する
            // 時計が家の PC に直接送っているあいだは、iPhone は起こされず便りが途切れて見える＝誤報になるので鳴らさない
            // （家の PC の見張りが「時計の区切りが届かない」を LINE で知らせる。2026-11-24。S23StartFail.swift）
            if recording, stopAlertsOn, !S23WatchQuiet.watchSendsDirect() {
                Self.scheduleWatchAlert(after: (at ?? .now).addingTimeInterval(Self.watchSilence))
            } else {
                Self.cancelWatchAlert()
            }
            // 黙ってよいのは、家の PC が「外の道で 30 分（仮）以内に預かった」と言っているあいだだけ（2026-11-24。s24 の 急7・取り決め C2）。
            // PC に聞き直して（5 分に 1 回まで）、答えが変わったら知らせの予約を合わせる
            if recording, stopAlertsOn {
                let seen = at ?? .now
                Task { [weak self] in
                    guard let self else { return }
                    let before = S23WatchQuiet.watchSendsDirect()
                    await S23WatchQuiet.refreshPCLast(self.homePC)
                    let after = S23WatchQuiet.watchSendsDirect()
                    guard before != after, self.stopAlertsOn else { return }
                    if after {
                        Self.cancelWatchAlert()
                    } else {
                        Self.scheduleWatchAlert(after: seen.addingTimeInterval(Self.watchSilence))
                    }
                }
            }
            guard watchRecording != recording else { return }
            watchRecording = recording
            updateStandby()
            // 時計が止まったら、待っていた iPhone の分を書ける
            processQueue()
        }
        receiver.onMark = { [weak self] time in self?.addMark(at: time) }
        receiver.onVoiceFix = { [weak self] text, at in self?.receiveVoiceFix(text, at: at) }  // 2026-11-19（s18。KnowMe.swift）
        receiver.onDrink = { at in HolidayBook.shared.addDrink(at) }  // 時計の「お酒 +1」（2026-11-21。s19 の 休30）
        receiver.onWatchResting = { [weak self] since in
            guard let self, since != watchRestingSince else { return }
            watchRestingSince = since
            // 時計が休みに入ったら、待っていた iPhone の分を書ける
            if since != nil { processQueue() }
        }
        importer.onQueued = { [weak self] in
            self?.pendingCount = Storage.pendingChunks().count
            self?.processQueue()
        }
        sync = DeviceSync(docs: docs, conversations: conversations, vocabulary: vocabulary, places: places,
                          speakers: speakers, archive: archive)
        sync.prepare = { [weak self] in await self?.prepareSync() ?? false }
        sync.peopleChanged = { [weak self] in
            guard let self else { return }
            people = await speakers.people()
            hasSelfVoice = await speakers.hasSelfVoice
        }
        sync.recordsChanged = { [weak self] in
            self?.recordsVersion += 1
            // 家の iPad から届いた行のうち、外出中の分に印を付ける（iPhone のときだけ。2026-12-05。s61。S61Away.swift）
            S61AwayBook.recordsArrived()
        }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
        // 「頼まれごとを見つけました」は、アプリを開いているときにも出す（2026-11-10。TaskBook.swift の NoticePresenter）
        UNUserNotificationCenter.current().delegate = NoticePresenter.shared
        // 知らせのボタン（「入れる」「違う」「済み」など。2026-11-10。NoticeActions.swift）
        UNUserNotificationCenter.current().setNotificationCategories(NoticeActions.categories())
        NoticeActions.handler = { [weak self] list in self?.handleNotices(list) }
        NoticeActions.drain()
        Power.start()
        // アプリが落ちた・固まった記録を受け取る（MetricKit）
        CrashWatch.shared.start()
        receiver.activate()
        // 家の PC の待ち合わせの返事ででき上がりが届いたら、取り込みを進める（版 8。2026-11-07）
        PCJobUploader.shared.setOnResult { [weak self] _ in
            Task { @MainActor in self?.processQueue() }
        }
    }

    /// 聞き分けのモデルを用意し、覚えている声を読み込む。
    func loadSpeakers() async {
        // 聞き分けのモデルの準備より先に、覚えている人を出す
        people = await speakers.people()
        hasSelfVoice = await speakers.hasSelfVoice
        do {
            try await speakers.prepare()
            // 聞き分けのモデルを替えたので、名前のある人は覚えている声のひとこまから声を取り直す
            for (id, samples) in await speakers.peopleNeedingVoices() {
                for sample in samples {
                    guard let url = await archive.playableURL(for: sample.audio) else { continue }
                    try? await speakers.teach(url, from: sample.start, to: sample.end, personID: id, pinned: false)
                }
            }
            hasSelfVoice = await speakers.hasSelfVoice
            people = await speakers.people()
        } catch {
            message = "話者の聞き分けを準備できませんでした: \(error.localizedDescription)"
        }
    }

    /// 「大事なところ」の印。前後1分の行に★を付け、1日のまとめにも出す。
    func addMark(at time: Date = .now) {
        marks.append(time)
        lastMark = time
        processQueue()
    }

    private static func scheduleWatchAlert(after date: Date) {
        // 「届いていません」を 3 つに分ける: 録るはずなのに録っていない（かもしれない）・溜めている／家の PC が預かっている・
        // 版の入れ替え中。いつもの待ちで鳴らすのは 1 つ目だけ。2 つ目は 120 分（仮）・3 つ目は 60 分（仮）便りが無いときだけ出す
        // （まったく出さないと、時計のアプリが落ちたときに気づけない）。設定を切れば、前と同じ待ち
        // （2026-12-13。s79 の 33-6。S79Rules.swift）
        let total = S79WatchGap.wait(S79WatchGapBook.kindNow(), base: watchSilence)
        let wait = date.timeIntervalSinceNow + (total - watchSilence)
        guard wait > 0 else { return }
        let content = UNMutableNotificationContent()
        content.title = "時計の録音が届いていません"
        // 待ちは s79 で延ばした分（total）。文は溜めているかで変える（2026-12-14 のレビューで #208 と合わせた）
        content.body = S78WatchHold.body(wait: total, holding: S78WatchHold.holdingNow())
        S23Notices.decorate(content, id: watchAlertID)  // 押すとどうなるかを文に（2026-11-23。s23 の 知8）
        content.sound = .default
        content.interruptionLevel = UrgentNotice.level(for: watchAlertID)  // 即時（集中モードでも出る。2026-11-07）
        UNUserNotificationCenter.current().add(UNNotificationRequest(
            identifier: watchAlertID, content: content,
            trigger: UNTimeIntervalNotificationTrigger(timeInterval: wait, repeats: false)))
    }

    private static func cancelWatchAlert() {
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: [watchAlertID])
    }

    private static func notify(id: String, title: String, body: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        content.interruptionLevel = UrgentNotice.level(for: id)  // 録音が止まった知らせは即時（2026-11-07。Push.swift）
        // 録音が止まった知らせは束ねない（いつも出す）が、1時間の数には入れる（2026-11-15。NoticeGate.swift）
        NoticeGate.add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }

    /// 声の登録で iPhone のマイクを使うあいだ、待機モードの無音を止める
    func suspendStandby() { standby.suspend() }
    func resumeStandby() { standby.resume() }

    func enrollSelf(from url: URL) async throws {
        try await speakers.enrollSelf(from: url)
        hasSelfVoice = await speakers.hasSelfVoice
        people = await speakers.people()
    }

    /// その人だけが話している録音から、新しい人を登録する。
    func registerPerson(from url: URL, name: String, context: SpeakerLabeler.Context?) async throws {
        _ = try await speakers.register(url, name: name, context: context)
        people = await speakers.people()
    }

    /// 登録済みの人に、録音した声を足す。
    func addVoice(from url: URL, to id: String) async throws {
        try await speakers.enroll(url, into: id)
        people = await speakers.people()
    }

    /// 名前を付ける・付け替える。これまでの記録とドキュメントの名前も直す。
    func renamePerson(_ id: String, to name: String) async {
        S29NHooks.rename(id, to: name, people: people)  // 答えを家の PC の「答えた組」へ（s29 の 声22。S29NBook.swift）
        let old = await speakers.name(of: id)
        await speakers.rename(id, to: name)
        await refreshLines(of: id, previousName: old)
    }

    func setContext(_ id: String, to context: SpeakerLabeler.Context?) async {
        await speakers.setContext(id, to: context)
        people = await speakers.people()
    }

    /// 同じ人だった2人をまとめる。source の行は target の名前になる。
    /// まとめる前の人と書き換えた行は merges.json に残し、人の画面から元に戻せる。
    func mergePerson(_ source: String, into target: String, automatic: Bool = false) async {
        let old = await speakers.name(of: source)
        let snapshot = await speakers.snapshot(source)
        let times = conversations.lineTimes { $0.speakerID == source }
        S29NHooks.merge(source, into: target, people: people, automatic: automatic)  // s29 の 声22
        await speakers.merge(source, into: target, now: !automatic)
        await relabel(to: target, renaming: old) { $0.speakerID == source }
        if let snapshot, source != target {
            let targetName = await speakers.name(of: target) ?? ""
            MergeLog.add(.init(date: .now, source: snapshot, sourceName: old ?? "人物\(source)", target: target,
                               targetName: targetName, lines: times,
                               automatic: automatic ? true : nil))
        }
    }

    // MARK: - まとめた人を戻す

    /// 記録してあるまとめを元に戻す。まとめる前の人（名前・声）を戻し、書き換えた行の名前も戻す。
    /// そのあと手で別の人に直した行は、そのまま。
    func undoMerge(_ record: MergeLog.Record) async {
        await speakers.revive(record.source.id, snapshot: record.source, from: record.target)
        let times = Set(record.lines)
        let target = record.target
        await relabel(to: record.source.id) { $0.speakerID == target && times.contains($0.time) }
        MergeLog.markUndone(record.id)
        hasSelfVoice = await speakers.hasSelfVoice
    }

    /// ドキュメントの版の履歴で見つけた、前は「人物N」だった行のまとまり
    struct PastMerge: Identifiable {
        /// 前の番号（「人物123」の 123）
        let id: String
        var lines: [(line: ConversationLog.Line, end: TimeInterval?)] = []
        var days: [String] = []
        var name: String { "人物\(id)" }
    }

    private static let clockFormatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss"
        return f
    }()

    private static let pastLine = try! NSRegularExpression(pattern: #"^(\d{2}:\d{2}:\d{2})  (?:★ )?\[([^\]]+)\] ?(.*)$"#)

    /// いま target の名前になっている行のうち、ドキュメントの前の版では「人物N」だった行を、N ごとに集める。
    /// まとめを記録していなかったころのまとめを戻すため。アプリの中の記録は変えない（読むだけ）。
    func findPastMerges(into target: String, progress: @escaping (String) -> Void) async -> (found: [PastMerge], note: String?) {
        guard email != nil else { return ([], "Google にログインしていないので、ドキュメントの履歴を読めません。") }
        let days = conversations.days().filter { day in
            conversations.conversations(on: day).contains { $0.lines.contains { $0.speakerID == target } }
        }
        var groups: [String: PastMerge] = [:]
        var failed = 0
        for (n, day) in days.reversed().enumerated() {
            progress("ドキュメントの履歴を読んでいます… \(n + 1) / \(days.count) 日")
            // その日の target の行を、時刻ごとに（次の行までを声の切り出しに使う）
            var byClock: [String: [(line: ConversationLog.Line, end: TimeInterval?)]] = [:]
            for c in conversations.conversations(on: day) {
                for (i, line) in c.lines.enumerated() where line.speakerID == target {
                    var end: TimeInterval?
                    if let offset = line.offset, line.audio != nil {
                        let next = c.lines[(i + 1)...].first { $0.audio == line.audio }?.offset
                        end = min(offset + 10, next ?? offset + 10)
                    }
                    byClock[Self.clockFormatter.string(from: line.time), default: []].append((line, end))
                }
            }
            let versions: [String]
            do {
                versions = try await docs.pastVersions(day: day, limit: 40)
            } catch {
                failed += 1
                continue
            }
            var found: [Date: String] = [:]
            for version in versions {
                for raw in version.components(separatedBy: .newlines) {
                    let text = raw.trimmingCharacters(in: CharacterSet(charactersIn: "\u{FEFF}\r"))
                    let range = NSRange(text.startIndex..., in: text)
                    guard let m = Self.pastLine.firstMatch(in: text, range: range),
                          let clockRange = Range(m.range(at: 1), in: text),
                          let labelRange = Range(m.range(at: 2), in: text),
                          let bodyRange = Range(m.range(at: 3), in: text) else { continue }
                    let label = String(text[labelRange])
                    guard label.hasPrefix("人物"), let number = Int(label.dropFirst(2)),
                          String(number) != target,
                          let candidates = byClock[String(text[clockRange])] else { continue }
                    let body = String(text[bodyRange])
                    // 同じ時刻の行が1つならそれ、いくつかあれば文の頭が同じもの
                    let match = candidates.count == 1 ? candidates.first
                        : candidates.first { $0.line.text.prefix(8) == body.prefix(8) }
                    guard let match, found[match.line.time] == nil else { continue }
                    found[match.line.time] = String(number)
                    groups[String(number), default: PastMerge(id: String(number))].lines.append(match)
                    if groups[String(number)]?.days.contains(day) == false { groups[String(number)]?.days.append(day) }
                }
            }
        }
        let list = groups.values.sorted { $0.lines.count > $1.lines.count }.map { group -> PastMerge in
            var g = group
            g.lines.sort { $0.line.time < $1.line.time }
            g.days.sort()
            return g
        }
        var note: String?
        if failed > 0 { note = "\(failed) 日分は履歴を読めませんでした（通信やドライブの権限）。" }
        if list.isEmpty && note == nil { note = "前の版で「人物N」だった行は見つかりませんでした。" }
        return (list, note)
    }

    /// 見つけた行を「人物N」に戻し、その行の声を録音から覚え直す。
    /// まとめた先の人の、自動で覚えた声のうち、戻した人の声に近いものは戻した人に移す（登録・手直しの声は動かさない）。
    func splitOut(_ past: PastMerge, from target: String, progress: @escaping (String) -> Void) async -> String {
        await speakers.revive(past.id, snapshot: nil, from: target)
        let times = Set(past.lines.map(\.line.time))
        await relabel(to: past.id) { $0.speakerID == target && times.contains($0.time) }
        // 長く話した行から5つまで声を取る
        var taught = 0
        let clips = past.lines.filter { $0.line.audio != nil && $0.line.offset != nil && $0.end != nil }
            .sorted { ($0.end! - $0.line.offset!) > ($1.end! - $1.line.offset!) }
        for clip in clips where taught < 5 {
            progress("声を覚え直しています… \(taught + 1) / 5")
            guard let audio = clip.line.audio, let url = await archive.playableURL(for: audio),
                  let offset = clip.line.offset, let end = clip.end, end - offset >= 2 else { continue }
            if (try? await speakers.teach(url, from: offset, to: end, personID: past.id, pinned: false)) != nil,
               await speakers.hasVoice(past.id) {
                taught += 1
            }
        }
        let moved = await speakers.moveVoices(from: target, to: past.id)
        hasSelfVoice = await speakers.hasSelfVoice
        people = await speakers.people()
        var text = "\(past.lines.count) 行を「\(past.name)」に戻しました。"
        text += taught > 0 ? "声も録音から \(taught) つ覚え直しました。" : "録音が見つからなかったので、声は覚え直していません。"
        if moved > 0 { text += "まとめた先の自動で覚えた声のうち \(moved) つを移しました。" }
        return text
    }

    /// 覚えている人が消えてしまったときに、記録に残っている名前と音声から、名前のある人と自分の声を作り直す。
    func rebuildPeople(progress: @escaping (String) -> Void) async -> String {
        do {
            progress("聞き分けの準備をしています…")
            try await speakers.prepare()
        } catch {
            return "聞き分けを準備できませんでした: \(error.localizedDescription)"
        }
        // 記録から、番号ごとの名前・場と、声を取れそうな行を集める
        var names: [String: String] = [:]
        var contexts: [String: [SpeakerLabeler.Context]] = [:]
        var clips: [String: [(line: ConversationLog.Line, end: TimeInterval)]] = [:]
        var used = Set<String>()
        for day in conversations.days() {
            for c in conversations.conversations(on: day) where c.media == nil {
                for (i, line) in c.lines.enumerated() {
                    guard let id = line.speakerID else { continue }
                    used.insert(id)
                    guard let name = line.speaker, id == SpeakerLabeler.selfID || !name.hasPrefix("人物") else { continue }
                    names[id] = name
                    if let context = places.registeredContext(at: line.time) { contexts[id, default: []].append(context) }
                    // 声を切り出すのは、同じ音声の次の行まで（最長10秒）
                    if let offset = line.offset, line.audio != nil {
                        let next = c.lines[(i + 1)...].first { $0.audio == line.audio }?.offset
                        let end = min(offset + 10, next ?? offset + 10)
                        if end - offset >= 2 { clips[id, default: []].append((line, end)) }
                    }
                }
            }
        }
        let restored = names.map { id, name -> (id: String, name: String?, context: SpeakerLabeler.Context?) in
            let list = contexts[id] ?? []
            let work = list.filter { $0 == .work }.count
            let context: SpeakerLabeler.Context? = list.isEmpty ? nil : (work * 2 > list.count ? .work : .other)
            return (id, id == SpeakerLabeler.selfID ? nil : name, context)
        }
        await speakers.restore(restored, usedIDs: used)
        // 1人につき、長く話した新しい行から5つまで声を取る
        var taught = 0
        for (n, (id, list)) in clips.sorted(by: { $0.key < $1.key }).enumerated() {
            progress("声を取り直しています… \(n + 1) / \(clips.count) 人")
            let best = list.sorted { ($0.end - ($0.line.offset ?? 0), $0.line.time) > ($1.end - ($1.line.offset ?? 0), $1.line.time) }
            var got = 0
            for clip in best where got < 5 {
                guard let audio = clip.line.audio, let url = await archive.playableURL(for: audio),
                      let offset = clip.line.offset else { continue }
                if (try? await speakers.teach(url, from: offset, to: clip.end, personID: id, pinned: false)) != nil,
                   await speakers.hasVoice(id) {
                    got += 1
                }
            }
            if got > 0 { taught += 1 }
        }
        hasSelfVoice = await speakers.hasSelfVoice
        people = await speakers.people()
        let named = restored.filter { $0.id != SpeakerLabeler.selfID }.count
        return "名前のある人 \(named) 人\(names[SpeakerLabeler.selfID] != nil ? "と自分" : "")を記録から作り直し、そのうち \(taught) 人の声を録音から取り直しました。"
    }

    /// 名前の無い声に近い、名前のある人。
    func voiceSuggestion(for id: String) async -> (id: String, name: String, distance: Float)? {
        guard let best = await speakers.closestNamed(to: id),
              let name = await speakers.name(of: best.id) else { return nil }
        return (best.id, name, best.distance)
    }

    /// 名前の無い声を、名前のある人（自分を含む）にまとめる。
    func assign(_ id: String, to target: String) async {
        if target == SpeakerLabeler.selfID {
            await mergeIntoSelf([id])
        } else {
            await mergePerson(id, into: target)
        }
    }

    /// 自分の声だった人たちを、自分にまとめる（声も覚え、記録とドキュメントの名前も「自分」に直す）。
    func mergeIntoSelf(_ ids: [String]) async {
        await speakers.ensureSelf()
        for id in ids where id != SpeakerLabeler.selfID {
            await mergePerson(id, into: SpeakerLabeler.selfID)
        }
    }

    /// 「記録に出さない」を切り替える。オンにすると、これからその人の声とされた行は書かずに「消した行」に回す。
    func setHidden(_ id: String, _ hidden: Bool) async {
        await speakers.setHidden(id, hidden)
        people = await speakers.people()
    }

    /// 「知らない人・もう聞かない」を切り替える（s29 の 声21。名前付けの山に出さない。S29NBook.swift）
    func setQuiet(_ id: String, _ quiet: Bool) async {
        await speakers.setQuiet(id, quiet)
        people = await speakers.people()
    }

    /// その人のこれまでの行を、アプリの記録とドキュメントから消す（「消した行」に30日残り、戻せる）。消した行の数を返す。
    func removeLines(of id: String) async -> Int {
        var count = 0
        for day in conversations.days() {
            let lines = conversations.conversations(on: day).flatMap(\.lines).filter { $0.speakerID == id }
            guard !lines.isEmpty else { continue }
            do {
                try await conversations.remove(lines.map { (line: $0, kind: Junk.Kind.hidden) }, day: day)
                count += lines.count
            } catch {
                message = "ドキュメントから消せませんでした（あとでもう一度）: \(error.localizedDescription)"
                break
            }
        }
        recordsVersion += 1
        placeIndexBuilt = .distantPast
        return count
    }

    /// 時間を選んで消す（2026-11-21。s20 の 次11。S20RecordViews.swift）。行はアプリの記録とドキュメントから消し、
    /// 「消した行」に 30 日残る（記録の掃除から戻せる）。手元の音声（文字にし終えた分）も消す。消した行の数を返す
    func forgetRange(day: String, from: Date, to: Date) async throws -> (lines: Int, audio: Int) {
        if let queueTask { await queueTask.value }
        let lines = conversations.conversations(on: day).flatMap(\.lines).filter { $0.time >= from && $0.time <= to }
        if !lines.isEmpty {
            try await conversations.remove(lines.map { (line: $0, kind: Junk.Kind.forgotten) }, day: day)
        }
        var audio = 0
        for file in Storage.keptAudio() {
            guard let start = Storage.startDate(of: file), start >= from, start <= to else { continue }
            if (try? FileManager.default.removeItem(at: file)) != nil { audio += 1 }
        }
        let gone = Set(lines.map { ConversationLog.docLine($0) })
        lastLines.removeAll { gone.contains($0) }
        recordsVersion += 1
        placeIndexBuilt = .distantPast
        Tally.add("s20.forget.lines", lines.count)
        return (lines.count, audio)
    }

    // MARK: - 話した場所

    /// 人ごとの話した場所と、音声ごとの場所（会話の見出しの場所から）
    struct PlaceIndex {
        var byPerson: [String: [(place: String, count: Int, last: Date)]] = [:]
        var byAudio: [String: String] = [:]
    }

    @ObservationIgnored private var placeIndexCache = PlaceIndex()
    @ObservationIgnored private var placeIndexBuilt = Date.distantPast

    /// 場所の分かる会話から、人ごとにどこで話したかをまとめる（1分は覚えておく）。
    func placeIndex() -> PlaceIndex {
        if Date.now.timeIntervalSince(placeIndexBuilt) < 60 { return placeIndexCache }
        var counts: [String: [String: (count: Int, last: Date)]] = [:]
        var byAudio: [String: String] = [:]
        for day in conversations.days() {
            for c in conversations.conversations(on: day) {
                guard let place = c.place else { continue }
                for audio in Set(c.lines.compactMap(\.audio)) { byAudio[audio] = place }
                for id in Set(c.lines.compactMap(\.speakerID)) {
                    let old = counts[id, default: [:]][place]
                    counts[id, default: [:]][place] = ((old?.count ?? 0) + 1, max(old?.last ?? .distantPast, c.start))
                }
            }
        }
        var index = PlaceIndex(byAudio: byAudio)
        for (id, places) in counts {
            index.byPerson[id] = places.map { (place: $0.key, count: $0.value.count, last: $0.value.last) }
                .sorted { ($0.count, $0.last) > ($1.count, $1.last) }
        }
        placeIndexCache = index
        placeIndexBuilt = .now
        return index
    }

    /// 声のひとこまを、その人から外す。target を渡すと、その声を target の声として覚え直す。結果の一文を返す。
    func dropSample(_ sample: SpeakerLabeler.Sample, from id: String, moveTo target: String?) async -> String {
        let url = await archive.playableURL(for: sample.audio)
        S29NHooks.drop(sample, from: id, to: target, people: people)  // s29 の 声22
        if target == SpeakerLabeler.selfID { await speakers.ensureSelf() }
        do {
            let removed = try await speakers.dropSample(sample, from: id, url: url, moveTo: target)
            people = await speakers.people()
            hasSelfVoice = await speakers.hasSelfVoice
            let targetName = target.flatMap { t in people.first { $0.id == t }?.displayName }
            var text = "ひとこまを外しました。"
            if url == nil {
                text += "録音が見つからなかったので、覚えている声はそのままです。"
            } else {
                text += removed > 0 ? "同じ声を \(removed) つ忘れました。" : "同じ声は覚えていませんでした。"
                if let targetName { text += "「\(targetName)」の声として覚え直しました。" }
            }
            return text
        } catch {
            return "外せませんでした: \(error.localizedDescription)"
        }
    }

    // MARK: - 食い違った声のひとこまを自動で外す（2026-11-05 本人決定）

    /// 「食い違った声を自動で外す」（設定。既定はオン）
    nonisolated static let autoAsideKey = "voiceAutoAside"
    /// 外そうとして外さなかった（登録・手直しの声と同じ・声が取れない）ひとこま。毎回やり直さない
    private static let asideTriedKey = "voiceAsideTried"

    /// 声のひとこまが、記録ではほかの人の行やテレビの行と重なっていたら、見直しを待たずに聞き分けから外す。
    /// 外すのは自動で覚えた声だけで、消さずに取っておく（人の画面の「聞き分けから外した声」から戻せる）。
    /// 登録・手直しの声と同じひとこまは、本人が決めた声なので触らず、見直しに残す。外した数を返す。
    @discardableResult
    func setAsideMismatched(limit: Int = 6) async -> Int {
        guard UserDefaults.standard.object(forKey: Self.autoAsideKey) as? Bool ?? true else { return 0 }
        var tried = UserDefaults.standard.stringArray(forKey: Self.asideTriedKey) ?? []
        var count = 0, attempts = 0
        for item in voiceReview() where !tried.contains(item.id) {
            guard attempts < limit else { break }
            guard let url = await archive.playableURL(for: item.sample.audio) else { continue }
            attempts += 1
            let names = item.others.map { id in people.first { $0.id == id }?.displayName ?? "人物\(id)" }
            let reason = names.isEmpty ? "テレビ・放送の行" : "「\(names.joined(separator: "」「"))」の行"
            let done = (try? await speakers.setAside(item.sample, from: item.person.id, url: url, reason: reason)) ?? false
            if done { count += 1 } else { tried.append(item.id) }
        }
        UserDefaults.standard.set(Array(tried.suffix(500)), forKey: Self.asideTriedKey)
        if count > 0 {
            people = await speakers.people()
            hasSelfVoice = await speakers.hasSelfVoice
        }
        return count
    }

    func setAsideItems(of person: String) async -> [SpeakerLabeler.SetAside] {
        await speakers.setAsideItems(of: person)
    }

    /// 本人が戻した、声の特徴だけを外した声（もう自動では外さない）
    private static let keptVoicesKey = "voiceKeptElsewhere"

    /// 自動で覚えた声のうち、その人の決めた声より、ほかの人（たいてい自分）の決めた声にずっと近いものを、
    /// 聞き分けから外して取っておく（人の画面の「聞き分けから外した声」から戻せる）。設定の「食い違った声を自動で外す」に従う。
    @discardableResult
    func setAsideOthersVoices() async -> Int {
        guard UserDefaults.standard.object(forKey: Self.autoAsideKey) as? Bool ?? true else { return 0 }
        let kept = Set(UserDefaults.standard.stringArray(forKey: Self.keptVoicesKey) ?? [])
        let count = await speakers.setAsideOthersVoices(kept: kept)
        if count > 0 {
            people = await speakers.people()
            hasSelfVoice = await speakers.hasSelfVoice
        }
        return count
    }

    /// 脇に置いたひとこまを戻す。戻したものは「このままでよい」にして、もう自動では外さない。
    func restoreAside(_ item: SpeakerLabeler.SetAside) async -> Bool {
        guard await speakers.restoreAside(item.id) else { return false }
        if !item.hasClip {
            var keptVoices = UserDefaults.standard.stringArray(forKey: Self.keptVoicesKey) ?? []
            keptVoices += item.voices.map { SpeakerLabeler.keptKey(person: item.person, added: $0.added) }
            UserDefaults.standard.set(Array(keptVoices.suffix(2000)), forKey: Self.keptVoicesKey)
        }
        var kept = UserDefaults.standard.stringArray(forKey: Self.reviewKeptKey) ?? []
        kept = Array((kept + [Self.reviewKey(item.person, item.sample)]).suffix(500))
        UserDefaults.standard.set(kept, forKey: Self.reviewKeptKey)
        people = await speakers.people()
        hasSelfVoice = await speakers.hasSelfVoice
        return true
    }

    // MARK: - 混ざった2人を分ける

    /// 分けるために声を取った行
    struct SplitClip: Identifiable {
        let line: ConversationLog.Line
        /// 再生を止める位置（同じ音声の次の行まで、最長10秒）
        let end: TimeInterval
        let embedding: [Float]
        var id: Date { line.time }
    }

    struct SplitResult {
        /// 声の近さで分けた組（行の多い順）。scattered があれば、それは1行ずつのばらばらの声を集めた組
        var groups: [[SplitClip]] = []
        var scattered: Int?
        var note: String?
    }

    /// 2つの声がこれより離れていれば、別の人らしい
    static let splitApart: Float = 0.25
    /// 声をまとめていく近さの上限（組どうしの平均の近さがこれより近い間だけまとめる）
    static let groupLimit: Float = 0.40

    /// その人の行（新しいものから limit 行まで。2秒以上のもの）の声を取り、声の近さで何人にでも分ける。記録はまだ変えない。
    func splitGroups(for id: String, limit: Int = 60, progress: @escaping (String) -> Void) async -> SplitResult {
        let candidates = splitCandidates(for: id, limit: limit)
        guard candidates.count >= 4 else {
            return SplitResult(note: "声を取れる行が少なすぎます（2秒以上話した行が4つ以上要ります）。")
        }
        do {
            try await speakers.prepare()
        } catch {
            return SplitResult(note: "聞き分けを準備できませんでした: \(error.localizedDescription)")
        }
        let clips = await embed(candidates, progress: progress)
        guard clips.count >= 4 else {
            return SplitResult(note: "声を取れませんでした（録音が手元にもドライブにも残っていない行が多い）。")
        }
        let labels = Self.voiceGroups(clips.map(\.embedding), limit: Self.groupLimit)
        var groups = Dictionary(grouping: zip(clips, labels), by: \.1).values
            .map { $0.map(\.0).sorted { $0.line.time > $1.line.time } }
            .sorted { $0.count > $1.count }
        // 1行だけの組は、まとめて「ばらばらの声」にする
        let singles = groups.filter { $0.count == 1 }.flatMap { $0 }
        groups = groups.filter { $0.count > 1 }
        var scattered: Int?
        if !singles.isEmpty {
            groups.append(singles.sorted { $0.line.time > $1.line.time })
            scattered = groups.count - 1
        }
        let real = groups.count - (scattered == nil ? 0 : 1)
        return SplitResult(groups: groups, scattered: scattered,
                           note: real <= 1 ? "はっきり分かれる声は見つかりませんでした（1人の声に聞こえます）。ばらばらの声があれば聞いて確かめてください。" : nil)
    }

    /// その人の行のうち、声を取れるもの（録音の位置があり、2秒以上）。新しい行から limit 行まで。skipping の時刻の行は除く。
    private func splitCandidates(for id: String, limit: Int,
                                 skipping: Set<Date> = []) -> [(line: ConversationLog.Line, end: TimeInterval)] {
        var candidates: [(line: ConversationLog.Line, end: TimeInterval)] = []
        for day in conversations.recordedDays() {
            for c in conversations.conversations(on: day).reversed() where c.media == nil {
                for (i, line) in c.lines.enumerated().reversed()
                where line.speakerID == id && line.media == nil && !skipping.contains(line.time) {
                    guard let offset = line.offset, let audio = line.audio else { continue }
                    let next = c.lines[(i + 1)...].first { $0.audio == audio }?.offset
                    let end = min(offset + 10, next ?? offset + 10)
                    guard end - offset >= 2 else { continue }
                    candidates.append((line, end))
                    if candidates.count >= limit { return candidates }
                }
            }
        }
        return candidates
    }

    /// 行の声の特徴を取る（録音ごとにまとめて読む。録音が無い行は外す）
    private func embed(_ candidates: [(line: ConversationLog.Line, end: TimeInterval)],
                       progress: @escaping (String) -> Void) async -> [SplitClip] {
        var clips: [SplitClip] = []
        let byAudio = Dictionary(grouping: candidates) { $0.line.audio ?? "" }
        for (n, (audio, list)) in byAudio.enumerated() {
            progress("声を調べています… \(n + 1) / \(byAudio.count) 個の録音")
            guard let url = await archive.playableURL(for: audio),
                  let embeddings = try? await speakers.embeddings(url, clips: list.map { ($0.line.offset ?? 0, $0.end) })
            else { continue }
            for (item, embedding) in zip(list, embeddings) {
                if let embedding { clips.append(SplitClip(line: item.line, end: item.end, embedding: embedding)) }
            }
        }
        return clips
    }

    nonisolated static func voiceDistance(_ a: [Float], _ b: [Float]) -> Float { 1 - zip(a, b).reduce(0) { $0 + $1.0 * $1.1 } }

    /// 声の特徴の中心（足して長さを1にしたもの）
    nonisolated static func voiceCenter(_ list: [[Float]]) -> [Float] {
        guard let first = list.first else { return [] }
        var sum = [Float](repeating: 0, count: first.count)
        for v in list { for k in sum.indices where k < v.count { sum[k] += v[k] } }
        let norm = sum.reduce(0) { $0 + $1 * $1 }.squareRoot()
        return norm > 0 ? sum.map { $0 / norm } : sum
    }

    /// 声の特徴を、近さで2つに分ける（いちばん離れた2つから始めて、中心を10回寄せ直す）。どちらかが空になれば nil。
    nonisolated static func twoGroups(_ vectors: [[Float]]) -> (labels: [Int], distance: Float)? {
        guard vectors.count >= 2 else { return nil }
        let distance = voiceDistance, center = voiceCenter
        func farthest(from v: [Float]) -> [Float] {
            vectors.max { distance(v, $0) < distance(v, $1) } ?? v
        }
        var b = farthest(from: vectors[0])
        var a = farthest(from: b)
        var labels: [Int] = []
        for _ in 0..<10 {
            labels = vectors.map { distance($0, a) <= distance($0, b) ? 0 : 1 }
            let first = zip(vectors, labels).filter { $0.1 == 0 }.map(\.0)
            let second = zip(vectors, labels).filter { $0.1 == 1 }.map(\.0)
            guard !first.isEmpty, !second.isEmpty else { return nil }
            a = center(first)
            b = center(second)
        }
        return (labels, distance(a, b))
    }

    /// 声の特徴を近さでまとめる（平均の近さでつなぐ方法。いちばん近い組どうしから順に、limit より近い間だけまとめる）。
    /// 組の番号を返す（行の多い組ほど小さい番号）。
    nonisolated static func voiceGroups(_ vectors: [[Float]], limit: Float) -> [Int] {
        var groups: [[Int]] = vectors.indices.map { [$0] }
        let d = vectors.map { a in vectors.map { b in voiceDistance(a, b) } }
        func average(_ x: [Int], _ y: [Int]) -> Float {
            var sum: Float = 0
            for i in x { for j in y { sum += d[i][j] } }
            return sum / Float(x.count * y.count)
        }
        while groups.count > 1 {
            var best: (i: Int, j: Int, d: Float)?
            for i in groups.indices {
                for j in groups.indices where j > i {
                    let v = average(groups[i], groups[j])
                    if v < (best?.d ?? .infinity) { best = (i, j, v) }
                }
            }
            guard let best, best.d < limit else { break }
            groups[best.i] += groups[best.j]
            groups.remove(at: best.j)
        }
        var labels = [Int](repeating: 0, count: vectors.count)
        for (n, g) in groups.sorted(by: { $0.count > $1.count }).enumerated() { for i in g { labels[i] = n } }
        return labels
    }

    /// 分けた組をまとめて直す。moves の組の行をそれぞれの人にし、覚えている声も移す。keep はこの人の声のまま残す組。
    func applyGroups(_ id: String, keep: [SplitClip], moves: [(clips: [SplitClip], target: String)],
                     media: [SplitClip] = [], kind: String = "テレビ") async -> String {
        var parts: [String] = []
        for move in moves where !move.clips.isEmpty && move.target != id {
            let others = keep + moves.filter { $0.target != move.target }.flatMap(\.clips)
            parts.append(await applySplit(id, keep: others.isEmpty ? keep : others, moved: move.clips, to: move.target))
        }
        if !media.isEmpty {
            parts.append(await applyMedia(id, keep: keep + moves.flatMap(\.clips), clips: media, kind: kind))
        }
        return parts.isEmpty ? "移す組がありませんでした。" : parts.joined(separator: "\n")
    }

    /// テレビ・動画などの声だった組の行を、放送の行（kind）にする。id の覚えている声から、その組に近いものを外す（だれの声にもしない）。
    func applyMedia(_ id: String, keep: [SplitClip], clips: [SplitClip], kind: String) async -> String {
        let removed = await speakers.split(id, keep: keep.map(\.embedding), moved: clips.map(\.embedding), to: nil)
        let times = Set(clips.map(\.line.time))
        let count = await markMedia(kind) { $0.speakerID == id && times.contains($0.time) }
        if count > 0 { Tally.add(S25UFeatures.tallyName("app-tv")) }  // 使った回数（2026-11-24。s25 の 大2・K5）
        people = await speakers.people()
        return "\(count) 行を「\(kind)」の行にしました。覚えていた声のうち \(removed) つを外しました。"
    }

    /// 放送の種類（夜の見分けと同じ名前）
    static let mediaKinds = ["テレビ", "動画", "ラジオ・音楽"]

    /// match に当たる行を放送の行（kind）にする。直した行の数を返す。
    func markMedia(_ kind: String, dropping name: String? = nil, only: [String]? = nil,
                   where match: (ConversationLog.Line) -> Bool) async -> Int {
        let result = await conversations.markMedia(kind, dropping: name, only: only, where: match)
        if result.count > 0 {
            placeIndexBuilt = .distantPast
            recordsVersion += 1
        }
        if let error = result.docError, DriveRetry.kind(error) == .error {
            message = "ドキュメントの行を直せませんでした（あとでやり直します）: \(error.localizedDescription)"
        }
        return result.count
    }

    /// 分けたうち moved の行を target の人にする。id の覚えている声から moved に近いものを外し、target の声として覚える。
    func applySplit(_ id: String, keep: [SplitClip], moved: [SplitClip], to target: String) async -> String {
        let removed = await speakers.split(id, keep: keep.map(\.embedding), moved: moved.map(\.embedding), to: target)
        let times = Set(moved.map(\.line.time))
        await relabel(to: target) { $0.speakerID == id && times.contains($0.time) }
        hasSelfVoice = await speakers.hasSelfVoice
        placeIndexBuilt = .distantPast
        recordsVersion += 1
        let name = await speakers.name(of: target) ?? ""
        return "\(moved.count) 行を「\(name)」にしました。覚えていた声のうち \(removed) つを外し、「\(name)」の声として覚えました。"
    }

    /// 分けたあと、まだ id のままの行（調べた行より前のもの。多くても limit 行）の声を取り、
    /// いちばん近い組が移した組で、この人の声（keep）より0.05以上近い行を、その組の人にする。直した行の数を返す。
    func reassignRest(_ id: String, keep: [SplitClip], moves: [(clips: [SplitClip], target: String)],
                      media: [SplitClip] = [], kind: String = "テレビ", limit: Int = 300,
                      progress: @escaping (String) -> Void) async -> Int {
        let seen = Set((keep + moves.flatMap(\.clips) + media).map(\.line.time))
        let clips = await embed(splitCandidates(for: id, limit: limit, skipping: seen), progress: progress)
        let keepCenter = Self.voiceCenter(keep.map(\.embedding))
        // target が nil の組は、テレビなどの声の組
        var centers: [(center: [Float], target: String?)] = moves.filter { !$0.clips.isEmpty }
            .map { (center: Self.voiceCenter($0.clips.map(\.embedding)), target: $0.target) }
        if !media.isEmpty { centers.append((center: Self.voiceCenter(media.map(\.embedding)), target: nil)) }
        var byTarget: [String: Set<Date>] = [:]
        var mediaTimes = Set<Date>()
        for clip in clips {
            guard let near = centers.min(by: { Self.voiceDistance(clip.embedding, $0.center) < Self.voiceDistance(clip.embedding, $1.center) })
            else { continue }
            let toKeep = keep.isEmpty ? Float.infinity : Self.voiceDistance(clip.embedding, keepCenter)
            guard Self.voiceDistance(clip.embedding, near.center) + 0.05 < toKeep else { continue }
            if let target = near.target {
                byTarget[target, default: []].insert(clip.line.time)
            } else {
                mediaTimes.insert(clip.line.time)
            }
        }
        var count = 0
        for (target, times) in byTarget {
            await relabel(to: target) { $0.speakerID == id && times.contains($0.time) }
            count += times.count
        }
        if !mediaTimes.isEmpty {
            let marked = mediaTimes
            count += await markMedia(kind) { $0.speakerID == id && marked.contains($0.time) }
        }
        if count > 0 {
            placeIndexBuilt = .distantPast
            recordsVersion += 1
        }
        return count
    }

    // MARK: - ほかの人の行になっている自分の声を探す（2026-11-05 本人の希望）

    struct SelfClaim {
        /// 自分の声らしい行（自分の見本に近い順）。me / own は自分・その人の見本までの近さ
        var clips: [(clip: SplitClip, me: Float, own: Float)] = []
        /// 声を取れた行の数
        var checked = 0
        var note: String?
    }

    /// 行の声が自分の声らしいか。me は自分の見本まで、own はその人の見本まで（見本が無ければ 1）。
    /// 自分の見本にはっきり近く、その人の見本より 0.12 以上近いときだけ（行の声は短いのでぶれやすく、迷うものは出さない）。
    nonisolated static func looksLikeSelf(me: Float, own: Float) -> Bool { me <= 0.38 && own - me >= 0.12 }

    /// id の人とされた行（新しいものから limit 行。2秒以上）の声を取り、自分の声らしい行を探す。記録はまだ変えない。
    func selfLikeLines(of id: String, limit: Int, progress: @escaping (String) -> Void) async -> SelfClaim {
        guard id != SpeakerLabeler.selfID else { return SelfClaim(note: "自分の行です。") }
        let banks = await speakers.voiceBanks(for: id)
        guard banks.me.count >= 3 else {
            return SelfClaim(note: "自分の声の見本が少なすぎます。「直す」→「自分の声」で、20秒の読み上げを何度か録ってください。")
        }
        let candidates = splitCandidates(for: id, limit: limit)
        guard !candidates.isEmpty else { return SelfClaim(note: "声を取れる行がありません（2秒以上話した行が要ります）。") }
        do {
            try await speakers.prepare()
        } catch {
            return SelfClaim(note: "聞き分けを準備できませんでした: \(error.localizedDescription)")
        }
        let clips = await embed(candidates, progress: progress)
        guard !clips.isEmpty else {
            return SelfClaim(note: "声を取れませんでした（録音が手元にもドライブにも残っていない行が多い）。")
        }
        var found: [(clip: SplitClip, me: Float, own: Float)] = []
        for clip in clips {
            let me = SpeakerLabeler.top3(clip.embedding, banks.me)
            let own = banks.own.isEmpty ? 1 : SpeakerLabeler.top3(clip.embedding, banks.own)
            if Self.looksLikeSelf(me: me, own: own) { found.append((clip, me, own)) }
        }
        let note = banks.own.isEmpty
            ? "この人には登録・手直しの声が無いので、自分の声との近さで探しました。▶︎で聞いて確かめてから直してください。"
            : nil
        return SelfClaim(clips: found.sorted { $0.me < $1.me }, checked: clips.count, note: note)
    }

    /// 選んだ行を「自分」の行にする（ドキュメントも直す）。声は覚え足さない（行の声は短く、迷いが混ざるため）。
    /// 直した会話は、見出しと要点を作り直す。
    func claimAsSelf(_ id: String, clips: [SplitClip]) async -> String {
        guard !clips.isEmpty else { return "選んだ行がありません。" }
        await speakers.ensureSelf()
        let times = Set(clips.map(\.line.time))
        await relabel(to: SpeakerLabeler.selfID) { $0.speakerID == id && times.contains($0.time) }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.dateFormat = "yyyy-MM-dd"
        // 日をまたぐ会話は前の日に入っているので、前の日も見る
        let days = Set(times.flatMap { [format.string(from: $0), format.string(from: $0.addingTimeInterval(-86400))] })
        for day in days {
            for c in conversations.conversations(on: day) where times.contains(where: { c.start <= $0 && $0 <= c.end }) {
                conversations.markResummarize(start: c.start, day: day)
            }
        }
        hasSelfVoice = await speakers.hasSelfVoice
        placeIndexBuilt = .distantPast
        recordsVersion += 1
        return "\(clips.count) 行を「自分」にしました。その会話の見出しと要点は、次の処理で作り直します。"
    }

    /// 自動で覚えた声のうち「自分」に近くて外した声がある人（自分の行が混ざっていそうな人）。外した数の多い順。
    struct SelfMixed: Identifiable {
        let id: String
        /// 外した、自分に近い声の数
        let count: Int
    }

    func peopleWithSelfVoices() async -> [SelfMixed] {
        let items = await speakers.setAsideItems(of: nil)
        var counts: [String: Int] = [:]
        for item in items where !item.hasClip && item.reason.contains("「\(SpeakerLabeler.selfName)」") {
            counts[item.person, default: 0] += item.voices.count
        }
        return counts.filter { $0.key != SpeakerLabeler.selfID }.sorted { $0.value > $1.value }
            .map { SelfMixed(id: $0.key, count: $0.value) }
    }

    func removePerson(_ id: String) async {
        await speakers.remove(id)
        people = await speakers.people()
    }

    func newPerson(name: String, context: SpeakerLabeler.Context?) async -> String {
        let id = await speakers.newPerson(name: name, context: context)
        people = await speakers.people()
        return id
    }

    /// 記録の行の話者を直す範囲
    enum SpeakerFix {
        /// この行だけ
        case line
        /// 同じ区切り（5分）で同じ声とされた行
        case sameVoice
        /// これまでにこの声とされたすべての行（2人を1人にまとめる）
        case everywhere
    }

    /// 記録の行の話者を直し、その行の声をその人の声として覚える。
    /// next は同じ音声の次の行（声を切り出す終わりに使う）。
    func fixSpeaker(of line: ConversationLog.Line, next: ConversationLog.Line?, to id: String,
                    scope: SpeakerFix) async {
        if id == SpeakerLabeler.selfID { await speakers.ensureSelf() }
        S29NHooks.move(line: line, next: next, to: id, everywhere: scope == .everywhere, people: people)  // s29 の 声22
        // 声を覚える。音声が手元にもドライブにも無ければ、名前だけ直す
        if let audio = line.audio, let url = await archive.playableURL(for: audio) {
            let start = line.offset ?? 0
            let end = min(start + 10, next?.offset ?? start + 10)
            try? await speakers.teach(url, from: start, to: max(end, start + 1), personID: id)
        }
        let old = line.speakerID
        // 直したことを、話者の線の学びに残す（名前のある人か、だけ）
        if old != id {
            let named = { (pid: String?) -> Bool in
                guard let pid else { return false }
                return pid == SpeakerLabeler.selfID || (self.people.first { $0.id == pid }?.isNamed ?? false)
            }
            SpeakerTuning.record(wasNamed: named(old), toNamed: named(id))
        }
        switch scope {
        case .line:
            await relabel(to: id) { $0.time == line.time && $0.text == line.text && $0.audio == line.audio }
        case .sameVoice:
            await relabel(to: id) { other in
                other.audio == line.audio
                    && (old != nil ? other.speakerID == old : other.speaker == line.speaker)
            }
        case .everywhere:
            guard let old, old != id else {
                await relabel(to: id) { $0.time == line.time && $0.text == line.text && $0.audio == line.audio }
                return
            }
            await mergePerson(old, into: id)
        }
        hasSelfVoice = await speakers.hasSelfVoice
    }

    private func relabel(to id: String, renaming: String? = nil,
                         where match: (ConversationLog.Line) -> Bool) async {
        guard let name = await speakers.name(of: id) else { return }
        let result = await conversations.relabel(to: id, name: name, renaming: renaming, where: match)
        // cancelled・通信が切れた・429 は、直しを覚えてあとでやり直すので、出さない（2026-11-16。強化案 83）
        if let error = result.docError, DriveRetry.kind(error) == .error {
            message = "ドキュメントの名前を直せませんでした（あとでやり直します）: \(error.localizedDescription)"
        }
        people = await speakers.people()
    }

    private func refreshLines(of id: String, previousName old: String?) async {
        await relabel(to: id, renaming: old) { line in
            line.speakerID == id || (line.speakerID == nil && old != nil && line.speaker == old)
        }
    }

    /// iPad で初めて同期する前に、iPad で付けた人の番号を iPad の範囲（100000〜）に付け替える。
    /// 記録の行とドキュメントの名前も直す。直しきれなければ false（同期は次の機会に）。
    private func prepareSync() async -> Bool {
        guard UIDevice.current.userInterfaceIdiom == .pad else { return true }
        let movedKey = "personIDsMoved", pendingKey = "personIDMoves"
        if !UserDefaults.standard.bool(forKey: movedKey) {
            var used = Set<String>()
            for day in conversations.days() {
                for c in conversations.conversations(on: day) {
                    for line in c.lines { if let id = line.speakerID { used.insert(id) } }
                }
            }
            let map = await speakers.moveIDsIntoRange(extra: used)
            UserDefaults.standard.set(map, forKey: pendingKey)
            UserDefaults.standard.set(true, forKey: movedKey)
        }
        guard let map = UserDefaults.standard.dictionary(forKey: pendingKey) as? [String: String], !map.isEmpty else {
            return true
        }
        for (old, new) in map.sorted(by: { $0.key < $1.key }) {
            let name = await speakers.name(of: new) ?? "人物\(new)"
            // 記録はここで直る。ドキュメントを直せなかった分は、覚えて次の機会にやり直す
            await conversations.relabel(to: new, name: name) { $0.speakerID == old }
        }
        UserDefaults.standard.removeObject(forKey: pendingKey)
        people = await speakers.people()
        return true
    }

    /// 今すぐ同期する（設定の画面から）
    func syncNow() async {
        guard email != nil else { return }
        await sync.run(force: true)
    }

    func restoreSignIn() async {
        await docs.restore()
        email = docs.signedInEmail
        processQueue()
        if speakerLabelsOn { await loadSpeakers() }
    }

    func signIn() async {
        do {
            try await docs.signIn()
            email = docs.signedInEmail
            processQueue()
        } catch {
            message = "ログインできませんでした: \(error.localizedDescription)"
        }
    }

    func signOut() {
        docs.signOut()
        email = nil
    }

    /// fromButton: アクションボタン・コントロールセンター・ショートカットなど、アプリを開かずに押されたとき。
    /// そのときは iOS の決まりで、録音を始める前に Live Activity を出す（出さないと録音が止められる）。
    /// quietFail: 始められなくても知らせない（s71。ショートカットから。呼んだ側が表に出して始め直す）
    func toggleRecording(fromButton: Bool = false, quietFail: Bool = false) async {
        defer { updateWidgets() }  // 録音を始めた・止めたら、ウィジェットにも出す（2026-11-07。WidgetBridge.swift）
        // iPad の「読むだけ」では録音を始めない（2026-11-22。s22 の 楽22。くわしい設定で切れる）
        if !isRecording && S22Device.isReader {
            message = "iPad は読むだけの形です（録音は iPhone と時計で。くわしい設定の「iPad は読むだけ」で切れます）"
            return
        }
        if isRecording {
            S23StartFail.clearPending()  // 自分で止めたら、開いたときに始める印も消す（2026-11-24）
            endLive()
            recorder.stop()
            isRecording = false
            buttonRecordingStarted = nil
            RecordingActivity.end()
            standby.resume()
            S84Book.noteStop()
            S84Book.padChanged(self)
            return
        }
        updateHold()
        let started = Date.now
        if fromButton { RecordingActivity.start(started: started) }
        do {
            message = "日本語モデルを確認中…"
            try await Transcriber.prepare()
            standby.suspend()
            try recorder.start()
            isRecording = true
            S84Book.noteStart()
            S84Book.padChanged(self)
            S23StartFail.clearPending()  // 前に始められなかった印を消す（2026-11-24）
            if fromButton { buttonRecordingStarted = started }
            message = ""
        } catch {
            RecordingActivity.end()
            standby.resume()
            // 生の英語（OSStatus error 560557684 など）は出さず、やさしい 1 行に（2026-11-24。S23StartFail.swift）
            let background = UIApplication.shared.applicationState != .active
            var why = S23StartFail.reason(error, background: background)
            // 録音中の表示（ライブアクティビティ）を出せなかったわけを足す（出せないと iOS は裏からの録音を断る。2026-12-02。s51）
            if fromButton, let problem = RecordingActivity.lastProblem {
                why += "\n録音中の表示を出せませんでした（" + problem + "）。"
            }
            message = "録音を始められませんでした: " + why
            Tally.add("s23.start.fail." + S23StartFail.code(error))
            if fromButton, quietFail {
                // ショートカットからのとき（s71）: ここでは知らせない。このあと LifeLog を表に出して始め直す。
                // それもだめだったときに .startRecordingGiveUp が知らせる
                s71QuietReason = why
                Tally.add("s71.start.bg.fail")
            } else if fromButton, stopAlertsOn {
                // 開いたら自動で始める印（30 分）。知らせを押すか「録音を始める」でも始める
                S23StartFail.markPending()
                S23StartFail.notify(reason: why)
            }
        }
    }

    /// ショートカットの「この端末の録音をオンにする」の、あきらめるとき（s71。裏からも、表に出してもだめだった）。
    /// 前からある知らせと、開いたら始める印（30 分）を出す
    private func s71GiveUp() {
        let why = s71QuietReason ?? "LifeLog が裏にいるあいだに始められませんでした。"
        s71QuietReason = nil
        Tally.add("s71.start.giveup")
        guard stopAlertsOn else { return }
        S23StartFail.markPending()
        S23StartFail.notify(reason: why)
    }

    /// ロック画面・コントロールセンター・アクションボタンからの操作
    func handle(_ action: LifeLogAction) async {
        switch action {
        case .toggleRecording: await toggleRecording(fromButton: true)
        case .startRecording: if !isRecording { await toggleRecording(fromButton: true) }
        case .stopRecording: if isRecording { await toggleRecording(fromButton: true) }
        case .startRecordingInApp:
            if !isRecording { await toggleRecording() }
            // ショートカットから裏で始められず、表に出して始められた数（s71）
            if isRecording, s71QuietReason != nil {
                s71QuietReason = nil
                Tally.add("s71.start.fg.ok")
            }
        case .startRecordingQuiet:
            s71QuietReason = nil
            if !isRecording {
                await toggleRecording(fromButton: true, quietFail: true)
                if isRecording { Tally.add("s71.start.bg.ok") }
            }
        case .startRecordingGiveUp: if !isRecording { s71GiveUp() }
        case .mark: addMark()
        }
    }

    // MARK: - ライブ

    func setLive(_ on: Bool) async {
        guard on != liveOn else { return }
        if on {
            if !isRecording {
                await toggleRecording()
                guard isRecording else { return }
                liveStartedRecording = true
            }
            live.start()
            recorder.setListener(live.listener)
            liveOn = true
        } else {
            let startedHere = liveStartedRecording
            endLive()
            if startedHere, isRecording { await toggleRecording() }
        }
    }

    /// ライブだけを止める（録音はそのまま）
    private func endLive() {
        guard liveOn else { return }
        recorder.setListener(nil)
        live.stop()
        liveOn = false
        liveStartedRecording = false
        liveAutoOff?.cancel()
        liveAutoOff = nil
    }

    /// アプリを閉じて10分たったら、ライブを自動で切る（切り忘れで電池と無料枠を使わないように）
    func appMovedToBackground() {
        RunClock.movedToBackground()  // 裏にいた時間を数える（2026-11-07。RunClock.swift）
        // まとめて書くのを待っている分を書いておく（2026-11-16。書き込み過多の直し）
        ledger.saveNow()
        conversations.saveTrashNow()
        misheard.savePending()  // 2027-01-02（s88）
        Latency.flush()
        Task { await speakers.saveNow() }
        // 帳のドライブへの書き込みも、待たずに書く（2026-11-16。強化案 83。DriveWrites.swift）
        flushDriveWrites()
        // 2026-11-16（v19）: 時計の遅れ・騒がしさの控え、送った記録、効き目の数も。鍵で守るものは裏の糸で書く
        watchDelays.saveNow()
        noiseLog.saveNow()
        diagnostics.saveNow()  // 自己点検の記録も（2026-11-22。s21 の 速5）
        DispatchQueue.global(qos: .utility).async {
            CloudLog.flush()
            Tally.flush()
        }
        // 下書き（仮）を見に行くのは、アプリが前にあるときだけ（2026-11-07。Drafts.swift）
        stopDraftPolling()
        guard liveOn, liveAutoOff == nil else { return }
        liveAutoOff = Task {
            try? await Task.sleep(for: .seconds(600))
            guard !Task.isCancelled else { return }
            liveAutoOff = nil
            await setLive(false)
        }
    }

    func appBecameActive() {
        RunClock.becameActive()
        // アラーム・電話のあとで戻せていない録音を、開いたときに今すぐ流し直す（2026-11-23。Recorder.swift）
        recorder.resumeIfInterrupted()
        // 裏から始めようとして断られた録音（30 分以内）は、開いたときに始める（2026-11-24。S23StartFail.swift）
        if !isRecording, S23StartFail.isPending() {
            Tally.add("s23.start.onOpen")
            Task { await handle(.startRecordingInApp) }
        } else {
            S84Book.opened(self)  // 家の iPad は、開いたら録り始める（2026-12-27。s84。S84HomeIPad.swift）
        }
        updateHold()
        // 開かれない知らせの見直し・時計を起こす・危ない時間の待機・3 分だけ iPhone も録る（2026-12-13。s79。S79Book.swift）
        s79OnActive()
        if email != nil { Task { await sync.run() } }
        if UIDevice.current.userInterfaceIdiom != .pad { Task { await scheduleMeetingBriefs() } }
        // 今日の「聞いて直す」（まだ選んでいなければ選ぶ。2026-11-07。ReviewNudge.swift）。朝の読み上げに数を入れるので、その前に
        prepareReviewNudge()
        morningBriefOnActive()  // 朝の「昨日と今日」（まだなら作る）と時計に送る中身（2026-11-07。MorningBrief.swift）
        Task { await mothership.refresh(homePC) }  // 母艦のやること（10分に1回まで。2026-11-09。Mothership.swift）
        payments.reloadTaps()  // ウォレットでかざした記録（2026-11-09。Payments.swift）
        scheduleWorkDigestReminder()  // 退勤の頃の「今日のまとめを取り込みましたか」（2026-11-10。WorkDigest.swift）
        Task { await payments.refreshMail(homePC) }
        Task { await appFeeds.refresh(homePC) }  // 自分の声の候補・新しさ・PLAUD との差（30分に1回まで。2026-11-12）
        Task { await S20Book.shared.refresh(homePC) }  // 確かめ待ちの列・検品表・実機の確かめ（30分に1回まで。2026-11-21。s20）
        Task { await homeFeeds.refresh(homePC) }  // 提案・PLAUD で埋めた所・話し手の疑い（30分に1回まで。2026-11-13）
        Task { await PromiseInbox.shared.refresh(self) }  // 会話のあとの約束と、その設定（5分に1回まで。2026-11-13。Promises.swift）
        Task { await refreshMothershipFeeds() }  // 週のふり返り・会う前の一枚など（30分に1回まで）とためた答えの送り（2026-11-13）
        Task { await refreshOneTimeline() }  // 今日と昨日の年表・反映の見張り・滞在の送り（2026-11-14。OneTimeline.swift）
        // 入れた施策の様子・Claude の費用・正しさの抜き取り（30分に1回まで）・見えた知らせの数・家の PC の外からの見張り・
        // 録り方の実験のその日の組（2026-11-15。強化案 36〜38・41・44・47。SettleFeeds.swift・NoticeGate.swift・PCSilence.swift）
        Task { await SettleBook.shared.refresh(homePC) }
        Task { await CheckupBook.shared.refresh(homePC) }  // 1日1分の答え合わせ・夜の繋がり探し（30分に1回まで。2026-11-16。強化案 136・137。Checkups.swift）
        Task { await PagesBook.shared.refresh(homePC) }  // 人・話題の糸・場所・決めごとのページ（30分に1回まで。2026-11-15。強化案 53〜55・61。PagesFeeds.swift）
        Task { await SummariesBook.shared.refresh(homePC) }  // 月・年のまとめと会った記録（30分に1回まで。2026-12-05。s60。S60Summaries.swift）
        Task { await NoticeGate.scanDelivered(appOpened: true) }
        Task { await checkPCSilence() }
        noteRecordingExperiment()
        MeetingLiveBook.shared.resumeIfNeeded(self)  // 会議モードの最中なら、会議の相棒と Live Activity を続ける（2026-11-15。MeetingLive.swift）
        Task { await CoachBook.shared.refresh(homePC) }  // 話し方コーチ・緊張した場面（30分に1回まで）と心拍の送り（2026-11-15。CoachTension.swift）
        Task { await sendHeartMinutesIfDue() }
        Task {
            await good.refresh(homePC)  // いいこと帳（30分に1回まで）
            updateWidgets()  // ウィジェットの今週の数（2026-11-12）
        }
        pcLinkOnActive()  // 家の PC に様子を送り、記録と直しをやり取りする（2026-11-07。PCDiag.swift）
        shopVisits.retryRecent()  // 会話がまだ文字になっていなかった立ち寄りを推測し直す（2026-11-08。ShopVisits.swift）
        startDraftPolling()  // 送ってまだの区切りの下書き（仮）を15秒ごとに見に行く（版 8。2026-11-07。Drafts.swift）
        liveAutoOff?.cancel()
        liveAutoOff = nil
        // ボタンで始めた録音の Live Activity は、古ければ出し直す（8時間で iOS に終わらせられるため）。
        // 録音していないのに残っている表示は消す。
        if isRecording, let started = buttonRecordingStarted {
            RecordingActivity.renewIfNeeded(started: started)
        } else if !isRecording {
            RecordingActivity.end()
        }
    }

    /// 溜まっている音声を古い順に処理する。
    func processQueue() {
        Task { await runQueue() }
    }

    /// processQueue と同じだが、終わるまで待つ（裏での処理用）。
    func runQueue() async {
        if let queueTask { return await queueTask.value }
        // 時計から届いた音声や裏の処理でアプリが起こされたときは、画面が出ないのでログインの復元もここでする
        if email == nil {
            await docs.restore()
            email = docs.signedInEmail
        }
        guard email != nil, queueTask == nil else { return }
        let started = Date.now
        // 裏にいても、iOS が許すあいだ（30秒ほど）は続けさせてもらう。時間が切れたら、そう知らせて終える
        // （前は時間切れの知らせを受けず、終えないまま時間が切れると iOS にアプリを終わらされることがあった。2026-11-07）
        let background = BackgroundTime("transcribe")
        // 家の PC を待った・裏にいた時間は、自分で動いた時間と分けて数える（2026-11-07。RunClock.swift）
        let clock = RunClock.begin(now: started)
        defer { diagnostics.ran(from: started, parts: RunClock.end(clock), expired: background.expired) }
        let task = Task {
            // 処理しているあいだに届いた区切りも、続けて処理する
            while await drainQueue(), !Task.isCancelled,
                  Storage.pendingChunks().contains(where: { !isActiveChunk($0) }) {}
        }
        queueTask = task
        // 裏で使える時間が終わったと言われたら、区切りの切れ目で止める
        await withTaskCancellationHandler { await task.value } onCancel: { task.cancel() }
        queueTask = nil
        pendingCount = Storage.pendingChunks().count
        // 文字起こし待ちが2時間より長く溜まっていたら、理由と一緒に知らせる
        checkStall()
        // 家の PC が長くつながらない・版が古いなら知らせる
        checkHomePC()
        // 家の PC と 6 時間やり取りできていなければ知らせる・見えた知らせを数える・録り方の実験の組（2026-11-15）
        Task { await checkPCSilence() }
        Task { await NoticeGate.scanDelivered() }
        noteRecordingExperiment()
        // 家の PC に様子（1時間に1回）を送り、記録と直し（10分に1回）をやり取りする（PC の版 7 から。2026-11-07。PCDiag.swift）
        pcLinkTick()
        // 家の PC の日をまたぐ組のうち、声がとても近い名前の無い人を自動でまとめる（1 時間に 1 回まで。2026-11-16。SamePersonAuto.swift）
        Task { await autoMergeSamePerson() }
        // アプリを開いていれば、閉じたばかりの会話の話し手を PC の声のモデルでも見比べる（2026-11-06）
        if UIApplication.shared.applicationState == .active, homePC.shouldTry {
            Task { await crossCheckDaytime() }
            // 意味で探す索引も、1時間に1回まで入れ直す（2026-11-07）
            let key = "semanticIndexedAt"
            if (UserDefaults.standard.object(forKey: key) as? Date).map({ Date.now.timeIntervalSince($0) > 3600 }) ?? true {
                UserDefaults.standard.set(Date.now, forKey: key)
                Task { await refreshSemanticIndex(limit: 1500) }
            }
        }
        background.end()
        Self.scheduleBackgroundWork()
        // 夜に充電していれば、1日分を聞き直す
        startNightlyIfTime()
        // 時計の区切りを待っている行があれば、少ししてから見直す
        if merger.hasHeld, retry == nil {
            retry = Task {
                try? await Task.sleep(for: .seconds(60))
                retry = nil
                processQueue()
            }
        }
    }

    /// 先頭の区切りが PC 待ちで止まったとき、後ろの区切り（数個まで）の答えがもうできていれば、端末の中に置いておく（r1214）
    private func keepLaterPCResults(after url: URL, in ordered: [URL]) async {
        guard homePC.shouldTry, HomePC.acceptsJobs else { return }
        let names = R1214.laterNames(after: url.lastPathComponent, in: ordered.map(\.lastPathComponent),
                                     has: { PCResults.has($0) }, skip: { self.ledger.isPCFirst($0) })
        for name in names {
            if Task.isCancelled { return }
            if case .done(let data) = await homePC.peekJob(name) {
                PCResults.save(data, name: name)
                Tally.add("r1214.job.keptLater")
            }
        }
    }

    /// 溜まっている区切りを処理する。失敗や中断で途中でやめたら false。
    private func drainQueue() async -> Bool {
        await conversations.repairBrokenLines()
        await conversations.removeFillerLines()
        await conversations.removeBlankLines()
        // 時計から家の PC に直接届いて、もう文字になっている区切りは、音声を待たずに記録に入れる（1分に1回まで。版 10。PCFirst.swift）
        await pullPCFirst()
        // 取り込んだ昔の音声は、いま録っている分のあとに回す
        let pending = Storage.pendingChunks()
        let ordered = pending.filter { !Storage.isImported($0) } + pending.filter(Storage.isImported)
        var importedDone = 0
        for url in ordered where !isActiveChunk(url) {
            // 裏で使える時間が終わったら、残りは次の機会に回す
            if Task.isCancelled { return false }
            // 取り込んだ音声は数個ずつ書き、そのあいだに届いたいまの録音を先に処理する
            if Storage.isImported(url) {
                if importedDone >= 3 { break }
                importedDone += 1
            }
            // 書いている途中で録音が終わった区切りは開けない。何度やっても同じなので脇によけて先へ進む
            guard FileManager.default.fileExists(atPath: url.path) else { continue }
            // PC から先に記録に入れた区切りの音声なら、文字にし直さずに残すだけ（版 10。PCFirst.swift）
            if ledger.isPCFirst(url.lastPathComponent) {
                pcFirstAudioArrived(url, at: .now)
                continue
            }
            guard (try? AVAudioFile(forReading: url)) != nil else {
                ledger.broken(url)
                Storage.setAside(url)
                continue
            }
            do {
                let heard = try await transcribe(url)
                ledger.transcribed(url, duration: Self.duration(of: url), lines: heard.count)
                merger.add(heard)
                if Storage.isFromWatch(url), let start = Storage.startDate(of: url) {
                    lastWatchEnd = max(lastWatchEnd, start.addingTimeInterval(Self.duration(of: url)))
                    watchDelays.processed(url.lastPathComponent)
                }
                // 文字起こしした音声は、アプリで聞き直せるよう1日だけ残す
                Storage.keep(url)
                // PC から受け取って置いておいた答えと、その区切りの「仮」は、もう要らない（2026-11-07）
                finishedChunk(url.lastPathComponent)
            } catch is PCJobDeferred {
                // 家の PC がまだ文字にしている。次の機会（時計の合図・開いたとき）に続ける。
                // PC は混んでいると新しい区切りから文字にするので、後ろの区切りの答えができていれば端末の中に置いておく
                // （次の回に PC に聞かずに使う。記録に入れる順は今までどおり録音の順。2026-12-14 のレビュー）
                await keepLaterPCResults(after: url, in: ordered)
                return false
            } catch where Self.isBrokenAudio(error) {
                // 開けても中身が途中で切れている区切り
                ledger.broken(url)
                Storage.setAside(url)
                finishedChunk(url.lastPathComponent)
            } catch {
                message = "処理に失敗しました（あとで再試行します）: \(error.localizedDescription)"
                return false
            }
            pendingCount = Storage.pendingChunks().count
        }
        if Task.isCancelled { return false }
        // 両方の区切りがそろった時間帯まで、良いほうを選んで書く
        let settled = settledUntil()
        watchDelays.dropped(merger.release(before: settled))
        guard await writeMerged() else { return false }
        // PC から先に入れた区切りの音声があとから届いていれば、話者の無い行に話者を付ける（版 10。PCFirst.swift）
        await labelPCFirstSpeakers()
        // いま書いた行に、決まり文句や連打があれば消す
        await autoClean()
        // 印の前後1分の行に★を付ける
        if !marks.isEmpty { marks = await conversations.applyMarks(marks, settled: settled) }
        // しばらく話していなければ会話を閉じて見出しを付け、前の日にはまとめを付ける。
        // まだ書いていない時間帯（録音中の区切りや、届いていない時計の区切り）に続きがあるかもしれないので、その手前で見る。
        await conversations.closeIdle(now: settled, waiting: ConversationLog.gap)
        // 閉じた会話の中で、同じ人が別の「人物N」に分かれていたらまとめる
        await consolidateSpeakers(conversations.takeClosed())
        // 初めての人の印の前後と、名乗った声を、名前を付ける候補に出す
        collectNewVoices()
        // 閉じた会話の言葉を数える（はじめは、これまでの記録を全部）
        let recentDays = wordStats.isEmpty ? conversations.days() : Array(conversations.days().suffix(2))
        wordStats.count(days: recentDays.map { ($0, conversations.conversations(on: $0)) })
        // 登録した言葉の最近の出方も数える（渡す順を決めるため。はじめと、しばらく動かしていなかったときは 14 日前まで）
        let heatDays = Array(conversations.days().suffix(wordHeat.needsCatchUp() ? WordHeat.lookBackDays : 2))
        wordHeat.count(days: heatDays.map { ($0, conversations.conversations(on: $0)) }, words: heatWords())
        // iPad と記録・登録を合わせる（まとめを書く前に、ほかの端末の会話も入れておく）
        await sync.run()
        // 声のひとこまが記録のほかの人の行と食い違っていたら、聞き分けから外す（戻せる形で）
        await setAsideMismatched()
        // 自動で覚えた声が、ほかの人（たいてい自分）の決めた声にずっと近ければ、聞き分けから外す（戻せる形で）
        await setAsideOthersVoices()
        // 1日のまとめ・人物ノート・週のまとめ・AI 向けの案内と索引は、iPhone だけが書く
        // （iPad の会話は同期で iPhone に届くので、iPhone が両方の分をまとめて書く。二重にならないように）
        if UIDevice.current.userInterfaceIdiom != .pad {
            // 見出しが無いまま1時間より長い前の会話を、1時間以内に分け直す（見出しは作り直しで付く。2026-11-09）
            let longSplits = await conversations.splitLongConversations()
            if longSplits > 0 {
                Tally.add("talk.autoSplit", longSplits)
                recordsVersion += 1
            }
            // 遅れて届いて別の会話になった区切りを、音の時刻で隣の会話につなぐ（夜に 1 回。前の会話の番号を保つ。
            // 見出しとまとめは下の作り直しで付く。2026-12-13。s79 の 33-40。S79Rules.swift）
            if S79StitchBook.dueTonight() {
                let stitched = await conversations.s79StitchLate()
                if stitched > 0 {
                    Tally.add("s79.stitch.joined", stitched)
                    recordsVersion += 1
                }
            }
            // 無料枠が足りずに見出しを作れなかった会話を、少しずつ埋める
            await conversations.fillMissingTitles()
            // 聞き間違いらしい言葉を探し、直し終わった日の見出しとまとめを作り直す
            await findMisheard()
            await resummarize()
            // 家の PC の1日のまとめがあれば、アプリのまとめの代わりにドキュメントの先頭に載せる（2026-11-10。Mothership.swift）
            await writeHomeDaySummaries()
            await conversations.writeDailySummaries(today: dayFormatter.string(from: .now))
            await conversations.writePeopleNotes()
            await conversations.writeWeeklySummary(today: dayFormatter.string(from: .now))
            await conversations.writeMonthlySummary(today: dayFormatter.string(from: .now))
            // 会議モードで録った会議は、終わったらすぐ議事録にする（充電していなくても）
            await writeMeetingMinutesNow()
            // 職場の会議の議事録（アプリを開いているか充電中のときだけ、1つずつ）
            await writePendingMinutes()
            // 仕事中と★を付けた会話から、頼まれごとを拾う
            await findTasks()
            // 夜になったら、その日の記録で合っているか分からないところを、AI が本人に聞く
            await makeQuestions()
            // ドライブを読む AI 向けの案内と索引を、中身が変わっていたら書き直す
            await updateDriveGuide()
        }
        // 1日のまとめの「やること」を、タスクの確かめ待ちに入れる（2026-11-09。前の「こんなのあったけど、どう？」をタスクにまとめた。
        // 出したことのある文は SuggestionBox が覚えていて、二度は出さない。知らせは朝の「昨日と今日」の確かめ待ちの数で）
        let recent = conversations.days().suffix(SuggestionBox.recentDays)
        _ = suggestions.collect(recent.map { (day: $0, todos: conversations.summary(on: $0)?.todos ?? []) })
        addSummaryCandidates()
        // 母艦のやることを家の PC から読み直す（10分に1回まで。2026-11-09。Mothership.swift）
        await mothership.refresh(homePC)
        // カードの利用速報メールの支払いを家の PC から読み直す（30分に1回まで。2026-11-09。Payments.swift）
        await payments.refreshMail(homePC)
        // 予定の前に、会う人と前回話したことを知らせる（iPad と二重に出さないよう iPhone だけ）
        if UIDevice.current.userInterfaceIdiom != .pad {
            await scheduleMeetingBriefs()
            // 頼まれごとを朝と夕方に知らせ、ドライブ（と PC）に写す
            await scheduleTaskReminders()
            await writeTaskBook()
            await writeAskBook()
            await writeWorkDigests()
            // ヘルスケアの終わった日を、母艦に渡すためドライブに書く
            await exportHealthIfDue()
            // 時刻つきの値（音の大きさ・イヤホン・ワークアウト・睡眠の段。s81 の 35-A4）
            await exportHealthTimesIfDue()
            // 時計の心拍と歩数の 1 分ごと（直近 24 時間）を家の PC へ（1 時間に 1 回まで。2026-11-15。強化案 52。CoachTension.swift）
            await sendHeartMinutesIfDue()
            // 位置の終わった日も、母艦に渡すためドライブに書く（2026-11-09。LocationExport.swift）
            await exportLocationIfDue()
            // 休日のライフログ: 見回りと、終わった日の「休日」のファイル（2026-11-21。s19。Holiday.swift）
            await HolidayNudges.shared.tick()
            await exportHolidayIfDue()
            // 終わった滞在と今の滞在を、15分に1回まで家の PC へ（2026-11-14。強化案 30。OneTimeline.swift）
            await sendLiveStaysIfDue()
            // 朝の「昨日と今日」（充電しない夜にも。作り終えていれば何もしない。2026-11-09。MorningBrief.swift）
            let hour = Calendar.current.component(.hour, from: .now)
            if hour >= 20 || hour < 7 { await makeMorningBriefAtNight() }
            // 人物ノートを「人物ノート」フォルダに移す（1回だけ。2026-11-09）
            if email != nil { await docs.movePersonNotesIfNeeded() }
        }
        // 前に直せなかったドキュメントの名前・テレビの行を、やり直す（記録の中はもう直っている）
        await conversations.retryDocFixes()
        // Wi-Fi なら音声をドライブに上げ、古い手元の音声を片付ける
        await archive.uploadPending()
        backupPending = archive.pendingCount
        // 検索の索引（書き換わった日だけ）と、登録の毎日の控えと、動き具合の診断。
        // 2026-11-16（v19）: 区切りのたびに今日の行を全部入れ直していたので、ここからは searchIndexEvery に 1 回まで
        //（探すときは、探す前にいつも入れ直す。AskViews.swift）
        if Date.now.timeIntervalSince(searchIndexRefreshed) >= Self.searchIndexEvery {
            searchIndexRefreshed = .now
            refreshSearchIndex()
        }
        await backups.runIfDue(signedIn: email != nil)
        // 夜に充電していれば、名前の無い声を1日1回整理する（控えができてから。iPhone だけ。2026-11-09）
        if UIDevice.current.userInterfaceIdiom != .pad { await tidyUnnamedVoicesIfDue() }
        // 2026-12-17（続きC）: 夜の整理の影の試し（数えるだけ・既定は切。家の PC の "tidyshadow" のときだけ。R1217TShadow.swift）
        if UIDevice.current.userInterfaceIdiom != .pad { await R1217TShadow.runIfDue(self) }
        // 署名の期限の前に知らせる（起動ごとに1回頼む）
        await Provisioning.scheduleRemindersOnce()
        // 前の日の抜け・壊れた区切り・自信の低い行などを、朝の通知に1行で出す
        if UIDevice.current.userInterfaceIdiom != .pad { scheduleMorningCheck() }
        // 答え合わせがたまったら、確かめたほうがよい行の線を当たる値に寄せる
        tuneFromAnswers()
        // 毎月1日に、前の月にクラウドへ送った件数・費用の目安・ドライブの使っている量を知らせる
        await CloudLog.notifyMonthlyIfDue(quota: { await self.driveQuota() })
        // 年が変わったら、前の年の分を Markdown と JSON に書き出す
        if UIDevice.current.userInterfaceIdiom != .pad { await exportIfNewYear() }
        _ = await writeDiagnostics()
        return true
    }

    /// ドライブの使っている量と上限（分からなければ nil）
    func driveQuota() async -> (used: Int64, limit: Int64?)? {
        guard email != nil else { return nil }
        return try? await docs.storageQuota()
    }

    /// ヘルスケアの終わった日を、ドライブの「LifeLog/ヘルスケア」に1日1ファイルで書く（母艦が毎朝取り込む）。
    /// iPhone だけ。止まっていた日の分も、1回に少しずつ書く。2026-11-08
    func exportHealthIfDue(now: Date = .now) async {
        guard email != nil, health.enabled, health.available, UIDevice.current.userInterfaceIdiom != .pad else { return }
        // 運動の種類を足した版（2026-11-19。s18 の 48）: 前に許可した人に、足した種類だけを 1 回聞く（開いているときだけ）
        await health.askNewReadsIfNeeded()
        var done = Set(UserDefaults.standard.stringArray(forKey: HealthExport.doneKey) ?? [])
        if HealthExport.redoOnce(&done) { UserDefaults.standard.set(done.sorted(), forKey: HealthExport.doneKey) }
        let due = HealthExport.dueDays(now: now, done: done)
        guard !due.isEmpty else { return }
        var days: [HealthExport.Day] = []
        for key in due {
            guard let start = HealthExport.dayDate(key), let day = await health.exportDay(start, key: key) else { return }
            days.append(day)
        }
        // どの日も空なら、ヘルスケアの読む許可が無いのかもしれない。書いた印は付けずに、次の機会にまた見る
        guard days.contains(where: { !$0.isEmpty }) else { return }
        for day in days {
            // ロック中でヘルスケアを読めず、せき・いびきだけの直近の日は、書かずに印も付けない（次に開いたとき書く）
            if !day.isEmpty && !HealthExport.ready(day, now: now) { break }
            if !day.isEmpty {
                guard let data = HealthExport.json(day) else { continue }
                do {
                    try await docs.uploadIfMissing(data, name: HealthExport.fileName(day.day), folder: HealthExport.folderName)
                } catch {
                    // iOS に止められただけ（cancelled）なら、エラーにしない。次の機会に続きから書く
                    if DriveRetry.kind(error) == .error {
                        diagnostics.problem("ヘルスケアをドライブに書けませんでした: \(error.localizedDescription)")
                    }
                    break
                }
            }
            done.insert(day.day)
        }
        UserDefaults.standard.set(done.sorted(), forKey: HealthExport.doneKey)
    }

    /// ヘルスケアの時刻つきの値（音の大きさ・イヤホン・ワークアウト・睡眠の段）を、終わった日ごとに書く（s81 の 35-A4。2026-12-19）。
    /// 読む許可は前からの種類だけ（新しく聞かない）。iPhone だけ。全部空の日は、ロック中かもしれないので数日待つ。
    func exportHealthTimesIfDue(now: Date = .now) async {
        guard email != nil, health.enabled, health.available, UIDevice.current.userInterfaceIdiom != .pad else { return }
        var done = Set(UserDefaults.standard.stringArray(forKey: S81HealthTimes.doneKey) ?? [])
        let due = S81HealthTimes.dueDays(now: now, done: done)
        guard !due.isEmpty else { return }
        for key in due {
            guard let start = HealthExport.dayDate(key), let day = await health.exportTimes(start, key: key) else { break }
            if S81HealthTimes.shouldWait(day, now: now) { break }
            if !day.isEmpty, let data = S81HealthTimes.json(day) {
                do {
                    try await docs.uploadIfMissing(data, name: S81HealthTimes.fileName(key), folder: HealthExport.folderName)
                } catch {
                    if DriveRetry.kind(error) == .error {
                        diagnostics.problem("ヘルスケアの時刻つきの値をドライブに書けませんでした: \(error.localizedDescription)")
                    }
                    break
                }
            }
            done.insert(key)
        }
        UserDefaults.standard.set(done.sorted(), forKey: S81HealthTimes.doneKey)
    }

    /// 位置の終わった日を、ドライブの「LifeLog/位置」に1日1ファイルで書く（母艦が取り込む）。
    /// 「どこで話したか」（場所）がオンで、iPhone のときだけ。点も立ち寄りも無い日は、書いた印だけ付ける。2026-11-09
    func exportLocationIfDue(now: Date = .now) async {
        guard email != nil, places.isOn, UIDevice.current.userInterfaceIdiom != .pad else { return }
        var done = Set(UserDefaults.standard.stringArray(forKey: LocationExport.doneKey) ?? [])
        let due = LocationExport.dueDays(now: now, done: done)
        guard !due.isEmpty else { return }
        let calendar = Calendar.current
        for key in due {
            guard let start = HealthExport.dayDate(key),
                  let end = calendar.date(byAdding: .day, value: 1, to: start) else { continue }
            let points = places.points(from: start, to: end).map { p -> LocationExport.Point in
                var named = p
                named.name = places.knownName(latitude: p.latitude, longitude: p.longitude, accuracy: p.accuracy)
                return named
            }
            let stays = shopVisits.visits.filter { $0.arrival >= start && $0.arrival < end }.map { v in
                LocationExport.Stay(start: v.arrival, end: v.departure ?? v.arrival, latitude: v.latitude, longitude: v.longitude,
                                    name: v.shownName ?? places.knownName(latitude: v.latitude, longitude: v.longitude,
                                                                          accuracy: v.accuracy))
            }
            if let data = LocationExport.json(day: key, points: points, stays: stays, dayEnd: end) {
                do {
                    try await docs.uploadIfMissing(data, name: LocationExport.fileName(key), folder: LocationExport.folderName)
                } catch {
                    if DriveRetry.kind(error) == .error {
                        diagnostics.problem("位置をドライブに書けませんでした: \(error.localizedDescription)")
                    }
                    break
                }
            }
            done.insert(key)
        }
        UserDefaults.standard.set(done.sorted(), forKey: LocationExport.doneKey)
    }

    /// 終わった日の「休日」のファイルを、ドライブの「LifeLog/休日」に 1 日 1 ファイルで書く（母艦の M1・M2 が読む）。
    /// 休みの印（dayOff）・お酒の杯数・一言・「さっきの所は〇〇？」の答え。iPhone だけ。一度書いた日は書き直さない（2026-11-21。s19）
    func exportHolidayIfDue(now: Date = .now) async {
        guard email != nil, UIDevice.current.userInterfaceIdiom != .pad else { return }
        var done = Set(UserDefaults.standard.stringArray(forKey: HolidayExport.doneKey) ?? [])
        let due = HealthExport.dueDays(now: now, done: done, first: HolidayExport.firstDay, limit: HolidayExport.perRun)
        guard !due.isEmpty else { return }
        let book = HolidayBook.shared
        for key in due {
            guard let start = HealthExport.dayDate(key),
                  let data = HolidayExport.json(day: key, why: dayOffReason(start), drinks: book.drinks, notes: book.notes,
                                                places: book.places) else { continue }
            do {
                try await docs.uploadIfMissing(data, name: HolidayExport.fileName(key), folder: HolidayExport.folderName)
            } catch {
                if DriveRetry.kind(error) == .error {
                    diagnostics.problem("休日のファイルをドライブに書けませんでした: \(error.localizedDescription)")
                }
                break
            }
            done.insert(key)
        }
        UserDefaults.standard.set(done.sorted(), forKey: HolidayExport.doneKey)
    }

    /// ヘルスケアと同じフォルダ（LifeLog/ヘルスケア）に書く。同じ名前があれば書かない（2026-11-25。s26 の 端末の合図・K2。S26ABook.swift）
    func uploadToHealthFolder(_ data: Data, name: String) async throws {
        try await docs.uploadIfMissing(data, name: name, folder: HealthExport.folderName)
    }

    /// 書き出しをドライブの「控え」に置く（同じ名前の頭のものは新しい2つだけ残す）
    func uploadExport(_ data: Data, name: String, prefix: String) async throws {
        try await docs.uploadBackup(data, name: name, prefix: prefix, keep: 2)
    }

    // MARK: - 自己点検

    /// 記録の日数と、読み込みの回数・時間、覚えている記録（自己点検に出す）
    var recordStats: (days: Int, loads: (files: Int, bytes: Int, seconds: Double), cache: (days: Int, bytes: Int)) {
        (conversations.days().count, conversations.loadStats, conversations.cacheStats)
    }

    /// 自己点検の中身を、ドライブの「診断」（iPad は「診断（iPad）」）に書く。force でなければ1時間に1回まで。結果の一文を返す。
    func writeDiagnostics(force: Bool = false) async -> String {
        guard email != nil else { return "Google にログインしていないので書けません。" }
        guard force || Date.now.timeIntervalSince(diagnostics.lastWritten ?? .distantPast) >= 3600 else { return "" }
        let name = UIDevice.current.userInterfaceIdiom == .pad ? "診断（iPad）" : "診断"
        let items = await diagnosticItems()
        let paragraphs = Self.diagnosticParagraphs(items)
        do {
            try await docs.overwrite(paragraphs, name: name)
            diagnostics.lastWritten = .now
            await writeAppStatus()
            await writeTallyFile()
            return "ドライブの「\(name)」に書きました。"
        } catch {
            return "書けませんでした: \(error.localizedDescription)"
        }
    }

    /// 数えた回数（日ごと）と、機能が実機で動いた日を、機械が読める形で「診断」の隣（同期フォルダ）に置く（FeatureProof.swift）。
    /// 数と日付だけで、会話の中身・人の名前は入れない。
    private func writeTallyFile() async {
        guard let data = FeatureProof.exportJSON() else { return }
        let key = "tallyFileID"
        let name = UIDevice.current.userInterfaceIdiom == .pad ? "tally（iPad）.json" : "tally.json"
        if let id = try? await docs.uploadSync(data, name: name, id: UserDefaults.standard.string(forKey: key)) {
            UserDefaults.standard.set(id, forKey: key)
        }
    }

    /// 家の PC（Watch-Freshness.ps1）が読む「アプリの状態（端末）.json」を同期フォルダに書く。
    /// 署名の期限が近い・記録が長く届かないときに、PC から LINE で知らせてもらうため。会話の中身・名前は入れない。
    private func writeAppStatus() async {
        let info = Bundle.main.infoDictionary
        let status = AppStatus(device: sync.deviceID,
                               kind: UIDevice.current.userInterfaceIdiom == .pad ? "iPad" : "iPhone",
                               written: .now,
                               version: (info?["CFBundleShortVersionString"] as? String ?? "?") + "（"
                                   + (info?["CFBundleVersion"] as? String ?? "?") + "）",
                               signExpires: Provisioning.expiry,
                               recording: isRecording,
                               pending: pendingCount,
                               lastProcessed: diagnostics.runs.last?.start)
        guard let data = try? status.encoded() else { return }
        let key = "appStatusFileID"
        if let id = try? await docs.uploadSync(data, name: AppStatus.fileName(device: sync.deviceID),
                                               id: UserDefaults.standard.string(forKey: key)) {
            UserDefaults.standard.set(id, forKey: key)
        }
    }

    // MARK: - 家の PC（版 7）への入口（PCDiag.swift・Push.swift・PCRecords.swift から使う。2026-11-07）

    /// 時計が録音中か（時計が知らせてくる）
    var isWatchRecording: Bool { watchRecording }
    /// 文字起こしの列が動いているか
    var isQueueRunning: Bool { queueTask != nil }

    /// 文字起こしの列が動いていれば、終わるまで待つ（記録を直す前に。書き足しと重ならないように）
    func waitForQueue() async {
        if let queueTask { await queueTask.value }
    }

    /// その日の記録を、端末間の同期と同じ形（閉じた会話だけ）で
    func recordsPayload(_ day: String) -> ConversationLog.SyncDay { conversations.syncPayload(day) }

    /// 家の PC で直した行の文を当てる（処理中なら待つ）。直した行の数
    func editTextFromPC(_ changes: [ConversationLog.TextChange], day: String) async throws -> Int {
        await waitForQueue()
        let fixed = try await conversations.editText(changes, day: day)
        if fixed > 0 { recordsVersion += 1 }
        return fixed
    }

    /// 人の一覧を読み直す（裏で起こされたときは、まだ読んでいないことがある）
    func reloadPeople() async {
        people = await speakers.people()
        hasSelfVoice = await speakers.hasSelfVoice
    }

    /// 家の PC の直しで記録が変わったので、画面を出し直す
    func recordsChangedByPC() { recordsVersion += 1 }

    /// 頼まれごと帳を、ドライブの「頼まれごと帳」ドキュメント（読む用）と、
    /// 同期フォルダの「頼まれごと帳.json」（家の PC が読む用。同期では読まない名前）に書く。
    func writeAskBookFiles(_ paragraphs: [(text: String, style: String?)], json: Data) async throws {
        try await docs.overwrite(paragraphs, name: "わかったこと帳")
        let key = "askBookFileID"
        if let id = try await docs.uploadSync(json, name: "わかったこと帳.json", id: UserDefaults.standard.string(forKey: key)) {
            UserDefaults.standard.set(id, forKey: key)
        }
    }

    /// その日の1日のまとめ（まだ無ければ nil）
    func daySummary(_ day: String) -> Summarizer.Day? { conversations.summary(on: day) }

    /// 家の PC の1日のまとめを、その日のドキュメントの先頭の「1日のまとめ」と置き換える（iPhone だけが呼ぶ。1日に1回）
    func writeHomeDaySummaries() async {
        guard summariesOn, email != nil, let summaries = mothership.export?.daySummaries, !summaries.isEmpty,
              let written = HomeSummaryLog.load() else { return }
        let today = TaskBook.dayFormat.string(from: .now)
        for summary in HomeSummaryLog.toWrite(summaries, written: written, today: today) {
            let ok = await conversations.writeHomeSummary(day: summary.day, body: summary.docBody)
            guard ok else { return }
            HomeSummaryLog.mark(summary.day, generatedAt: summary.generatedAt)
        }
    }

    /// 本人が質問に答えた会話の見出しと要点を、あとで作り直す（答えを手がかりに）
    func markResummarize(start: Date, day: String) { conversations.markResummarize(start: start, day: day) }

    func writeTaskBookFiles(_ paragraphs: [(text: String, style: String?)], json: Data) async throws {
        try await docs.overwrite(paragraphs, name: "頼まれごと帳")
        let key = "taskBookFileID"
        if let id = try await docs.uploadSync(json, name: "頼まれごと帳.json", id: UserDefaults.standard.string(forKey: key)) {
            UserDefaults.standard.set(id, forKey: key)
        }
    }

    /// 仕事のまとめを、ドライブの「仕事のまとめ」ドキュメント（読む用）と、同期フォルダの「仕事のまとめ.json」（同期では読まない名前）に書く
    func writeWorkDigestFiles(_ paragraphs: [(text: String, style: String?)], json: Data) async throws {
        try await docs.overwrite(paragraphs, name: "仕事のまとめ")
        let key = "workDigestFileID"
        if let id = try await docs.uploadSync(json, name: "仕事のまとめ.json", id: UserDefaults.standard.string(forKey: key)) {
            UserDefaults.standard.set(id, forKey: key)
        }
    }

    // MARK: - 記録の掃除

    /// その文だけの行を消す言葉
    var junkPhrases = UserDefaults.standard.stringArray(forKey: "junkPhrases") ?? [] {
        didSet { UserDefaults.standard.set(junkPhrases, forKey: "junkPhrases") }
    }
    /// 掃除の画面で残すことにした行・戻した行（自動でも消さない）
    @ObservationIgnored private var keptLines = Set(UserDefaults.standard.stringArray(forKey: "keptLines") ?? []) {
        didSet { UserDefaults.standard.set(Array(keptLines), forKey: "keptLines") }
    }
    /// 直近に書いた行（書いたすぐあとに掃除する）
    @ObservationIgnored private var recentlyWritten: [(day: String, line: ConversationLog.Line)] = []

    /// 全期間から消す候補を探す。
    func findJunk() -> [Junk.Candidate] {
        conversations.findJunk(custom: junkPhrases, flagged: unheardLines).filter { !keptLines.contains(Junk.key($0.line)) }
    }

    /// 照らし直しで「聞こえていない」と分かった行
    @ObservationIgnored private var unheardLines = Set(UserDefaults.standard.stringArray(forKey: "unheardLines") ?? []) {
        didSet { UserDefaults.standard.set(Array(unheardLines), forKey: "unheardLines") }
    }
    /// 照らし直しを済ませた音声
    @ObservationIgnored private var recheckedAudio = Set(UserDefaults.standard.stringArray(forKey: "recheckedAudio") ?? []) {
        didSet { UserDefaults.standard.set(Array(recheckedAudio), forKey: "recheckedAudio") }
    }
    /// 照らし直しの進み具合（済んだ区切り・全部の区切り）。動いていなければ nil。
    private(set) var recheckProgress: (done: Int, total: Int)?
    @ObservationIgnored private var recheckTask: Task<Void, Never>?
    private(set) var recheckResult = ""

    /// 残っている音声を iPhone の中でもう一度文字起こしし、記録の行と読みが合わない行を「聞こえていない文」にする。
    /// 手元に無い音声はドライブから取ってくる。済んだ音声は次からは飛ばす。
    func startRecheck() {
        guard recheckTask == nil else { return }
        let targets = conversations.linesByAudio().filter { !recheckedAudio.contains($0.audio) }
        recheckProgress = (0, targets.count)
        recheckResult = ""
        recheckTask = Task {
            var found = 0
            var missing = 0
            for (n, target) in targets.enumerated() {
                if Task.isCancelled { break }
                recheckProgress = (n, targets.count)
                guard let url = await archive.playableURL(for: target.audio) else {
                    missing += 1
                    continue
                }
                let start = target.lines.first?.time ?? .now
                guard let local = try? await Transcriber.transcribe(
                    url, words: keywords(for: vocabularyContext(at: start))) else { continue }
                let duration = Self.duration(of: url)
                let lines = target.lines.map { CloudTranscriber.Line(offset: $0.offset, text: $0.original ?? $0.text) }
                let ok = TranscriptCheck.agrees(lines, with: local, duration: duration)
                for (line, fine) in zip(target.lines, ok) where !fine {
                    unheardLines.insert(Junk.key(line))
                    found += 1
                }
                recheckedAudio.insert(target.audio)
            }
            recheckResult = "聞こえていない文が \(found) 行見つかりました。"
                + (missing > 0 ? "音声が残っていない区切りが \(missing) 個ありました（音声をドライブに保存する前の分など）。" : "")
            recheckProgress = nil
            recheckTask = nil
        }
    }

    func cancelRecheck() {
        recheckTask?.cancel()
    }

    /// 選んだ行を消し、選ばなかった行は今後も残す。結果を文で返す。
    func removeJunk(_ chosen: [Junk.Candidate], keeping: [Junk.Candidate]) async -> String {
        keptLines.formUnion(keeping.map { Junk.key($0.line) })
        // 書き足しと重ならないよう、処理中ならそれを待つ
        if let queueTask { await queueTask.value }
        var removed = 0
        for (day, items) in Dictionary(grouping: chosen, by: \.day).sorted(by: { $0.key < $1.key }) {
            do {
                try await conversations.remove(items.map { ($0.line, $0.kind) }, day: day)
                removed += items.count
            } catch {
                return "\(removed) 行を消したところで止まりました（もう一度押すと続きを消します）: \(error.localizedDescription)"
            }
        }
        let gone = Set(chosen.map { ConversationLog.docLine($0.line) })
        lastLines.removeAll { gone.contains($0) }
        return "\(removed) 行を、アプリとドキュメントから消しました。"
    }

    func trash() -> [Junk.TrashItem] { conversations.trash() }

    /// 外しすぎた行: 「周りの声」として外したが、2026-11-05 に直した決まりなら残っていた行（古い順）。
    /// 名前を付けた人の声、または登録した職場にいない・仕事の予定の最中でもないときの声（「いつも」にしていれば名前のある人だけ）。
    /// 「記録に出さない」にした人の声は入れない。
    func overRemoved() -> [Junk.TrashItem] {
        let named = Set(people.filter(\.isNamed).map(\.id))
        let hidden = Set(people.filter { $0.hidden == true }.map(\.id))
        let workNames = Set(places.places.filter { $0.isWork == true }.map(\.name))
        let always = officeFilter.mode == .always
        var spans: [String: [(start: Date, end: Date, place: String?)]] = [:]
        return trash().filter { item in
            guard item.kind == .background else { return false }
            if let id = item.line.speakerID, hidden.contains(id) { return false }
            if let id = item.line.speakerID, named.contains(id) { return true }
            guard !always else { return false }
            // その時にいた場所（同じ時間の会話の場所）が登録した職場か、仕事の予定の最中か
            let list = spans[item.day] ?? conversations.conversations(on: item.day).map { ($0.start, $0.end, $0.place) }
            spans[item.day] = list
            let t = item.line.time
            let place = list.first { $0.start.addingTimeInterval(-180) <= t && t <= $0.end.addingTimeInterval(180) }?.place
            let atWork = place.map { workNames.contains($0) } ?? (places.registeredContext(at: t) == .work)
            return !(atWork || calendar.context(at: t) == .work)
        }.sorted { $0.line.time < $1.line.time }
    }

    /// 外しすぎた行を、記録とドキュメントに戻す（1行ずつ。止まったら、そこまで戻した数を返す）。
    /// 戻した会話は、見出しと要点（と1日のまとめ）を作り直す。
    func restoreOverRemoved(_ items: [Junk.TrashItem], progress: @escaping (Int) -> Void) async -> (done: Int, error: String?) {
        var done = 0
        var touched: [String: Set<Date>] = [:]
        defer {
            for (day, times) in touched {
                for c in conversations.conversations(on: day) where times.contains(where: { c.start <= $0 && $0 <= c.end }) {
                    conversations.markResummarize(start: c.start, day: day)
                }
            }
            if done > 0 { recordsVersion += 1 }
        }
        for item in items {
            do {
                try await restore(item)
            } catch {
                return (done, error.localizedDescription)
            }
            done += 1
            touched[item.day, default: []].insert(item.line.time)
            progress(done)
        }
        return (done, nil)
    }

    /// 消した行を元に戻す（以後は自動でも消さない）。
    func restore(_ item: Junk.TrashItem) async throws {
        if let queueTask { await queueTask.value }
        try await conversations.restore(item)
        keptLines.insert(Junk.key(item.line))
    }

    /// いま書いた行と、それと同じ文の連打を消す。取り込んだ昔の音声の行も同じように見る。
    private func autoClean() async {
        let written = recentlyWritten
        recentlyWritten = []
        guard !written.isEmpty else { return }
        let keys = Set(written.map { Junk.key($0.line) })
        let texts = Set(written.map { Junk.normalized($0.line.text) })
        let found = conversations.findJunk(custom: junkPhrases, only: Array(Set(written.map(\.day))))
            .filter { item in
                let key = Junk.key(item.line)
                guard !keptLines.contains(key) else { return false }
                return keys.contains(key) || (item.kind == .streak && texts.contains(Junk.normalized(item.line.text)))
            }
        guard !found.isEmpty else { return }
        for (day, items) in Dictionary(grouping: found, by: \.day) {
            try? await conversations.remove(items.map { ($0.line, $0.kind) }, day: day)
        }
        let gone = Set(found.map { ConversationLog.docLine($0.line) })
        lastLines.removeAll { gone.contains($0) }
    }

    /// 記録のある日（新しい順）
    func recordedDays() -> [String] { conversations.recordedDays() }

    func conversations(on day: String) -> [ConversationLog.Conversation] { conversations.conversations(on: day) }

    /// 2026-12-17（続きC）: 夜の整理の影の試し（R1217TShadow.swift）が読むだけの入口（夜の整理と同じ数え方）
    func shadowLineCounts() -> [String: Int] { conversations.speakerLineCounts() }
    func shadowHeardTogether() -> Set<[String]> { conversations.voicesHeardTogether() }

    // MARK: - 過ごし方

    /// 作っている途中の過ごし方（同じ日を二重に作らない）
    @ObservationIgnored private var activityTasks: [String: Task<[Activity], Never>] = [:]

    /// 前に作った過ごし方（すぐ画面に出す用。録音の無い時間の予定・移動は入っていない）
    func savedActivities(on day: String) -> [Activity] { ActivityStore.load(day)?.activities ?? [] }

    /// 1日の過ごし方。閉じた会話や予定が前に作ったときと同じなら、作り直さない（rebuild で作り直す）。
    /// 録音の無い時間のカレンダーの予定と移動は、毎回足す。
    func activities(on day: String, rebuild: Bool = false) async -> [Activity] {
        if let running = activityTasks[day] { return await running.value }
        let task = Task { await makeActivities(on: day, rebuild: rebuild) }
        activityTasks[day] = task
        let result = await task.value
        activityTasks[day] = nil
        return result
    }

    private func makeActivities(on day: String, rebuild: Bool) async -> [Activity] {
        guard let dayStart = dayFormatter.date(from: day) else { return [] }
        let dayEnd = dayStart.addingTimeInterval(24 * 3600)
        let closed = conversations(on: day).filter { $0.closed && !$0.lines.isEmpty }
        let events = calendar.dayEvents(from: dayStart, to: dayEnd)
        let basis = ActivityBuilder.basis(closed, events: events)
        let key = summariesOn ? llmKey : nil
        let saved = ActivityStore.load(day)
        var recorded: [Activity]
        if !rebuild, let saved, saved.basis == basis, saved.smart || key == nil {
            recorded = saved.activities
        } else {
            let built = await ActivityBuilder.recorded(closed, events: events, previous: saved?.activities, apiKey: key)
            recorded = built.activities
            ActivityStore.save(.init(activities: recorded, basis: basis, smart: built.smart), day: day)
        }
        let until = min(dayEnd, .now)
        let trips = await motion.trips(from: dayStart, to: until).compactMap { trip in
            trip.movement.activityTitle.map { (start: trip.start, end: trip.end, title: $0) }
        }
        return ActivityBuilder.addUnrecorded(recorded, events: events, trips: trips, until: until)
    }

    // MARK: - ドライブを読む AI 向けの案内と索引

    /// 最後に案内と索引を確かめた時刻（書き直しは多くても20分に1回）
    @ObservationIgnored private var driveGuideChecked: Date = .distantPast

    /// 「00 はじめに読んでください（AI 向けの説明）」と「01 日ごとの索引」を、中身が変わっていたら書き直す。
    /// アプリの中の記録は読むだけ。日ごとのドキュメントには触らない。
    func updateDriveGuide(force: Bool = false) async {
        guard email != nil, force || Date.now.timeIntervalSince(driveGuideChecked) >= 20 * 60 else { return }
        driveGuideChecked = .now
        let days = conversations.days().filter { !conversations.conversations(on: $0).isEmpty }

        let people = self.people.filter { $0.name != nil && !$0.isSelf }.map { person in
            DriveGuide.Person(name: person.displayName, context: person.context?.label,
                              words: wordStats.topWords(for: person.displayName))
        }
        var words = DriveGuide.Words()
        for group in Vocabulary.Group.allCases {
            words.groups.append((label: group.label, words: vocabulary.words(in: group)))
        }
        words.topics = vocabulary.topics.map { (name: $0.name, words: $0.triggers + $0.words) }
        words.fixes = vocabulary.fixes.map { (wrong: $0.wrong, right: $0.right) }
        let guide = DriveGuide.guide(people: people, words: words, days: days)

        let entries = days.map { day -> DriveGuide.DayEntry in
            let list = conversations.conversations(on: day)
            let summary = conversations.summary(on: day)
            var flow = savedActivities(on: day).map(\.flowLine)
            if flow.isEmpty { flow = summary?.flow ?? [] }
            if flow.isEmpty {
                flow = list.filter { $0.closed && $0.title != nil }.map(ConversationLog.headingText)
            }
            var people: [String] = []
            var unnamed = Set<String>()
            for name in list.flatMap(\.people) {
                if name.hasPrefix("人物") { unnamed.insert(name); continue }
                if !people.contains(name) { people.append(name) }
            }
            if !unnamed.isEmpty { people.append("名前の無い人\(unnamed.count)人") }
            var places: [String] = []
            for place in list.compactMap(\.place) where !places.contains(place) { places.append(place) }
            let marked = list.reduce(0) { count, c in count + c.lines.filter { $0.marked == true }.count }
            return DriveGuide.DayEntry(day: day, flow: flow, people: people, places: places,
                                       decisions: summary?.decisions ?? [], todos: summary?.todos ?? [],
                                       conversations: list.count, marked: marked)
        }
        let index = DriveGuide.index(entries)

        let documents = [(DriveGuide.guideName, guide), (DriveGuide.indexName, index)]
        for (name, paragraphs) in documents {
            let key = "driveStamp-" + name
            let stamp = DriveGuide.stamp(paragraphs)
            guard force || UserDefaults.standard.string(forKey: key) != stamp else { continue }
            do {
                try await docs.overwrite(paragraphs, name: name, skipIfSame: !force)
                UserDefaults.standard.set(stamp, forKey: key)
            } catch {
                // 通信できないときは5分ほどしてやり直す
                driveGuideChecked = Date.now.addingTimeInterval(-15 * 60)
                return
            }
        }
    }

    // MARK: - 会話ごとの話者のまとめ直し

    /// 閉じた会話ごとに、同じ人が別の「人物N」に分かれてしまっていたらまとめる。
    /// まとめるのは、名前が無く、登録や手直しで覚えた声も無い「人物N」だけ（名前のある人どうしはまとめない）。
    /// 同じ区切り（5分）の中で別の声とされた2人は、別の人とみなしてまとめない。
    private func consolidateSpeakers(_ closed: [ConversationLog.Conversation]) async {
        guard speakerLabelsOn else { return }
        var merged = 0
        for c in closed where c.media == nil {
            let ids = Set(c.lines.compactMap(\.speakerID))
            guard ids.count >= 2 else { continue }
            var apart = Set<[String]>()
            for (_, lines) in Dictionary(grouping: c.lines.filter { $0.speakerID != nil }, by: { $0.audio ?? "" }) {
                let inChunk = Array(Set(lines.compactMap(\.speakerID)))
                for a in inChunk { for b in inChunk where a < b { apart.insert([a, b]) } }
            }
            let merges = await speakers.consolidation(among: ids, apart: apart, strictness: speakerStrictness)
            for m in merges { await mergePerson(m.source, into: m.target, automatic: true) }
            merged += merges.count
        }
        if merged > 0 { lastEngine += "・同じ人の声を \(merged) つまとめた" }
    }

    // MARK: - 名前の無い声の夜の整理（2026-11-09）

    /// 前の夜の整理の結果（自己点検に出す。数だけ）
    static let voiceTidyResultKey = "voiceTidyResult"

    /// 夜（22時〜6時）に充電していれば、1日1回、名前の無い声を整理する。
    /// - 声の特徴がとても近い（いちばん厳しい聞き分けの線より近い）名前の無い声どうしを、ふだんのまとめと同じしかたでまとめる
    ///   （記録とドキュメントの名前も直り、人の画面の「まとめた人を分け直す」から戻せる。1晩30組まで）
    /// - 記録の行が3行以下で、3日より前に聞いたきりの名前の無い声を忘れる（記録の行はそのまま。行の数に関係なく2週間で忘れるのは前から）
    /// 名前のある人・自分・登録や手直しの声がある声・手で変えた声・まとめを戻した声には触らない。
    /// その日の登録の控えができていなければ、やらない。初めての整理の前には、覚えた声のファイルを別に写しておく。
    private func tidyUnnamedVoicesIfDue() async {
        let dayKey = "voiceTidyDay"
        let today = dayFormatter.string(from: .now)
        let hour = Calendar.current.component(.hour, from: .now)
        guard speakerLabelsOn, Power.isCharging, hour >= 22 || hour < 6,
              UserDefaults.standard.string(forKey: dayKey) != today else { return }
        guard let last = backups.lastLocal, Calendar.current.isDateInToday(last), Self.keepCopyBeforeFirstTidy() else {
            Tally.add("voice.tidySkipped")
            return
        }
        UserDefaults.standard.set(today, forKey: dayKey)
        // まとめた記録のある声（まとめた先・戻した声）には触らない
        let keep = Set(MergeLog.all().flatMap { [$0.source.id, $0.target] })
        let limit = min(0.24, SpeakerLabeler.Strictness.strict.strictLimit)
        let lines = conversations.speakerLineCounts()
        let apart = conversations.voicesHeardTogether()
        guard let plan = await speakers.tidyPlan(lines: lines, apart: apart, keep: keep, limit: limit) else {
            Tally.add("voice.tidySkipped")
            return
        }
        let forgot = await speakers.forgetTidied(Set(plan.forget))
        var merged = 0
        var into = Set<String>()
        for m in plan.merges {
            if Task.isCancelled { break }
            // 決めてから手で直された声は、まとめない（この整理でまとめた先になった声は、続けてまとめてよい）
            let sourceOK = await speakers.mayTidy(m.source)
            let targetOK = await speakers.mayTidy(m.target)
            guard sourceOK, targetOK || into.contains(m.target) else { continue }
            await mergePerson(m.source, into: m.target, automatic: true)
            into.insert(m.target)
            merged += 1
        }
        // s58: iPad の人物N を、声がはっきり近い iPhone の人物N に寄せる（iPad のときだけ・戻せる。S58PeerVoices.swift）
        var peerMerged = 0
        let peerPlan = await speakers.peerMergePlan(keep: keep.union(into), apart: apart, limit: speakerStrictness.strictLimit)
        for m in peerPlan {
            if Task.isCancelled { break }
            guard await speakers.mayTidy(m.source) else { continue }
            await mergePerson(m.source, into: m.target, automatic: true)
            peerMerged += 1
        }
        merged += peerMerged
        Tally.add("s58.peerMerged", peerMerged)
        // s79: iPad の番号の人物N を、声がはっきり近い iPhone の番号の人物N に寄せる（iPhone のときだけ・戻せる）。
        // s58 の寄せは iPad の側に置いたが、この夜の整理は iPhone でしか呼ばれないので動いていなかった
        // （2026-12-13。s79 の 33-39。向きは s58 と同じ。線は s58 より厳しい。S79Rules.swift）
        var s79Merged = 0
        let s79Plan = await speakers.s79PeerMergePlan(keep: keep.union(into), apart: apart, limit: speakerStrictness.strictLimit)
        for m in s79Plan {
            if Task.isCancelled { break }
            guard await speakers.mayTidy(m.source) else { continue }
            await mergePerson(m.source, into: m.target, automatic: true)
            s79Merged += 1
        }
        merged += s79Merged
        Tally.add("s79.peerMergedPhone", s79Merged)
        people = await speakers.people()
        Tally.add("voice.tidyMerged", merged)
        Tally.add("voice.tidyForgot", forgot)
        UserDefaults.standard.set("\(Date.now.formatted(date: .abbreviated, time: .shortened))・まとめた \(merged)・忘れた \(forgot)",
                                  forKey: Self.voiceTidyResultKey)
        if merged > 0 {
            placeIndexBuilt = .distantPast
            recordsVersion += 1
        }
    }

    /// 初めての整理の前に、覚えた声のファイル（people.json）と、まとめた記録（merges.json）をそのまま写しておく。
    /// 7日で入れ替わる毎日の控えとは別に、ずっと残す。写せていれば（前に写してあれば）true。
    private static func keepCopyBeforeFirstTidy() -> Bool {
        let base = URL.applicationSupportDirectory
        let manager = FileManager.default
        let people = base.appendingPathComponent("people.json")
        let copy = base.appendingPathComponent("people-before-tidy.json")
        if manager.fileExists(atPath: copy.path) { return true }
        guard manager.fileExists(atPath: people.path) else { return false }
        let merges = base.appendingPathComponent("merges.json")
        let mergesCopy = base.appendingPathComponent("merges-before-tidy.json")
        if manager.fileExists(atPath: merges.path), !manager.fileExists(atPath: mergesCopy.path) {
            try? manager.copyItem(at: merges, to: mergesCopy)
            try? manager.copyItem(at: base.appendingPathComponent(MergeLog.tailName),
                                  to: base.appendingPathComponent("merges-before-tidy-add.jsonl"))  // 足した分（s88）
        }
        return (try? manager.copyItem(at: people, to: copy)) != nil
    }

    // MARK: - 呼ばれた名前

    // 「〇〇さん」と呼ばれたすぐあとに答えた声と、その名前は VoiceClues.swift の voiceClues で数える。

    /// 人の呼び方ではない「〇〇さん」
    private static let notNames: Set<String> = [
        "皆", "奥", "父", "母", "兄", "姉", "弟", "妹", "娘", "息子", "旦那", "店員", "運転手", "大家", "業者",
        "隣", "向こう", "相手", "先方", "担当", "客", "親御", "神", "仏", "王", "姫", "赤", "坊", "皆様",
    ]

    /// 文の中の「田中さん」「タナカくん」などの名前の部分（漢字かカタカナだけのもの）
    static func calledNames(in text: String) -> [String] {
        let string = text as CFString
        guard let tokenizer = CFStringTokenizerCreate(nil, string, CFRange(location: 0, length: CFStringGetLength(string)),
                                                      kCFStringTokenizerUnitWord, Locale(identifier: "ja_JP") as CFLocale)
        else { return [] }
        var tokens: [String] = []
        while CFStringTokenizerAdvanceToNextToken(tokenizer) != [] {
            let r = CFStringTokenizerGetCurrentTokenRange(tokenizer)
            tokens.append((text as NSString).substring(with: NSRange(location: r.location, length: r.length)))
        }
        var names: [String] = []
        for (i, token) in tokens.enumerated() {
            for suffix in ["さん", "くん", "ちゃん"] {
                var name: String?
                if token == suffix, i > 0 {
                    name = tokens[i - 1]
                } else if token.hasSuffix(suffix), token.count > suffix.count {
                    name = String(token.dropLast(suffix.count))
                }
                if let name, isNameLike(name), !names.contains(name) { names.append(name) }
            }
        }
        return names
    }

    static func isNameLike(_ s: String) -> Bool {
        guard (1...6).contains(s.count), !notNames.contains(s) else { return false }
        return s.unicodeScalars.allSatisfy { $0.properties.isIdeographic || $0 == "々" || (0x30A1...0x30FC).contains($0.value) }
    }

    // MARK: - 行の文字の手直し

    /// 記録の行の文字を直す。fix を渡すと、その「間違い→正しい」を誤変換の一覧にも足す。失敗したら理由を返す。
    func editLine(_ line: ConversationLog.Line, to text: String, addFix fix: (wrong: String, right: String)?) async -> String? {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, text != line.text else { return nil }
        // 書き足しと重ならないよう、処理中ならそれを待つ
        if let queueTask { await queueTask.value }
        do {
            try await conversations.editText([.init(line: line, text: text, confidence: 1, manual: true)],
                                             day: dayFormatter.string(from: line.time))
        } catch {
            return "直せませんでした: \(error.localizedDescription)"
        }
        if let fix {
            let group: Vocabulary.Group = vocabularyContext(at: line.time) == .work ? .work : .other
            vocabulary.addFix(wrong: fix.wrong, right: fix.right, group: group)
        }
        let old = ConversationLog.docLine(line)
        if let i = lastLines.firstIndex(of: old) {
            var edited = line
            edited.text = text
            lastLines[i] = ConversationLog.docLine(edited)
        }
        return nil
    }

    // MARK: - 検索の索引

    /// 区切りの処理のあとに索引を入れ直した時刻（入れ直しは多くても searchIndexEvery に 1 回。2026-11-16）
    @ObservationIgnored private var searchIndexRefreshed: Date = .distantPast
    private static let searchIndexEvery: TimeInterval = 15 * 60

    /// 書き換わった日だけ、検索の索引を入れ直す（話した人・文・直す前の文）。入れ直した日の数を返す。
    @discardableResult
    func refreshSearchIndex() -> Int {
        guard searchIndex.isReady else { return 0 }
        let days = conversations.days()
        var updated = 0
        for day in days {
            let stamp = conversations.modified(day)?.timeIntervalSince1970 ?? 0
            guard searchIndex.needsUpdate(day, stamp: stamp) else { continue }
            let texts = conversations.conversations(on: day).flatMap(\.lines).map { line in
                (time: line.time, text: (line.speaker ?? "") + " " + line.text + " " + (line.original ?? ""))
            }
            searchIndex.replace(day: day, stamp: stamp, texts: texts)
            updated += 1
        }
        searchIndex.remove(daysNotIn: Set(days))
        return updated
    }

    // MARK: - ドキュメント

    /// 名前のドキュメント（無ければ作る）の先頭に、見出しと本文を書く（議事録など）
    func writeDocument(heading: String, body: String, name: String) async throws {
        try await docs.insert(heading: heading, body: body, at: 1, style: "HEADING_1", day: name)
    }

    /// 議事録を作った会話に、そのドキュメントの名前を記す
    func setScene(_ scene: String, start: Date, day: String) { conversations.setScene(scene, start: start, day: day) }
    func markSpeakerDoubt(_ other: String, time: Date, day: String) { conversations.markSpeakerDoubt(other, time: time, day: day) }
    func markSpeakerDoubts(_ marks: [(other: String, time: Date)], day: String) { conversations.markSpeakerDoubts(marks, day: day) }
    /// その日の記録を最後に書き換えた時刻（意味で探す索引の入れ直しに使う。2026-11-07）
    func dayModified(_ day: String) -> Date? { conversations.modified(day) }

    func markMinutes(_ name: String, start: Date, day: String) {
        conversations.setMinutes(name, start: start, day: day)
        recordsVersion += 1
    }

    // MARK: - 言語モデル

    /// 言語モデルの呼び出しに渡すキー。Groq のキーが無くても、端末内の言語モデルが使えればその印を返す。
    var llmKey: String? {
        settings.groqKey ?? (LocalModel.isOn ? LocalModel.keyless : nil)
    }

    /// その時刻は職場か（「職場の会話は端末内で」のときに、外に出さない中身として扱う）
    func isWorkTime(_ time: Date) -> Bool { vocabularyContext(at: time) == .work }

    // MARK: - 聞き間違いかも

    /// 聞き間違いと思われる言葉の一覧
    var misheardCount: Int { misheard.open.count }

    /// 聞き間違いの言葉を直す。everywhere なら直近30日のその言葉を含む行すべて、でなければ見つけた行だけ。
    /// 直した会話は、あとで見出しと要点・1日のまとめを作り直す。結果の一文を返す。
    func fixMisheard(_ suspect: MisheardBox.Suspect, to right: String, everywhere: Bool, addFix: Bool) async -> String {
        // 書き足しと重ならないよう、処理中ならそれを待つ
        if let queueTask { await queueTask.value }
        let refs = everywhere ? misheardOccurrences(of: suspect.wrong) : suspect.refs
        var byDay: [String: [ConversationLog.TextChange]] = [:]
        for ref in refs {
            guard let line = currentLine(ref), line.text.contains(suspect.wrong) else { continue }
            byDay[ref.day, default: []].append(.init(line: line, text: line.text.replacingOccurrences(of: suspect.wrong, with: right),
                                                     confidence: 1, manual: true))
        }
        var fixed = 0
        for (day, changes) in byDay.sorted(by: { $0.key < $1.key }) {
            do {
                fixed += try await conversations.editText(changes, day: day)
            } catch {
                recordsVersion += 1
                return "途中で直せなくなりました（\(fixed) 行は直しました）: \(error.localizedDescription)"
            }
        }
        if addFix, let first = refs.first {
            let group: Vocabulary.Group = vocabularyContext(at: first.time) == .work ? .work : .other
            vocabulary.addFix(wrong: suspect.wrong, right: right, group: group)
        }
        misheard.settle(suspect.id, as: .fixed)
        recordsVersion += 1
        return "\(fixed) 行を「\(right)」に直しました。" + (addFix ? "誤変換の一覧にも足しました。" : "")
    }

    /// 見出しと要点を作り直す会話の数と、1日のまとめを作り直す日の数
    func resummarizeCounts() -> (conversations: Int, days: Int) { conversations.resummarizeCounts() }

    /// 手で直した会話の見出しと要点、その日の1日のまとめを作り直す。force でなければ、聞き間違いの一覧に言葉が残っている日は飛ばす
    /// （期限の日数を入れたときは、その日数より新しい行が残っている日だけ飛ばす。2026-12-17。MisheardExpiry.swift）。
    /// まとめを書くのは iPhone だけ（iPad で直した会話は、同期で iPhone に届いてから作り直す）。
    @discardableResult
    func resummarize(force: Bool = false) async -> Int {
        guard UIDevice.current.userInterfaceIdiom != .pad else { return 0 }
        let skipping = force ? [] : MisheardRules.skippingDays(misheard.open, now: .now, days: MisheardSettings.expireDays)
        let done = await conversations.resummarize(today: dayFormatter.string(from: .now), skipping: skipping)
        if done > 0 { recordsVersion += 1 }
        return done
    }

    /// 直す前と後の文から、変わったところ（間違い→正しい）を取り出す。誤変換の一覧に足せそうなときだけ返す。
    static func changedPart(from old: String, to new: String) -> (wrong: String, right: String)? {
        let a = Array(old), b = Array(new)
        var prefix = 0
        while prefix < min(a.count, b.count), a[prefix] == b[prefix] { prefix += 1 }
        var suffix = 0
        while suffix < min(a.count, b.count) - prefix, a[a.count - 1 - suffix] == b[b.count - 1 - suffix] { suffix += 1 }
        // 1文字だけの違いは、前後の1文字を含めて言葉にする（1文字の置き換えはほかの文まで変えてしまうため）
        while a.count - suffix - prefix < 2 {
            if prefix > 0 { prefix -= 1 } else if suffix > 0 { suffix -= 1 } else { break }
        }
        let wrong = String(a[prefix..<(a.count - suffix)])
        let right = String(b[prefix..<(b.count - suffix)])
        guard (2...12).contains(wrong.count), !right.isEmpty, right.count <= 16, wrong != right else { return nil }
        return (wrong, right)
    }

    // MARK: - 夜の聞き直し

    /// 最後に聞き直した結果（画面に出す）
    private(set) var nightlyResult = UserDefaults.standard.string(forKey: "nightlyResult") ?? "" {
        didSet { UserDefaults.standard.set(nightlyResult, forKey: "nightlyResult") }
    }
    /// 聞き直しの進み具合（済んだ区切り・全部の区切り）。動いていなければ nil。
    private(set) var nightlyProgress: (done: Int, total: Int)?

    /// 充電中に、手元に残っている音声（1日分）を聞き直し、良くなった行だけ差し替える。
    /// 1. その日に出た名前・話題・予定を全部ヒントにして、端末内でもう一度聞き取る
    /// 2. Haas-ja で書けていなかった区切り（電池優先・家の PC に届かなかったときなど）は、Haas-ja で書き直し、
    ///    端末内の聞き取りに前より合う行だけ差し替える
    /// 3. 確からしさの低い行は、その日の言葉をヒントに言語モデルで直す（2つの聞き取りを見比べる）
    /// 手で直した行は変えない。差し替えた行の元の文は「直す前」として残る。
    func runNightly(force: Bool = false) async {
        guard nightlyProgress == nil, email != nil, force || Power.isCharging else { return }
        // 二重に走らせないよう、待つ前に「動いている」にする
        nightlyProgress = (0, 0)
        defer { nightlyProgress = nil }
        if let queueTask { await queueTask.value }
        // 家の PC の多数決（3つのモデル）で書けた区切りは、端末で聞き直さない（2026-11-09。7日で1,321行を聞き直して、
        // 書き直したのが0行だったため。「夜の聞き直し」の画面の「PC で書けた区切りも聞き直す」で前のように）
        let all = Self.nightRecheckAll
        let waiting = conversations.linesByAudio().filter { item in
            Storage.keptAudio(named: item.audio) != nil && !NightlyRecheck.isNightDone(item.audio)
                && !item.audio.hasSuffix("-i.m4a") && (all || !NightlyRecheck.isEnsembleDone(item.audio))
        }
        // 言語モデルに頼む回数が今夜の上限に達していたら、端末の外の言語モデルに頼む区切りは次の夜に回す
        // （2026-11-07。NightBudget。端末の中の言語モデルで直す職場の区切りなどは、そのまま聞き直す）
        let targets = NightBudget.left() > 0 ? waiting : waiting.filter { !nightNeedsBudget(lines: $0.lines) }
        if targets.isEmpty, !waiting.isEmpty {
            if force {
                nightlyResult = "今夜は言語モデルに頼む回数の上限（\(NightBudget.perNight) 回）に達したので、残りの \(waiting.count) 区切りは次の夜に聞き直します。"
            }
            return
        }
        guard !targets.isEmpty else {
            if force { nightlyResult = "聞き直す音声がありません（聞き直していない1日分の音声が手元にありません。家の PC で書けた区切りは聞き直しません）。" }
            notePCNightly(done: true)  // 聞き直す音声が無い＝夜の処理は済んだ（家の PC への様子。2026-11-07）
            // 聞き直す区切りが無い夜も、あとのことは1晩に1回する（2026-11-09。前は聞き直す区切りがある夜だけだった）
            let night = TaskBook.dayFormat.string(from: Date.now.addingTimeInterval(-12 * 3600))
            if force || UserDefaults.standard.string(forKey: Self.nightlyTailKey) != night {
                UserDefaults.standard.set(night, forKey: Self.nightlyTailKey)
                await nightlyTail()
            }
            return
        }
        nightlyProgress = (0, targets.count)
        var changedLines = 0
        var processed = 0
        var hints: [String: [String]] = [:]
        // 言語モデルに頼む前の区切り（同じ日・職場かどうかが同じものを、合わせて5分までまとめて1回で頼む。2026-11-07。NightBudget）
        var batch: [NightItem] = []
        var batchSeconds: TimeInterval = 0
        /// まとめのために、今夜の1回分を先に取ってあるか
        var batchReserved = false
        /// 記録に書けなかったので、ここで止めた
        var stopped = false
        /// s75: 家の PC の Whisper が GPU に戻るのを待った回数（この聞き直しで）
        var whisperWaits = 0
        for (n, target) in targets.enumerated() {
            if Task.isCancelled { break }
            nightlyProgress = (n, targets.count)
            guard let url = Storage.keptAudio(named: target.audio) else { continue }
            let lines = target.lines.filter { $0.checked != true }
            guard !lines.isEmpty else {
                NightlyRecheck.markNightDone(target.audio)
                processed += 1
                continue
            }
            let context = vocabularyContext(at: lines[0].time)
            let work = context == .work
            let duration = Self.duration(of: url)
            // まとめに足せない区切り（日・職場かどうかが違う・合わせて5分を超える）なら、先にまとめを頼んで当てる
            if let open = batch.first,
               open.day != target.day || open.work != work || !NightBudget.fits(batch: batchSeconds, adding: duration) {
                let result = await flushNightBatch(batch, reserved: batchReserved)
                batch = []
                batchSeconds = 0
                batchReserved = false
                changedLines += result.changed
                processed += result.done
                if !result.ok {
                    stopped = true
                    break
                }
            }
            // 新しいまとめを端末の外の言語モデルに頼むときは、先に今夜の1回分を取る（取れなければ、この区切りは次の夜に）
            if batch.isEmpty, !batchReserved, nightNeedsBudget(lines: lines) {
                guard NightBudget.take() else { continue }
                batchReserved = true
            }
            let words: [String]
            if let known = hints[target.day] { words = known } else { words = await dayHints(target.day, context: context) }
            hints[target.day] = words
            guard let local = try? await Transcriber.transcribe(url, words: words) else { continue }
            // 行ごとの時間（同じ音声の次の行まで）と、その時間の端末内の聞き取り
            let all = target.lines
            let spans = lines.map { line -> (start: TimeInterval, end: TimeInterval) in
                let start = line.offset ?? 0
                let next = all.first { ($0.offset ?? 0) > start }?.offset ?? duration
                return (start, max(next, start + 0.5))
            }
            let heard = spans.map { span in
                local.filter { $0.offset >= span.start - 1 && $0.offset < span.end + 1 }.map(\.text).joined()
            }
            var texts = lines.map(\.text)
            var confidence = lines.map(\.confidence)
            // 家の PC の多数決で書けていない区切り（外にいて PC に届かなかった・iPhone の Haas-ja で書いたなど）は、
            // PC の3つのモデルでその日の言葉をヒントに書き直す。ほぼ同じ読みのモデルが多い（確からしさ 0.66 以上）行だけ差し替える。
            // 端末内で何も聞き取れていなかった行は、もっと確かなとき（0.85 以上）だけ
            var ensembleDone = NightlyRecheck.isEnsembleDone(target.audio)
            let doneDuringDay = ensembleDone
            var pcAnswer: [HomePC.Line]?
            if !ensembleDone, homePC.shouldTry {
                let noisyChunk = lines.contains { $0.noisy == true }
                pcAnswer = try? await homePC.transcribe(url, local: local, hints: words, noisy: noisyChunk)
                // s75: 家の PC が「Whisper はまだ」（GPU の空き待ち・夜の割り当てから戻している途中）と答えたら、少し待って
                // もう一度だけ聞く（1 回の聞き直しで whisperRetryLimit 回まで）。戻っていれば、下の多数決の書き直しに進む。
                // まだなら、今までどおり軽いモデルの答えのまま進める（docs/s75-whisper-gpu-wait.md）
                if pcAnswer != nil,
                   NightlyRecheck.shouldAskAgain(whisperPending: homePC.whisperPending, asked: whisperWaits) {
                    whisperWaits += 1
                    Tally.add("night.whisperWait")
                    try? await Task.sleep(for: .seconds(NightlyRecheck.whisperRetryWait))
                    if let again = try? await homePC.transcribe(url, local: local, hints: words, noisy: noisyChunk) {
                        pcAnswer = again
                    }
                }
            }
            if let pc = pcAnswer, homePC.engineCount > 1 {
                ensembleDone = true
                NightlyRecheck.markEnsembleDone(target.audio)
                // 同じ時間をもう1台（iPhone と時計）でも録っていれば、食い違った行はその音声の文も票にする（2026-11-06）
                let voted = await addOtherMicVotes(pc, audio: url, hints: words)
                for i in lines.indices {
                    let inSpan = voted.filter { $0.offset >= spans[i].start - 0.5 && $0.offset < spans[i].end - 0.2 }
                    let text = inSpan.map(\.text).joined()
                    guard !text.isEmpty, text != texts[i] else { continue }
                    let sure = inSpan.compactMap(\.confidence).min() ?? 0
                    guard sure >= (heard[i].isEmpty ? 0.85 : 0.66) else { continue }
                    var fixed = text
                    for fix in vocabulary.fixes(for: context) {
                        fixed = CorrectionGuard.replacing(fixed, wrong: fix.wrong, right: fix.right)
                    }
                    guard Self.mayRewrite(lines[i].text, fixed, sure: sure) else { continue }
                    texts[i] = fixed
                    confidence[i] = (sure * 100).rounded() / 100
                }
            }
            // 昼に多数決で書いた区切りでも、食い違った行は、会話の相手の名前とその前の話を渡して PC でもう一度聞く。
            // 昼は区切りが届いた順に書くので、相手の名前や後から出た言葉を知らずに聞いている。前より確かになった行だけ差し替える
            if doneDuringDay, homePC.shouldTry, homePC.engineCount > 1 {
                let unsure = lines.indices.filter {
                    texts[$0] == lines[$0].text && (confidence[$0] ?? 1) < HomePC.cloudVoteBelow
                }
                if let first = unsure.first {
                    let talk = conversations(on: target.day).first { c in c.lines.contains { $0.audio == target.audio } }
                    let people = (talk?.people ?? []).filter { !$0.hasPrefix("人物") && $0 != SpeakerLabeler.selfName }
                    let before = (talk?.lines ?? []).filter { $0.time < lines[first].time && $0.media == nil }
                        .suffix(8).map(\.text).joined()
                    if let again = try? await homePC.transcribe(url, segments: unsure.map { spans[$0] }, hints: people + words,
                                                                previous: before.isEmpty ? nil : String(before.suffix(200))) {
                        for i in unsure {
                            let inSpan = again.filter { $0.offset >= spans[i].start - 0.5 && $0.offset < spans[i].end - 0.2 }
                            let text = inSpan.map(\.text).joined()
                            guard !text.isEmpty, text != texts[i] else { continue }
                            let sure = inSpan.compactMap(\.confidence).min() ?? 0
                            guard sure >= max(0.66, (confidence[i] ?? 0) + 0.1) else { continue }
                            var fixed = text
                            for fix in vocabulary.fixes(for: context) {
                                fixed = CorrectionGuard.replacing(fixed, wrong: fix.wrong, right: fix.right)
                            }
                            guard Self.mayRewrite(lines[i].text, fixed, sure: sure) else { continue }
                            texts[i] = fixed
                            confidence[i] = (sure * 100).rounded() / 100
                        }
                    }
                }
            }
            if !ensembleDone, !NightlyRecheck.isHaasDone(target.audio) {
                var redo: [CloudTranscriber.Line]?
                if homePC.shouldTry { redo = (try? await homePC.transcribe(url, local: local))?.map(\.cloudLine) }
                if redo == nil, haas.isUsable { redo = try? await haas.transcribe(url, local: local) }
                if let redo {
                    for i in lines.indices {
                        let text = redo.filter { ($0.offset ?? -1) >= spans[i].start - 0.5 && ($0.offset ?? -1) < spans[i].end - 0.2 }
                            .map(\.text).joined()
                        guard !text.isEmpty, text != texts[i], !heard[i].isEmpty,
                              let newScore = TranscriptCheck.similarity(text, heard[i]) else { continue }
                        let oldScore = TranscriptCheck.similarity(lines[i].original ?? lines[i].text, heard[i]) ?? 0
                        if newScore >= oldScore + 0.15 {
                            var fixed = text
                            for fix in vocabulary.fixes(for: context) {
                                fixed = CorrectionGuard.replacing(fixed, wrong: fix.wrong, right: fix.right)
                            }
                            guard Self.mayRewrite(lines[i].text, fixed, sure: newScore) else { continue }
                            texts[i] = fixed
                            confidence[i] = (newScore * 100).rounded() / 100
                        }
                    }
                }
            }
            // 確からしさの低い行と、書き直した行は、その日の言葉をヒントに言語モデルで直す。
            // 区切りが短いので、続く区切りとまとめてから1回で頼む（flushNightBatch。2026-11-07）
            batch.append(NightItem(day: target.day, audio: target.audio, lines: lines, texts: texts, confidence: confidence,
                                   heard: heard, words: words, work: work, seconds: duration))
            batchSeconds += duration
        }
        if !stopped, !batch.isEmpty || batchReserved {
            let result = await flushNightBatch(batch, reserved: batchReserved)
            changedLines += result.changed
            processed += result.done
        }
        Tally.add("night.changed", changedLines)
        nightlyResult = "\(Date.now.formatted(date: .abbreviated, time: .shortened)) に \(processed) 区切りを聞き直し、\(changedLines) 行を直しました。"
            + (processed < waiting.count ? "（残りは次の充電中に続けます）" : "")
            + (NightBudget.left() == 0 && processed < waiting.count
               ? "今夜は言語モデルに頼む回数の上限（\(NightBudget.perNight) 回）に達しました。" : "")
        notePCNightly(done: processed >= waiting.count)  // 夜の処理を済ませた日（家の PC への様子。2026-11-07）
        UserDefaults.standard.set(TaskBook.dayFormat.string(from: Date.now.addingTimeInterval(-12 * 3600)), forKey: Self.nightlyTailKey)
        await nightlyTail()
    }

    /// 夜の聞き直しで、家の PC の多数決で書けた区切りも聞き直すか（2026-11-09 から初めはオフ）
    static let nightRecheckAllKey = "nightRecheckAll"
    static var nightRecheckAll: Bool { UserDefaults.standard.bool(forKey: nightRecheckAllKey) }
    private static let nightlyTailKey = "nightlyTailNight"

    /// 夜の聞き直しのあとにすること。聞き直す区切りが無い夜も1晩に1回（2026-11-09）
    private func nightlyTail() async {
        // 家の PC の別の種類のモデルで、話者と場面を見比べる（2026-11-06）
        await crossCheckWithPC()
        // 精度の物差し（答え合わせの行を今の設定で文字にし直して測る）と、自分向けのモデルの材料を PC に渡す
        await measureAccuracy()
        await sendPersonalSamples()
        // 意味で探す索引を、変わった日だけ入れ直す（2026-11-07）
        await refreshSemanticIndex()
        await makeMorningBriefAtNight()  // 朝の「昨日と今日」を作る（2026-11-07。MorningBrief.swift）
    }

    /// 夜の聞き直しで、この区切りの直しを端末の外の言語モデルに頼むか（今夜の回数に数えるもの。2026-11-07。NightBudget）。
    /// 誤変換の直しがオフ・キーが無い・端末の中の言語モデルで直すとき（職場の会話は端末内で、など）は数えない
    private func nightNeedsBudget(lines: [ConversationLog.Line]) -> Bool {
        guard correctionOn, let key = llmKey, let first = lines.first(where: { $0.checked != true }) else { return false }
        let work = vocabularyContext(at: first.time) == .work
        return !Summarizer.$sensitive.withValue(work) { Summarizer.usesLocal(apiKey: key) }
    }

    /// まとめた区切りの直しを、言語モデルに1回で頼んでから記録に当てる（2026-11-07。NightBudget）。
    /// reserved は、今夜の1回分を先に取ってあるか（頼まなかったら戻す）。まとめはどれも同じ日・職場かどうかが同じ。
    /// 記録に書けなかったら ok は false（その区切りは聞き直し済みにせず、次の機会にやり直す）
    private func flushNightBatch(_ batch: [NightItem], reserved: Bool) async -> (changed: Int, done: Int, ok: Bool) {
        var items = batch
        var asked = false
        if let first = items.first, correctionOn, let key = llmKey {
            let picks = NightBudget.picks(items)
            let local = Summarizer.$sensitive.withValue(first.work) { Summarizer.usesLocal(apiKey: key) }
            if !picks.isEmpty, local || reserved {
                asked = !local
                let inputs = picks.map { items[$0.item].texts[$0.line] }
                let others = picks.map { items[$0.item].heard[$0.line] }
                let words = first.words
                let work = first.work
                let fixed = try? await Summarizer.$sensitive.withValue(work, operation: {
                    try await Summarizer.correct(inputs, keywords: words, previous: nil, alternatives: others, apiKey: key)
                })
                if let fixed {
                    for (k, pick) in picks.enumerated() where k < fixed.count && !fixed[k].isEmpty {
                        items[pick.item].texts[pick.line] = fixed[k]
                    }
                }
            }
        }
        if reserved, !asked { NightBudget.giveBack() }
        if asked { Tally.add("night.asked") }
        guard let day = items.first?.day else { return (0, 0, true) }
        var changes: [ConversationLog.TextChange] = []
        for item in items {
            for i in item.lines.indices where item.texts[i] != item.lines[i].text {
                // となりの行の分まで入った書き換えは使わない（同じ文が二重になり、元の言葉が消える。2026-12-25。CorrectionGuard.swift）
                let others = item.texts.indices.filter { $0 != i }.map { item.texts[$0] }
                if CorrectionGuard.spills(old: item.lines[i].text, new: item.texts[i], others: others) {
                    Tally.add("night.spill")
                    continue
                }
                changes.append(ConversationLog.TextChange(line: item.lines[i], text: item.texts[i], confidence: item.confidence[i],
                                                          manual: false, by: "夜の聞き直し"))
            }
        }
        var changed = 0
        if !changes.isEmpty {
            // 書き足しと重ならないよう、処理中ならそれを待つ
            if let queueTask { await queueTask.value }
            do {
                changed = try await conversations.editText(changes, day: day)
            } catch {
                return (0, 0, false)
            }
        }
        for item in items {
            NightlyRecheck.markNightDone(item.audio)
            Tally.add("night.lines", item.lines.count)
        }
        return (changed, items.count, true)
    }

    /// 2つの言語モデルの直しを見比べる（2026-11-06）。直した行は、もう片方もほぼ同じに直したか、
    /// ほかの音声認識の文（alternatives）にほぼ合うときだけ使い、そうでなければ元の文に戻す
    nonisolated static func agreedFixes(original: [String], first: [String], second: [String], alternatives: [String]) -> [String] {
        original.indices.map { i in
            guard first[i] != original[i], !first[i].isEmpty else { return first[i] }
            if MultiModel.similarity(first[i], second[i]) >= 0.8 { return first[i] }
            if i < alternatives.count, !alternatives[i].isEmpty,
               alternatives[i].components(separatedBy: " ／ ").contains(where: { MultiModel.similarity(first[i], $0) >= 0.8 }) {
                return first[i]
            }
            return original[i]
        }
    }

    /// 自動の書き換え（夜の聞き直しなど）で使ってよいか（2026-11-06）。
    /// 3割より多く変わる書き換えは、前の文がほとんど無い（3文字以下）か、新しい聞き取りがとても確か（0.85 以上）なときだけ。
    nonisolated static func mayRewrite(_ old: String, _ new: String, sure: Double) -> Bool {
        old.count <= 3 || sure >= 0.85 || Summarizer.isSmallFix(old, new)
    }

    /// その日に出た名前・話題・予定の言葉（夜の聞き直しのヒント）
    private func dayHints(_ day: String, context: SpeakerLabeler.Context) async -> [String] {
        let texts = conversations(on: day).flatMap(\.lines).map(\.text)
        let text = texts.joined()
        let topicWords = vocabulary.topics.filter { $0.isMentioned(in: text) }.flatMap(\.words)
        var events: [String] = []
        if let date = dayFormatter.date(from: day) {
            for event in calendar.events(from: date, to: date.addingTimeInterval(24 * 3600)) {
                events.append(event.title)
                events += event.attendees
                if let location = event.location { events.append(location) }
            }
        }
        let names = await contacts.mentioned(in: texts)
        var seen = Set<String>()
        return (names + topicWords + events + keywords(for: context)).filter { !$0.isEmpty && seen.insert($0).inserted }
    }

    /// 夜（22時〜6時）に充電していれば、聞き直しを始める
    private func startNightlyIfTime() {
        let hour = Calendar.current.component(.hour, from: .now)
        guard Power.isCharging, hour >= 22 || hour < 6, nightlyProgress == nil else { return }
        Task { await runNightly() }
    }

    // MARK: - 裏での処理

    /// 充電中にまとめて処理する（長く動ける）
    static let processingTaskID = "com.off53jub.lifelog.process"
    /// ときどき少しだけ処理する（30秒ほど）
    static let refreshTaskID = "com.off53jub.lifelog.refresh"

    /// アプリの起動が終わる前に呼ぶ。iOS がアプリを裏で起こしたときに、溜まった音声を処理する。
    func registerBackgroundWork() {
        for id in [Self.processingTaskID, Self.refreshTaskID] {
            BGTaskScheduler.shared.register(forTaskWithIdentifier: id, using: .main) { [weak self] task in
                MainActor.assumeIsolated {
                    let work = Task {
                        await self?.runQueue()
                        // 前の日のヘルスケアを夜中のうちに書く（日が変わって 0:30 から。2026-11-15。強化案 46。HealthExport.swift）
                        await self?.exportHealthIfDue()
                        await self?.exportHealthTimesIfDue()
                        // 充電中の長い処理では、1日分の聞き直しもする
                        if id == Self.processingTaskID { await self?.runNightly() }
                    }
                    task.expirationHandler = { work.cancel() }
                    Task {
                        await work.value
                        task.setTaskCompleted(success: !work.isCancelled)
                        Self.scheduleBackgroundWork()
                    }
                }
            }
        }
    }

    static func scheduleBackgroundWork() {
        let processing = BGProcessingTaskRequest(identifier: processingTaskID)
        processing.requiresExternalPower = true
        processing.requiresNetworkConnectivity = true
        try? BGTaskScheduler.shared.submit(processing)

        let refresh = BGAppRefreshTaskRequest(identifier: refreshTaskID)
        refresh.earliestBeginDate = .now.addingTimeInterval(15 * 60)
        try? BGTaskScheduler.shared.submit(refresh)
    }

    /// この時刻より前は、iPhone・時計とも区切りがそろっている（これ以上届かない）とみなす。
    private func settledUntil() -> Date {
        var frontier = Date.now
        // まだ文字起こししていない区切り（録音中の区切りや、失敗してやり直す区切り）の始まり
        // 取り込んだ昔の音声は、いま録っている分とは時間帯が別なので待たない
        for url in Storage.pendingChunks() where !Storage.isImported(url) {
            if let start = Storage.startDate(of: url) { frontier = min(frontier, start) }
        }
        // 時計が録音中なら、時計の区切りが届いたところまで。届くのが遅すぎるときは待たない。
        // 時計が静かで書くのを休んでいて、休む前の区切りが届いていれば、待たない
        let watchResting = watchRestingSince.map { lastWatchEnd >= $0.addingTimeInterval(-5) } ?? false
        if watchRecording, !watchResting {
            frontier = min(frontier, max(lastWatchEnd, .now.addingTimeInterval(-Self.watchWait)))
        }
        return frontier
    }

    /// 選び終わった行を、会話の切れ目と日付ごとにドキュメントへ書く。失敗したら false（次の機会に続きから書く）。
    private func writeMerged() async -> Bool {
        while let first = merger.outbox.first {
            let day = dayFormatter.string(from: first.time)
            var batch = [first]
            for line in merger.outbox.dropFirst() {
                guard dayFormatter.string(from: line.time) == day,
                      line.time.timeIntervalSince(batch[batch.count - 1].time) <= ConversationLog.gap else { break }
                batch.append(line)
            }
            let lines = batch.map(ConversationLog.docLine)
            do {
                try await conversations.append(batch, text: lines.map { $0 + "\n" }.joined(), day: day)
            } catch {
                if DriveRetry.kind(error) == .error {
                    message = "ドキュメントに書けませんでした（あとで再試行します）: \(error.localizedDescription)"
                }
                return false
            }
            merger.sent(batch.count)
            // 記録に入れた時刻（区切りごとに初めの1回。文字になるまでの時間を測る。2026-11-07。Latency.swift）
            for name in Set(batch.compactMap(\.audio)) {
                Latency.noteApplied(name)
                drafts.remove(name)
            }
            recentlyWritten += batch.map { (day, $0) }
            lastLines = Array((lastLines + lines).suffix(20))
        }
        if speakerLabelsOn { people = await speakers.people() }
        return true
    }

    /// 1つの区切りを文字起こしする。書くのは Merger で選んだあと。
    private func transcribe(_ url: URL) async throws -> [Merger.Heard] {
        let start = Storage.startDate(of: url) ?? .now
        let fromWatch = Storage.isFromWatch(url)
        let duration = Self.duration(of: url)
        // 裏で家の PC に送っておいた区切りなら、その結果を使う（2026-11-07）。PC がまだ文字にしている最中なら、
        // アプリを開いていれば2分まで待ち、裏にいるときは次の機会に回す（同じ区切りを PC に二重に頼まない）。
        // 20分たっても PC の列で待っている区切りは、先に回してもらって待つ（PC が処理中なら待ち続ける。ただし受け付けから
        // 6 時間（仮）たっても処理中なら止まっているとみなし、消さず頼み直さず端末の中で進む。
        // 頼み直すのは、先に回す口の無い古い PC か、先に回しても 1 時間（仮）待ったとき。2026-12-14 のレビュー 2 回目）
        // 待ち合わせの返事などで、答えをもう受け取って端末の中に置いてあれば、PC に聞かずに使う（版 8。2026-11-07）
        var jobLines: [HomePC.Line]? = homePC.cachedJob(url.lastPathComponent)
        /// PC の列で 20 分より長く待っている（その場で頼み直すときは、列に残った同じ仕事を先に消す。r1214）
        var jobTakenOver = false
        if jobLines == nil, homePC.shouldTry, HomePC.acceptsJobs {
            // 2026-12-14 のレビュー 2 回目: 待ち（queued）と処理中（working）を分けて見る。処理中は何分でも待ち、
            // 待ちは PC に先に回してもらって待つ。頼み直すのは、PC の列から消せたと確かめられたときだけ（R1214BRules.swift）
            // 決め方は PCJobWait.swift に移した（2026-12-15。動きは同じ。作り物の PC で試せるように）
            let look = await PCJobWait.look(url.lastPathComponent, client: homePC,
                                            canFront: homePC.features.contains("jobfront"))
            switch look {
            case .use(let lines):
                jobLines = lines
            case .takeOver:
                jobTakenOver = true
            case .wait(let fronted):
                if fronted { Tally.add("r1214b.job.front") }
                if UIApplication.shared.applicationState == .active {
                    // 待った時間は、自己点検の「処理」の時間と分けて数える（2026-11-07。RunClock.swift）
                    let waitStart = Date.now
                    defer { RunClock.addWait(Date.now.timeIntervalSince(waitStart)) }
                    // 待ち合わせの返事が先に届いていれば、それを使う
                    jobLines = await PCJobWait.waitForAnswer(url.lastPathComponent, client: homePC)
                }
                guard jobLines != nil else { throw PCJobDeferred() }
            case .none:
                break
            }
        }
        // まず端末内で文字起こしする（無料）。何も聞き取れなければ、お金をかけずにここで終わる。
        let context = vocabularyContext(at: start)
        let placeWords = keywords(for: context)
        let local = try await Transcriber.transcribe(url, words: placeWords).filter { !CloudTranscriber.isFiller($0.text) }
        // 人の声がしているところ（端末内の VAD）。モデルが使えなければ nil（そのときは今までどおり）
        let voice = await VoiceDetector.shared.speech(in: url)
        let voiceSeconds = voice.map(VoiceDetector.total)
        // 騒がしさ（周りの音の底と、声との差）。騒がしい区切りは、聞き取りを補い、捨てる条件をゆるめる
        let noise = await Task.detached(priority: .utility) { NoiseMeter.measure(url, voice: voice) }.value
        let noisy = noise?.isNoisy == true
        if let noise { noiseLog.add(url.lastPathComponent, at: start, watch: fromWatch, reading: noise) }
        // 話し手を当てる手がかり（s29。騒がしさ・声の区間・場の人数・はっきりした相手。S29RPipeline.swift）
        let s29r = s29rHints(at: start, duration: duration, fromWatch: fromWatch, noise: noise, speech: voice)
        // こもり・音割れ・こすれ（時計に知らせ、こすれた区間の行は重みを下げる）
        var soundCheck: AudioCheck.Result?
        if !Power.isSaving { soundCheck = await Task.detached(priority: .utility) { AudioCheck.measure(url) }.value }
        if let soundCheck { handleSoundCheck(soundCheck, fromWatch: fromWatch) }
        /// 書かずに「消した行」に回す行（あとで戻せる）
        var unmatched: [Junk.TrashItem] = []
        // 声がほとんど無い区切り：重い文字起こしはしない（端末内で聞き取れた文は、確かめたほうがよい行として残す）
        let silent = (voiceSeconds ?? 1) < 0.5
        // 端末内では何も聞き取れなくても、はっきり声がしていれば Haas-ja で聞き取る（小さな声の取りこぼしを減らす）
        // 家の PC の文字がもう届いていれば、短い「はい」などでも PC の文字を使う（前は PC の結果を見る前に空で終えていた。
        // 声がほとんど無い区切りは今までどおり。2026-12-14 のレビュー。R1214Rules.swift）
        let pcTextReady = R1214.pcHasText(jobLines?.map(\.text))
        guard !R1214.endsAsQuiet(localEmpty: local.isEmpty, voiceSeconds: voiceSeconds, pcHasText: pcTextReady) else {
            // 声の無い夜の区切りも、いびき・せきだけ数える（充電中だけ。2026-11-25。s26 の 集3。S26ABook.swift）
            await S26ABodySounds.shared.quietChunk(url, start: start, night: sleep.inWindow(start))
            return []
        }
        var entries: [(offset: TimeInterval?, text: String, score: Double?)] = local.map { ($0.offset, $0.text, nil) }
        // 行ごとの、文字起こしの区切りの終わり（entries と同じ並び。分からなければ nil。s66: 行の end を必ず書くため）
        var entryEnds: [TimeInterval?] = local.map { $0.end > $0.offset ? $0.end : nil }
        lastEngine = "端末内"
        // 同じ機器の直前の区切りから続いているなら、その終わりの文を文脈として渡す
        // 録音の時刻で直前の区切りを選ぶ（あとの時刻の区切り・負の差は使わない。少しの重なりだけ許す。r1214）
        let previous = lastTranscript[fromWatch]?.before(start, within: 90)
        // 聞こえた文から話題を見つけ、その話題の言葉も聞き取りと直しのヒントにする
        let topics = vocabulary.activeTopics(hearing: local.map(\.text).joined() + (previous ?? ""), at: start)
        // その時間の予定の名前と参加者も、聞き取りのヒントにする
        let event = calendar.events(from: start, to: start.addingTimeInterval(duration)).first
        let eventWords = event.map { [$0.title] + $0.attendees + ($0.location.map { [$0] } ?? []) }?.filter { !$0.isEmpty } ?? []
        // 会議モードの会議の題名と参加者（いちばん先に置く）と、その日の予定に出た言葉（その日だけのヒント）
        let meetingWords = MeetingMode.session(at: start).map { MeetingMode.words(title: $0.title) + $0.attendees } ?? []
        let todayWords = dayWords(at: start)
        // その場所でよく出る言葉（場所ごとの言葉。2026-11-06）
        let placeTalkWords = places.quickName(at: start).map { wordStats.hints(forPlace: $0) } ?? []
        // 「さいとうさん」のように呼ばれた名前は、読みが同じ連絡先の人の書き方（「齋藤」など）をヒントにする
        let contactWords = await contacts.mentioned(in: local.map(\.text) + [previous ?? ""])
        // 直前の区切りで聞こえた人と、よく話す言葉（「人ごとの言葉」）
        let personWords: [String] = recentPeople[fromWatch]?.before(start, within: 600)
            .map { wordStats.hints(for: $0) } ?? []
        // 呼ばれた名前と話題の言葉は場所の言葉より具体的なので先に置く（Whisper のヒントは先頭の30語まで）
        var seenWords = Set<String>()
        let keywords = (meetingWords + contactWords + topics.flatMap(\.words) + personWords + eventWords + todayWords
                        + placeTalkWords + placeWords)
            .filter { seenWords.insert($0).inserted }
        // ★を付けた前後と会議モードの区切りは、家の PC とクラウドの両方に聞く（★の後押し）
        let starred = marks.contains { $0 >= start.addingTimeInterval(-60) && $0 <= start.addingTimeInterval(duration + 60) }
            || MeetingMode.session(at: start) != nil
        // 寝ているあいだは、端末内の文字起こしだけで済ませる（電池を使わず、寝息に作られた文も出にくい）
        // ヘルスケアの睡眠の記録があればそれで、無ければ寝る時間帯に iPhone が止まっていたかで決める
        var asleep = false
        if sleep.enabled {
            let healthAsleep = await health.asleep(from: start, to: start.addingTimeInterval(duration))
            if let healthAsleep {
                asleep = healthAsleep
            } else {
                asleep = await sleep.isAsleep(from: start, to: start.addingTimeInterval(duration), motion: motion)
            }
        }
        // PC の文字だけで先へ進んだ区切りでも、寝ているあいだは今までどおり空で終える（PC の文字は使わず、いびき・せきだけ数える）
        if asleep, local.isEmpty, (voiceSeconds ?? 0) < 3 {
            await S26ABodySounds.shared.quietChunk(url, start: start, night: sleep.inWindow(start))
            return []
        }
        if pcTextReady, local.isEmpty { Tally.add("r1214.pcTextOnly") }
        if asleep { lastEngine = "端末内（睡眠中）" }
        if silent, !asleep { lastEngine = "端末内（声がほとんど無い区切り）" }
        // Haas-ja に渡す区間：声のある区間（VAD が使えなければ、端末内で聞き取れた区間）
        let haasSegments = voice.map { HaasEngine.segments(voice: $0, local: local) } ?? HaasEngine.segments(from: local)
        // 低電力モードで充電していなければ、iPhone の Haas-ja は動かさない（夜の聞き直しで取り戻す）
        let saving = Power.isSaving
        var usedHaas = asleep || silent
        /// 端末内とは別の聞き取りの結果（2つの食い違いを見比べるのに使う）
        var second: [CloudTranscriber.Line]?
        /// 家の PC の多数決の行（行ごとの確からしさと候補つき）。PC を使わなかったら nil
        var pcLines: [HomePC.Line]?
        /// 話者の替わり目で行を分けるために先に聞き分けた区間（同じ区切りで2回聞き分けないように使い回す）
        var labeledSegments: [SpeakerLabeler.Segment]?
        /// クラウドの Whisper の結果は、多数決の票と騒がしい所の補いで1回だけ取る
        var cloudFetched = false
        var cloudResult: CloudTranscriber.Transcript?
        func fetchCloud(_ key: String) async -> CloudTranscriber.Transcript? {
            if cloudFetched { return cloudResult }
            cloudFetched = true
            // 区切りが短いあいだは、1時間に使う回数に上限を置く（2026-11-07。ChunkBudget）
            guard ChunkBudget.take(.cloud) else { return nil }
            cloudResult = try? await CloudTranscriber.transcribe(url, provider: settings.provider, apiKey: key,
                                                                 keywords: keywords, previous: previous)
            if cloudResult != nil { settings.addUsage(seconds: duration) }
            return cloudResult
        }
        if !usedHaas, homePC.shouldTry || jobLines != nil {
            // 家の PC（無料）。Haas-ja・ReazonSpeech・Whisper の多数決（古い PC は Haas-ja だけ）。
            // PC が切れているときや届かないときは、この区切りはほかの方法で
            var fromJob: [HomePC.Line]? = jobLines
            if fromJob == nil {
                // 20 分たっても PC の列で待っている区切りをその場で頼むときは、列の同じ仕事を先に消す
                // （前は列にも残り、同じ音声を PC が 2 回文字にしていた。2026-12-14 のレビュー）
                // 2026-12-14 のレビュー 2 回目: 消すのは「待ち」のときだけ（?if=queued）。そのあいだに仕上がっていたら受け取り、
                // 文字にし始めていたら待つ。消せたと確かめられない（通信が切れた）ときは頼み直さない
                if jobTakenOver {
                    // 決め方は PCJobWait.takeOver（2026-12-15。動きは同じ）
                    let name = url.lastPathComponent
                    let taken = await PCJobWait.takeOver(name, client: homePC)
                    Tally.add("r1214b.job.delete." + String(describing: taken.outcome))
                    switch taken.next {
                    case .requestAgain:
                        Tally.add("r1214.job.takeOver")
                    case .received(let lines):
                        // 仕上がっていた答えを受け取れた（jobState が端末の中に置いた）
                        fromJob = lines
                        if PCJobWait.mayCleanUp(name, client: homePC) {
                            Task { await homePC.deleteJob(name) }
                        }
                    case .deferred:
                        throw PCJobDeferred()
                    }
                }
                if fromJob == nil {
                    fromJob = try? await SpanClock.time("pc.transcribe") {
                        try await homePC.transcribe(url, segments: haasSegments, hints: keywords, previous: previous, noisy: noisy)
                    }
                }
            } else {
                Tally.add("jobs.used")
                // 使い終わった PC の答えは、受け取って端末の中に置けたときだけ PC から消す（2026-12-14 のレビュー 2 回目）
                if PCJobWait.mayCleanUp(url.lastPathComponent, client: homePC) {
                    Task { await homePC.deleteJob(url.lastPathComponent) }
                }
            }
            if var lines = fromJob {
                let ensemble = homePC.engineCount > 1
                // s75: 家の PC の Whisper が GPU の空きを待っている間の答え（軽いモデルだけ）は、「多数決で書けた」と覚えない
                // （夜の聞き直しでもう一度 PC に送り、Whisper が戻っていれば書き直す）
                let votedFully = NightlyRecheck.countsAsEnsemble(engineCount: homePC.engineCount,
                                                                 whisperPending: homePC.whisperPending)
                // 話者が替わった所で行を分ける（PC が言葉ごとの時刻を返したときだけ。2026-11-06）
                if speakerLabelsOn, lines.contains(where: { $0.words.count >= 2 }),
                   let segments = try? await SpanClock.time("speakers.label", {
                       try await speakers.label(url, context: places.context(at: start), strictness: speakerStrictness,
                                                selfLevel: officeFilter.selfLevel(watch: fromWatch),
                                                expected: expectedSpeakers(at: start, fromWatch: fromWatch), hints: s29r)
                   }) {
                    labeledSegments = segments
                    let before = lines.count
                    lines = HomePC.splitAtSpeakerChanges(lines, segments: segments)
                    Tally.add("split.lines", lines.count - before)
                }
                lastEngine = ensemble ? "家の PC（\(homePC.engineCount) つのモデルの多数決）" : "Haas-ja（家の PC）"
                // 食い違った行は、クラウドの Whisper にも聞いてもう1票にする（設定「クラウドの票も足す」）
                if ensemble, homePC.cloudVote, !asleep, !silent, settings.shouldUseCloud, let key = settings.apiKey,
                   starred || lines.contains(where: { ($0.confidence ?? 1) < HomePC.cloudVoteBelow }),
                   let cloud = await fetchCloud(key) {
                    let before = lines.map(\.text)
                    lines = HomePC.addCloudVote(lines, cloud: cloud.lines)
                    let changed = zip(before, lines).filter { $0 != $1.text }.count
                    lastEngine += "＋クラウドの票" + (changed > 0 ? "（\(changed) 行を選び直した）" : "")
                }
                // 有料の票（本人がオンにしたときだけ。職場の会話は送らない。2026-11-06）
                if ensemble, PaidVote.isOn, !asleep, context != .work, places.registeredContext(at: start) != .work,
                   calendar.context(at: start) != .work, lines.contains(where: { ($0.confidence ?? 1) < HomePC.cloudVoteBelow }) {
                    let before = lines.map(\.text)
                    lines = await PaidVote.addVotes(lines, audio: url)
                    let changed = zip(before, lines).filter { $0 != $1.text }.count
                    if changed > 0 { lastEngine += "＋ElevenLabs の票（\(changed) 行を選び直した）" }
                }
                pcLines = ensemble ? lines : nil
                entries = lines.map { ($0.offset, $0.text, nil) }
                entryEnds = lines.map { $0.end }
                second = lines.map(\.cloudLine)
                usedHaas = true
                if votedFully { NightlyRecheck.markEnsembleDone(url.lastPathComponent) }
            }
        }
        if !usedHaas, haas.isUsable, !saving {
            // iPhone の中の Haas-ja（無料）。動かせなかったら（裏で Neural Engine が使えないなど）、この区切りはほかの方法で
            do {
                let lines = try await SpanClock.time("haas.transcribe") { try await haas.transcribe(url, segments: haasSegments) }
                entries = lines.map { ($0.offset, $0.text, nil) }
                entryEnds = Array(repeating: nil, count: lines.count)
                second = lines
                lastEngine = "Haas-ja（iPhone 内）"
                usedHaas = true
            } catch {
                lastEngine = "端末内（Haas-ja が動かなかったため）"
            }
        }
        // Groq につながらなかったあとの 10 分は試さない（端末内の結果で続ける。2026-11-22。s21 の 使11）
        if !usedHaas, !asleep, !local.isEmpty, settings.shouldUseCloud, !S21Book.cloudResting(), let key = settings.apiKey {
            do {
                let cloud = try await SpanClock.time("cloud.transcribe") {
                    try await CloudTranscriber.transcribe(url, provider: settings.provider, apiKey: key, keywords: keywords,
                                                          previous: previous)
                }
                settings.addUsage(seconds: duration)
                lastEngine = cloud.model
                if !cloud.lines.isEmpty {
                    // 端末内でも同じような音が聞き取れていない行は、実際には話されていない（雑音・外国語の動画など）とみなす。
                    // 声の見つからなかったところの行も同じ（無音や雑音に作られた文）。
                    // ただし騒がしい所では端末内の聞き取りも崩れるので、声のあるところの行は合わなくても残す（確かめたほうがよい行になる）。
                    // 書かない行も消さずに「消した行」に回す（あとで戻せる）
                    let agrees = TranscriptCheck.agrees(cloud.lines, with: local, duration: duration)
                    var checked: [CloudTranscriber.Line] = []
                    for (i, line) in cloud.lines.enumerated() {
                        var inVoice = true
                        if let voice, let offset = line.offset {
                            inVoice = voice.contains { offset >= $0.start - 1.5 && offset <= $0.end + 1.5 }
                        }
                        if inVoice && (agrees[i] || noisy) {
                            checked.append(line)
                        } else if !CloudTranscriber.isFiller(line.text) {
                            let time = start.addingTimeInterval(line.offset ?? 0)
                            unmatched.append(Junk.TrashItem(
                                day: dayFormatter.string(from: time),
                                line: ConversationLog.Line(time: time, speaker: nil, text: line.text, audio: url.lastPathComponent,
                                                           offset: line.offset, confidence: 0.2),
                                kind: .unmatched, removed: .now))
                        }
                    }
                    entries = checked.map { ($0.offset, $0.text, $0.score) }
                    entryEnds = Array(repeating: nil, count: checked.count)
                    second = checked
                }
            } catch CloudTranscriber.Failure.limited {
                // 無料枠を使い切ったら、この区切りは端末内の結果で済ませる（高精度はオンのまま）
                lastEngine = "端末内（無料枠の上限のため）"
            } catch CloudTranscriber.Failure.rejected(let reason) {
                // キーや残高の問題は待っても直らないので、高精度をオフにして端末内の結果を使う
                settings.useCloud = false
                message = reason + "（高精度をオフにして、端末内の文字起こしで続けます）"
            } catch CloudTranscriber.Failure.temporary(let reason) where S21Rules.isUnreachable(reason) {
                // Groq につながらない: 自己点検のエラーにせず、この区切りは端末内の結果で済ませる。数だけ残す
                // （家の PC が使えるときは、上の家の PC がもう答えている。2026-11-22。s21 の 使11）
                S21Book.noteCloudUnreachable()
                lastEngine = "端末内（クラウドにつながらないため）"
            }
        }
        // 騒がしい区切りを Haas-ja で書いたときは、クラウドの Whisper でも聞いて、Haas-ja が何も書かなかった声のところを補う
        // （どちらかが雑音に負けても、もう片方が拾えることがある。補った行は確かめたほうがよい行になる）
        var supplemented = 0
        if noisy, noisyAssistOn, usedHaas, !asleep, !silent, settings.shouldUseCloud, let key = settings.apiKey, let primary = second,
           let cloud = await fetchCloud(key) {
            // Haas-ja が文を書いた区間
            let covered = haasSegments.filter { span in
                primary.contains { line in
                    guard let offset = line.offset else { return false }
                    return offset >= span.start - 0.5 && offset <= span.end + 0.5
                }
            }
            let extra = cloud.lines.filter { line in
                guard let offset = line.offset, !CloudTranscriber.isFiller(line.text) else { return false }
                let inVoice = voice?.contains { offset >= $0.start - 0.5 && offset <= $0.end + 0.5 } ?? false
                let alreadyHeard = covered.contains { offset >= $0.start - 1 && offset <= $0.end + 1 }
                return inVoice && !alreadyHeard
            }
            if !extra.isEmpty {
                let merged = (primary + extra).sorted { ($0.offset ?? 0) < ($1.offset ?? 0) }
                second = merged
                entryEnds = S66LineEnds.carry(oldOffsets: entries.map(\.offset), oldEnds: entryEnds, to: merged.map(\.offset))
                entries = merged.map { ($0.offset, $0.text, nil) }
                supplemented = extra.count
                // 補った行は PC の多数決を通っていないので、行ごとの確からしさは端末内との見比べに戻す
                pcLines = nil
            }
        }
        if noisy {
            lastEngine += "・騒がしい所" + (supplemented > 0 ? "（クラウドで \(supplemented) 行補った）" : "")
        }
        if saving, haas.isUsable, !usedHaas, !asleep { lastEngine += "（電池優先）" }
        // Haas-ja で書けた区切りは、夜の聞き直しで文字起こしし直さない
        if usedHaas, !asleep { NightlyRecheck.markHaasDone(url.lastPathComponent) }
        // 声がほとんど無い区切りは、夜の聞き直しでも Haas-ja にかけない
        if silent { NightlyRecheck.markHaasDone(url.lastPathComponent) }
        if !unmatched.isEmpty { conversations.addToTrash(unmatched) }
        guard !entries.isEmpty else { return [] }
        // 2つの聞き取り（端末内と Haas-ja・クラウド）がどれだけ合っているか。確からしさの目安にし、
        // 大きく食い違う行（読みが半分も合わない行）は、言語モデルに見比べてもらう
        var agreement = [Double?](repeating: nil, count: entries.count)
        var others: [String]?
        if let pcLines, pcLines.count == entries.count {
            // 家の PC の多数決：合い方をそのまま確からしさにし、食い違った行はほかのモデルの文を候補として見比べてもらう
            agreement = pcLines.map(\.confidence)
            others = pcLines.map { ($0.confidence ?? 1) < 0.5 ? $0.alternatives.joined(separator: " ／ ") : "" }
        } else if let second, second.count == entries.count {
            agreement = TranscriptCheck.agreement(second, with: local, duration: duration)
            let alternatives = TranscriptCheck.alternatives(second, with: local, duration: duration)
            others = alternatives.indices.map { (agreement[$0] ?? 1) < 0.5 ? alternatives[$0] : "" }
        }
        // 精度の高い文で見つかった話題の言葉も、直しに使う
        let heardTopics = vocabulary.activeTopics(hearing: entries.map { $0.text }.joined(), at: start)
        let heardNames = await contacts.mentioned(in: entries.map { $0.text })
        let correctionWords = (heardNames + heardTopics.flatMap(\.words)).filter { seenWords.insert($0).inserted } + keywords
        // 同音の誤変換などを言語モデルで直す。直せなかったら（混雑・上限など）そのまま使う。
        var originals = [String?](repeating: nil, count: entries.count)
        // 行ごとに、文を書き換えた仕組み（変更の履歴に残す）
        var rewrittenBy = [[String]](repeating: [], count: entries.count)
        // 登録した「間違えやすい書き方」は、そのまま正しい書き方に置き換える
        for fix in vocabulary.fixes(for: context) {
            for i in entries.indices where entries[i].text.contains(fix.wrong) {
                // 英字の言葉は、ほかの英単語の途中には当てない（2026-12-25。CorrectionGuard.swift）
                let replaced = CorrectionGuard.replacing(entries[i].text, wrong: fix.wrong, right: fix.right)
                guard replaced != entries[i].text else { continue }
                if originals[i] == nil { originals[i] = entries[i].text }
                entries[i].text = replaced
                if !rewrittenBy[i].contains("登録した書き方") { rewrittenBy[i].append("登録した書き方") }
            }
        }
        if correctionOn, !asleep, !silent, let key = llmKey, ChunkBudget.take(.correct),
           var fixed = try? await SpanClock.time("llm.correct", {
               try await Summarizer.$sensitive.withValue(context == .work, operation: {
                   try await Summarizer.correct(entries.map { $0.text }, keywords: correctionWords,
                                                previous: previous, alternatives: others, apiKey: key)
               })
           }) {
            // 落ちやすい型の直し（句読点だけ・行の大部分の書き換え）は、出す前に元に戻す（2026-11-22。s21 の 精5）
            fixed = Self.preFilterFixes(original: entries.map(\.text), fixed: fixed, alternatives: others)
            let firstFixed = fixed
            // 直した行は、もう1つの言語モデル（iPhone の中）も同じように直したか、家の PC のほかのモデルの文に合うときだけ使う（2026-11-06）
            let changedAny = entries.indices.contains { fixed[$0] != entries[$0].text && !fixed[$0].isEmpty }
            let proposed = entries.indices.filter { fixed[$0] != entries[$0].text && !fixed[$0].isEmpty }.count
            if changedAny, !MultiModel.secondOpinionOK { Tally.add("second.skipped") }
            if changedAny, MultiModel.secondOpinionOK,
               !Summarizer.$sensitive.withValue(context == .work, operation: { Summarizer.usesLocal(apiKey: key) }),
               let second = try? await Summarizer.$forceLocal.withValue(true, operation: {
                   try await Summarizer.correct(entries.map { $0.text }, keywords: correctionWords,
                                                previous: previous, alternatives: others, apiKey: key)
               }), second.count == fixed.count {
                fixed = Self.agreedFixes(original: entries.map(\.text), first: fixed, second: second,
                                         alternatives: others ?? [])
                // 効き目を数える（直した行・両方が合って使った行・元に戻した行）
                let kept = entries.indices.filter { fixed[$0] != entries[$0].text && !fixed[$0].isEmpty }.count
                Tally.add("second.ran")
                Tally.add("fix.proposed", proposed)
                Tally.add("fix.kept", kept)
                Tally.add("fix.dropped", proposed - kept)
                // 落ちた直しの型（fix.drop.<型>。s21 の 精5）
                Self.tallyDroppedFixes(original: entries.map(\.text), proposed: firstFixed, kept: fixed)
            }
            for i in entries.indices where fixed[i] != entries[i].text && !fixed[i].isEmpty {
                if originals[i] == nil { originals[i] = entries[i].text }
                entries[i].text = fixed[i]
                rewrittenBy[i].append("言語モデルの直し")
            }
            lastEngine += "＋補正"
            if let others, others.contains(where: { !$0.isEmpty }) { lastEngine += "・見比べ" }
        }
        if !heardTopics.isEmpty { lastEngine += "・話題: " + heardTopics.map(\.name).joined(separator: "、") }
        if fromWatch { lastEngine += "（時計）" }
        lastTranscript[fromWatch, default: R1214Recent()].add(start: start, end: start.addingTimeInterval(duration),
                                                             value: String(entries.map { $0.text }.joined().suffix(200)))
        // 行ごとの確からしさ（0〜1）。2つの聞き取りの合い方と、クラウドの自信の低いほう。分からなければ nil
        let confidence: [Double?] = entries.indices.map { i in
            // 声がほとんど無い区切りで書いた行は、確かめたほうがよい行にする
            if silent { return 0.3 }
            let score = entries[i].score.map { exp($0) }
            switch (agreement[i], score) {
            case let (a?, s?): return min(a, s)
            case let (a?, nil): return a
            case let (nil, s?): return s
            default: return nil
            }
        }
        // 仕事と仕事以外の行・登録した言葉の先回りを数える（数だけ。2026-11-10）
        tallyWritten(texts: entries.map { $0.text }, confidence: confidence,
                     fixedLines: rewrittenBy.filter { $0.contains("登録した書き方") }.count,
                     sent: placeWords, context: context, at: start.addingTimeInterval(duration))
        let offsets = Self.fillOffsets(entries.map { ($0.offset, $0.text) }, duration: duration)
        // 行の終わり（PC の多数決の行は PC が返した終わり、ほかは次の行の始まり）
        let knownEnds: [TimeInterval?] = entries.indices.map { i in
            guard let pcLines, pcLines.count == entries.count else { return nil }
            return pcLines[i].end > offsets[i] ? pcLines[i].end : nil
        }
        // s66: 記録に書く行の終わり。PC の多数決の終わりが無い行も、区切りの終わり・声の区間・文字数から必ず入れる
        // （家の PC が行の声の特徴を取れるように。話し手の当て方には今までどおり knownEnds だけを渡す）
        let writtenEnds = S66LineEnds.ends(offsets: offsets, known: entryEnds, texts: entries.map(\.text),
                                           voice: voice, duration: duration)
        var names = await speakerNames(for: offsets, in: url, context: places.context(at: start),
                                       selfLevel: officeFilter.selfLevel(watch: fromWatch),
                                       expected: expectedSpeakers(at: start, fromWatch: fromWatch),
                                       segments: labeledSegments, ends: knownEnds, hints: s29r)
        // 左右に分けて録れるマイクで「左＝自分」がオンだったときは、その行の声がどちらのチャンネルで大きいかを手がかりに足す
        // （2026-11-07。MicInput.swift の ChannelHint。聞き分けの結果は変えずに、行ごとに直すだけ）
        if speakerLabelsOn, !fromWatch, let track = ChannelStore.load(url.lastPathComponent), track.selfChannel != nil {
            let lineSpans = offsets.indices.map { i -> (start: TimeInterval, end: TimeInterval) in
                let next = i + 1 < offsets.count ? offsets[i + 1] : max(duration, offsets[i])
                let end = i < knownEnds.count ? min(next, knownEnds[i] ?? next) : next
                return (offsets[i], max(end, offsets[i] + 0.3))
            }
            let hinted = ChannelHint.apply(names, spans: lineSpans, track: track)
            names = hinted.names
            if hinted.me > 0 { Tally.add("channel.me", hinted.me) }
            if hinted.other > 0 { Tally.add("channel.other", hinted.other) }
        }
        // この区切りで聞こえた名前のある人を覚えておく（次の区切りで、その人の言葉をヒントにする）
        var heardPeople: [String] = []
        for segment in names.compactMap({ $0 }) where segment.personID != SpeakerLabeler.selfID
            && !segment.name.hasPrefix("人物") && !heardPeople.contains(segment.name) {
            heardPeople.append(segment.name)
        }
        recentPeople[fromWatch, default: R1214Recent()].add(start: start, end: start.addingTimeInterval(duration), value: heardPeople)
        // 周りの人の声や、寝ているあいだの短い文・小さな声を外す（外した行は「消した行」に残す）
        let ends = entries.indices.map { i in i + 1 < offsets.count ? offsets[i + 1] : max(duration, offsets[i]) }
        let spans = entries.indices.map { (start: offsets[$0], end: ends[$0]) }
        let levels = await Task.detached(priority: .utility) { OfficeFilter.levels(url, spans: spans) }.value
        // 背景の音（音楽・電車・拍手や笑い）。放送やテレビの行を見分ける手がかりにする
        var scene: [SoundScene.Window] = []
        if !Power.isSaving {
            let soundScan = await Task.detached(priority: .utility) { SoundScene.scan(in: url) }.value
            scene = soundScan.windows
            // せき・いびきを数える・流れていた曲を引く（2026-11-25。s26 の 集3・集4。S26ABook.swift）
            S26ABodySounds.shared.chunkScanned(soundScan, url: url, start: start)
        }
        let namedIDs = Set(people.filter(\.isNamed).map(\.id))
        // 「記録に出さない」にした人
        let hiddenIDs = Set(people.filter { $0.hidden == true }.map(\.id))
        let items = entries.indices.map { i in
            OfficeFilter.Item(time: start.addingTimeInterval(offsets[i]), text: entries[i].text,
                              personID: names[i]?.personID,
                              isNamed: names[i].map { namedIDs.contains($0.personID) } ?? false, level: levels[i])
        }
        // 周りの声を外すのは、登録した職場にいる・仕事の予定の最中と分かっているときだけ（時刻の推定では外さない）
        let sureWork = places.registeredContext(at: start) == .work || calendar.context(at: start) == .work
        let keep = officeFilter.keep(items, fromWatch: fromWatch, active: officeFilter.applies(sureWork: sureWork), asleep: asleep)
        var removed: [Junk.TrashItem] = []
        let lines = entries.indices.compactMap { i -> Merger.Heard? in
            let end = ends[i]
            // 金額・株数・日付などの漢数字は算用数字にそろえる（探しやすく、読み違えにくく）
            let text = NumberStyle.normalize(entries[i].text)
            var line = ConversationLog.Line(time: start.addingTimeInterval(offsets[i]), speaker: names[i]?.name,
                                            text: text, audio: url.lastPathComponent,
                                            offset: offsets[i],
                                            original: originals[i] ?? (text != entries[i].text ? entries[i].text : nil),
                                            speakerID: names[i]?.personID,
                                            confidence: confidence[i].map { ($0 * 100).rounded() / 100 })
            // 書き換えた行には、元の文と書き換えた仕組みを履歴に残す（直す画面から戻せる）
            var by = rewrittenBy[i]
            if text != entries[i].text { by.append("数字そろえ") }
            if let first = line.original, !by.isEmpty {
                line.history = [.init(at: .now, by: by.joined(separator: "・"), from: first)]
            }
            line.sound = SoundScene.label(from: offsets[i], to: end, in: scene)
            if noisy { line.noisy = true }
            if i < knownEnds.count, let known = knownEnds[i] {
                line.end = (known * 100).rounded() / 100
            } else if i < writtenEnds.count {
                line.end = writtenEnds[i]
            }
            // 時計のこすれ・風の音が強かった行は、確からしさを下げる（確かめたほうがよい行に入りやすくなる）
            if let soundCheck, soundCheck.rubbed(from: offsets[i], to: end) {
                line.rubbed = true
                line.confidence = ((line.confidence ?? 0.8) * 0.85 * 100).rounded() / 100
            }
            if let pcLines, pcLines.count == entries.count, (pcLines[i].confidence ?? 1) < HomePC.cloudVoteBelow,
               pcLines[i].votes.values.filter({ !$0.isEmpty }).count >= 2 {
                line.votes = pcLines[i].votes
            }
            if let id = names[i]?.personID, hiddenIDs.contains(id) {
                removed.append(Junk.TrashItem(day: dayFormatter.string(from: line.time), line: line,
                                              kind: .hidden, removed: .now))
                return nil
            }
            guard keep[i] else {
                removed.append(Junk.TrashItem(day: dayFormatter.string(from: line.time), line: line,
                                              kind: asleep ? .asleep : .background, removed: .now))
                return nil
            }
            // 確からしさが分からない行（端末内だけ・OpenAI）は中くらいとみなす
            return Merger.Heard(line: line, end: start.addingTimeInterval(end), fromWatch: fromWatch,
                                weight: Double(entries[i].text.count) * (confidence[i] ?? 0.6))
        }
        if !removed.isEmpty {
            conversations.addToTrash(removed)
            lastEngine += "・\(removed.count) 行を外した"
        }
        return lines
    }

    // MARK: - PC から先に記録に入れる（版 10。2026-11-07。PCFirst.swift・docs/v10-pc-first.md）

    /// 時計の区切りを、音声が iPhone に届く前に、家の PC の答えだけで記録に入れる（Merger に入れ、帳簿に残す）。
    /// 音声の要らない手順は transcribe と同じにする: 話題・予定・連絡先の言葉、登録した書き方、言語モデルの直し
    /// （2つ目のモデルとの見比べも）、数字そろえ、多数決の確からしさと票、行の終わり。
    /// 音声の要る手順（端末内の聞き取り・声の区間・騒がしさ・こすれ・話者の聞き分け・周りの声を外す・背景の音・
    /// クラウドや有料の票）はしない。話者は音声が届いてから付ける（labelPCFirstSpeakers）。書いた行の数を返す
    func applyPCFirst(name: String, start: Date, end: Date, lines pc: [HomePC.Line]) async -> Int {
        let duration = max(1, end.timeIntervalSince(start))
        let context = vocabularyContext(at: start)
        let ensemble = homePC.engineCount > 1
        // s75: Whisper 抜きの答え（家の PC の Whisper が GPU の空き待ち）は、「多数決で書けた」と覚えない
        let votedFully = NightlyRecheck.countsAsEnsemble(engineCount: homePC.engineCount,
                                                         whisperPending: homePC.whisperPending)
        var entries: [(offset: TimeInterval?, text: String)] = pc.map { ($0.offset, $0.text) }
        guard !entries.isEmpty else {
            ledger.transcribedFromPC(name, start: start, end: end, lines: 0)
            return 0
        }
        // 聞き取りと直しのヒント（transcribe と同じ選び方。端末内の聞き取りの代わりに PC の文を使う）
        let texts = entries.map { $0.text }
        let previous = lastTranscript[true]?.before(start, within: 90)
        let placeWords = keywords(for: context)
        let topics = vocabulary.activeTopics(hearing: texts.joined() + (previous ?? ""), at: start)
        let event = calendar.events(from: start, to: end).first
        let eventWords = event.map { [$0.title] + $0.attendees + ($0.location.map { [$0] } ?? []) }?.filter { !$0.isEmpty } ?? []
        let meetingWords = MeetingMode.session(at: start).map { MeetingMode.words(title: $0.title) + $0.attendees } ?? []
        let todayWords = dayWords(at: start)
        let placeTalkWords = places.quickName(at: start).map { wordStats.hints(forPlace: $0) } ?? []
        let contactWords = await contacts.mentioned(in: texts + [previous ?? ""])
        let personWords: [String] = recentPeople[true]?.before(start, within: 600)
            .map { wordStats.hints(for: $0) } ?? []
        var seenWords = Set<String>()
        let hintWords = (meetingWords + contactWords + topics.flatMap(\.words) + personWords + eventWords + todayWords
                         + placeTalkWords + placeWords)
            .filter { seenWords.insert($0).inserted }
        // 多数決の合い方を確からしさにし、食い違った行はほかのモデルの文を候補として見比べてもらう
        let sameCount = pc.count == entries.count
        let agreement: [Double?] = ensemble && sameCount
            ? pc.map(\.confidence) : [Double?](repeating: nil, count: entries.count)
        let others: [String]? = ensemble && sameCount
            ? pc.map { ($0.confidence ?? 1) < 0.5 ? $0.alternatives.joined(separator: " ／ ") : "" } : nil
        let heardTopics = vocabulary.activeTopics(hearing: texts.joined(), at: start)
        let heardNames = await contacts.mentioned(in: texts)
        let correctionWords = (heardNames + heardTopics.flatMap(\.words)).filter { seenWords.insert($0).inserted } + hintWords
        var originals = [String?](repeating: nil, count: entries.count)
        var rewrittenBy = [[String]](repeating: [], count: entries.count)
        // 登録した「間違えやすい書き方」は、そのまま正しい書き方に置き換える
        for fix in vocabulary.fixes(for: context) {
            for i in entries.indices where entries[i].text.contains(fix.wrong) {
                // 英字の言葉は、ほかの英単語の途中には当てない（2026-12-25。CorrectionGuard.swift）
                let replaced = CorrectionGuard.replacing(entries[i].text, wrong: fix.wrong, right: fix.right)
                guard replaced != entries[i].text else { continue }
                if originals[i] == nil { originals[i] = entries[i].text }
                entries[i].text = replaced
                if !rewrittenBy[i].contains("登録した書き方") { rewrittenBy[i].append("登録した書き方") }
            }
        }
        var engine = (ensemble ? "家の PC（\(homePC.engineCount) つのモデルの多数決）" : "Haas-ja（家の PC）")
        // 同音の誤変換などを言語モデルで直す（transcribe と同じ。直せなければそのまま）
        if correctionOn, let key = llmKey, ChunkBudget.take(.correct),
           var fixed = try? await SpanClock.time("llm.correct", {
               try await Summarizer.$sensitive.withValue(context == .work, operation: {
                   try await Summarizer.correct(entries.map { $0.text }, keywords: correctionWords,
                                                previous: previous, alternatives: others, apiKey: key)
               })
           }), fixed.count == entries.count {
            // 落ちやすい型の直しは、出す前に元に戻す（s21 の 精5）
            fixed = Self.preFilterFixes(original: entries.map(\.text), fixed: fixed, alternatives: others)
            let firstFixed = fixed
            let changedAny = entries.indices.contains { fixed[$0] != entries[$0].text && !fixed[$0].isEmpty }
            let proposed = entries.indices.filter { fixed[$0] != entries[$0].text && !fixed[$0].isEmpty }.count
            if changedAny, !MultiModel.secondOpinionOK { Tally.add("second.skipped") }
            if changedAny, MultiModel.secondOpinionOK,
               !Summarizer.$sensitive.withValue(context == .work, operation: { Summarizer.usesLocal(apiKey: key) }),
               let second = try? await Summarizer.$forceLocal.withValue(true, operation: {
                   try await Summarizer.correct(entries.map { $0.text }, keywords: correctionWords,
                                                previous: previous, alternatives: others, apiKey: key)
               }), second.count == fixed.count {
                fixed = Self.agreedFixes(original: entries.map(\.text), first: fixed, second: second,
                                         alternatives: others ?? [])
                let kept = entries.indices.filter { fixed[$0] != entries[$0].text && !fixed[$0].isEmpty }.count
                Tally.add("second.ran")
                Tally.add("fix.proposed", proposed)
                Tally.add("fix.kept", kept)
                Tally.add("fix.dropped", proposed - kept)
                Self.tallyDroppedFixes(original: entries.map(\.text), proposed: firstFixed, kept: fixed)
            }
            for i in entries.indices where fixed[i] != entries[i].text && !fixed[i].isEmpty {
                if originals[i] == nil { originals[i] = entries[i].text }
                entries[i].text = fixed[i]
                rewrittenBy[i].append("言語モデルの直し")
            }
            engine += "＋補正"
        }
        lastEngine = engine + "・音声より先に記録へ（時計）"
        lastTranscript[true, default: R1214Recent()].add(start: start, end: end,
                                                        value: String(entries.map { $0.text }.joined().suffix(200)))
        // 仕事と仕事以外の行・登録した言葉の先回りを数える（数だけ。2026-11-10）
        tallyWritten(texts: entries.map { $0.text }, confidence: agreement,
                     fixedLines: rewrittenBy.filter { $0.contains("登録した書き方") }.count,
                     sent: placeWords, context: context, at: end)
        let offsets = Self.fillOffsets(entries, duration: duration)
        // 行の終わり（PC の多数決の行は PC が返した終わり、ほかは次の行の始まり）
        let knownEnds: [TimeInterval?] = entries.indices.map { i in
            guard ensemble, sameCount else { return nil }
            return pc[i].end > offsets[i] ? pc[i].end : nil
        }
        let ends = entries.indices.map { i in i + 1 < offsets.count ? offsets[i + 1] : max(duration, offsets[i]) }
        // s66: PC が 1 モデルのとき（多数決でない）も、PC の行の終わりを記録に書く
        let writtenEnds = S66LineEnds.ends(offsets: offsets, known: pc.map { $0.end }, texts: entries.map(\.text),
                                           voice: nil, duration: duration)
        let heard = entries.indices.map { i -> Merger.Heard in
            // 金額・株数・日付などの漢数字は算用数字にそろえる
            let text = NumberStyle.normalize(entries[i].text)
            var line = ConversationLog.Line(time: start.addingTimeInterval(offsets[i]), speaker: nil,
                                            text: text, audio: name,
                                            offset: offsets[i],
                                            original: originals[i] ?? (text != entries[i].text ? entries[i].text : nil),
                                            speakerID: nil,
                                            confidence: agreement[i].map { ($0 * 100).rounded() / 100 })
            var by = rewrittenBy[i]
            if text != entries[i].text { by.append("数字そろえ") }
            if let first = line.original, !by.isEmpty {
                line.history = [.init(at: .now, by: by.joined(separator: "・"), from: first)]
            }
            if let known = knownEnds[i] {
                line.end = (known * 100).rounded() / 100
            } else if i < writtenEnds.count {
                line.end = writtenEnds[i]
            }
            if ensemble, sameCount, (pc[i].confidence ?? 1) < HomePC.cloudVoteBelow,
               pc[i].votes.values.filter({ !$0.isEmpty }).count >= 2 {
                line.votes = pc[i].votes
            }
            return Merger.Heard(line: line, end: start.addingTimeInterval(ends[i]), fromWatch: true,
                                weight: Double(entries[i].text.count) * (agreement[i] ?? 0.6))
        }
        // Merger に入れるのと帳簿に残すのは続けて（あいだで止まっても、二重に入れない）
        merger.add(heard)
        ledger.transcribedFromPC(name, start: start, end: end, lines: heard.count)
        // 時計の区切りがここまで届いたのと同じに扱う（iPhone の行を待たせすぎない）
        lastWatchEnd = max(lastWatchEnd, end)
        // 家の PC で書けた区切りは、夜の聞き直しで文字起こしし直さない（transcribe と同じ）
        NightlyRecheck.markHaasDone(name)
        if votedFully { NightlyRecheck.markEnsembleDone(name) }
        return heard.count
    }

    /// PC から先に記録に入れた区切りの音声が、あとから届いた。文字にし直さず（行を二重にしない）、
    /// 聞き直し・「聞いて直す」・話者の確認に使えるよう、文字にし終えた音声と同じ置き場所に移す
    func pcFirstAudioArrived(_ url: URL, at time: Date) {
        let name = url.lastPathComponent
        // 同じ区切りが送り直されてきて、音声をもう残してあれば、二重に置かない
        if let kept = Storage.keptAudio(named: name), kept.path != url.path {
            try? FileManager.default.removeItem(at: url)
            pendingCount = Storage.pendingChunks().count
            return
        }
        ledger.received(url, at: time)
        Storage.keep(url)
        Tally.add(PCFirst.audioLaterKey)
        // 話者は、行を書き出したあとで付ける（labelPCFirstSpeakers）
        if speakerLabelsOn { PCFirst.addSpeakersPending(name) }
        // PC から受け取って置いておいた答えと「仮」は、もう要らない
        finishedChunk(name)
        pendingCount = Storage.pendingChunks().count
    }

    /// PC から先に記録に入れた区切りの音声が届いたら、話者の無い行に話者を付ける（1回に6つまで）。
    /// 付け方は「話者を直す」と同じ relabel（記録とドキュメントの行をその場で直す）。聞き分けは transcribe と同じ
    /// speakerNames を使う。名前のある人を合わせたり名前を変えたりはしない。手で直した行・話者のある行・放送の行には触らない。
    /// 「記録に出さない」にした人の声だった行は、話者なしのまま残す（自動では消さない）
    func labelPCFirstSpeakers() async {
        let pending = PCFirst.speakersPending()
        guard !pending.isEmpty else { return }
        var done = 0
        for name in pending {
            if Task.isCancelled || done >= 6 { return }
            // まだ書き出していない行が残っていれば、次の機会に
            if merger.holds(name) { continue }
            PCFirst.removeSpeakersPending(name)
            guard speakerLabelsOn, let url = Storage.keptAudio(named: name), let start = Storage.startDate(of: url) else {
                Tally.add(PCFirst.speakersSkippedKey)
                continue
            }
            done += 1
            let duration = Self.duration(of: url)
            let days = Set([start, start.addingTimeInterval(max(duration, 1))].map { dayFormatter.string(from: $0) })
            // 型を書いて小分けにする（一つの式だと、コンパイラーが型を決めきれない）
            var found: [ConversationLog.Line] = []
            for day in days.sorted() {
                for conversation in conversations.conversations(on: day) {
                    for line in conversation.lines where line.audio == name {
                        let unlabeled: Bool = line.speakerID == nil && line.speaker == nil
                        let plain: Bool = line.media == nil && line.checked != true
                        if unlabeled && plain { found.append(line) }
                    }
                }
            }
            let targets: [ConversationLog.Line] = found.sorted { $0.time < $1.time }
            guard !targets.isEmpty else {
                Tally.add(PCFirst.speakersSkippedKey)
                continue
            }
            let offsets = targets.map { max(0, $0.offset ?? $0.time.timeIntervalSince(start)) }
            let ends: [TimeInterval?] = targets.map { $0.end }
            let names = await speakerNames(for: offsets, in: url, context: places.context(at: start),
                                           selfLevel: officeFilter.selfLevel(watch: true),
                                           expected: expectedSpeakers(at: start, fromWatch: true), ends: ends,
                                           hints: s29rHints(at: start, duration: Self.duration(of: url), fromWatch: true,
                                                            noise: nil, speech: nil, chain: false))
            let hiddenIDs = Set(people.filter { $0.hidden == true }.map(\.id))
            var byPerson: [String: Set<Date>] = [:]
            for i in names.indices where i < targets.count {
                guard let segment = names[i], !hiddenIDs.contains(segment.personID) else { continue }
                byPerson[segment.personID, default: []].insert(targets[i].time)
            }
            var labeled = 0
            for (id, times) in byPerson {
                await relabel(to: id) { line in
                    line.audio == name && line.speakerID == nil && line.speaker == nil && line.media == nil
                        && line.checked != true && times.contains(line.time)
                }
                labeled += times.count
            }
            Tally.add(PCFirst.speakersKey, labeled)
        }
    }

    /// その時刻に使う言葉の組。登録した場所にいればその場所で、分からなければ時刻（平日8〜19時は職場）で決める。
    /// 会話を前の会話とつなぐ（本人が押したとき）。つないだ間の長さを区切りの学びに残す（2026-11-06）
    /// 会話の見出しの場所の名前を直す。直した名前は、その会話の始まりの位置で覚える（位置は 7 日分しか残らないので、
    /// それより前の会話は見出しだけ直す。2026-11-16。強化案 89。PlaceNames.swift）
    func renameConversationPlace(first: Date, starts: [Date], day: String, to name: String) async {
        guard let cleaned = PlaceNameRules.clean(name) else { return }
        if let point = places.fixPoint(at: first) {
            PlaceNameBook.shared.fix(name: cleaned, latitude: point.latitude, longitude: point.longitude, source: "conversation")
        } else {
            Tally.add("placename.nopoint")
        }
        await conversations.setPlace(cleaned, starts: starts, day: day)
    }

    func joinConversation(start: Date, day: String) async {
        guard let gap = await conversations.joinWithPrevious(start: start, day: day) else { return }
        ConversationGap.record(joined: true, gap: gap)
        Tally.add("talk.joined")
    }

    /// 会話をその行の前で分ける（本人が押したとき）
    func splitConversation(start: Date, at time: Date, day: String) async {
        guard let gap = await conversations.split(start: start, at: time, day: day) else { return }
        ConversationGap.record(joined: false, gap: gap)
        Tally.add("talk.split")
    }

    func vocabularyContext(at time: Date) -> SpeakerLabeler.Context {
        // 2026-11-26: 時刻で決めるときは、休みの日（土日・祝日・有休などの終日の予定）を職場にしない
        places.registeredContext(at: time) ?? calendar.context(at: time) ?? (isDayOff(time) ? .other : Vocabulary.context(byTime: time))
    }

    /// その場で聞き取ってほしい言葉（名前を付けた人の名前も入れる）。
    /// 渡せる数に上限があるので、いま出そうな順に並べて渡す（2026-11-10。WordHeat.swift）。
    /// 精度の物差しで「登録の順のほうが良い」と出たら、登録の順に戻る（benchAdopt.registeredOrder）
    func keywords(for context: SpeakerLabeler.Context) -> [String] {
        let registered = registeredWords(for: context)
        if UserDefaults.standard.bool(forKey: Self.registeredOrderKey) { return registered }
        return heatOrdered(registered, context: context)
    }

    static let registeredOrderKey = "benchAdopt.registeredOrder"

    /// 登録の順のままの言葉（前の渡し方。見比べにも使う）
    func registeredWords(for context: SpeakerLabeler.Context) -> [String] {
        let names = people
            .filter { $0.isNamed && !$0.isSelf && ($0.context == nil || $0.context == context) }
            .map(\.displayName)
        return vocabulary.words(for: context, names: names)
    }

    /// いま出そうな順に並べ替えた言葉（直しの正しい書き方と、登録して7日以内の言葉は先に出す）
    func heatOrdered(_ registered: [String], context: SpeakerLabeler.Context, now: Date = .now) -> [String] {
        let pinned = vocabulary.fixes(for: context).map(\.right)
            + vocabulary.recentlyAdded(since: now.addingTimeInterval(-7 * 86_400))
        return wordHeat.ordered(registered, pinned: pinned, now: now)
    }

    /// 最近の出方を数える言葉（登録した言葉のすべて・直しの正しい書き方・名前を付けた人の名前）
    func heatWords() -> [String] {
        var words: [String] = []
        for group in Vocabulary.Group.allCases { words += vocabulary.words(in: group) }
        words += vocabulary.fixes.map { $0.right }
        words += people.filter { $0.isNamed && !$0.isSelf }.map { $0.displayName }
        return words
    }

    /// 書いた行を数える（仕事と仕事以外の行・自信の低い行・登録した書き方で直した行・登録した言葉の先回り）。
    /// 残すのは数だけで、言葉や文は残さない。数えたあとで、出てきた言葉を「ついさっき出た言葉」として覚える。
    /// sent はその区切りを聞くときに渡した言葉（2026-11-10。WordHeat.swift・NightReport.swift）
    func tallyWritten(texts: [String], confidence: [Double?], fixedLines: Int, sent: [String],
                      context: SpeakerLabeler.Context, at time: Date) {
        guard !texts.isEmpty else { return }
        let side = context == .work ? "work" : "other"
        Tally.add(side + ".lines", texts.count, at: time)
        Tally.add(side + ".unsure", confidence.filter { ($0 ?? 1) < ConversationLog.Line.uncertainBelow }.count, at: time)
        Tally.add("wordfix." + side, fixedLines, at: time)
        let joined = texts.joined(separator: "\n")
        if context == .work {
            let limit = HomePC.hintLimit(speed: homePC.speed)
            let registered = registeredWords(for: context)
            let reach = HintOrder.reach(text: joined, words: registered,
                                        sent: HintOrder.window(sent, limit: limit),
                                        registered: HintOrder.window(registered, limit: limit))
            Tally.add("reach.heard", reach.heard, at: time)
            Tally.add("reach.in", reach.inSent, at: time)
            Tally.add("reach.inOld", reach.inRegistered, at: time)
        }
        wordHeat.noteHeard(joined, words: heatWords(), at: time)
        if context == .work { workDigestReminderOnWork(at: time) }  // 退勤の頃の知らせ（その日の1回目だけ用意する）
    }

    /// 時刻の分からない行に、前後の分かっている時刻のあいだを文字数で割り振った時刻を付ける。
    private static func fillOffsets(_ entries: [(offset: TimeInterval?, text: String)],
                                    duration: TimeInterval) -> [TimeInterval] {
        var offsets = entries.map { $0.offset }
        guard !offsets.isEmpty else { return [] }
        if offsets[0] == nil { offsets[0] = 0 }
        var i = 1
        while i < offsets.count {
            guard offsets[i] == nil else { i += 1; continue }
            let anchor = i - 1
            var next = i
            while next < offsets.count, offsets[next] == nil { next += 1 }
            let from = offsets[anchor] ?? 0
            let to = max(from, next < offsets.count ? offsets[next] ?? duration : duration)
            let total = Double(entries[anchor..<next].reduce(0) { $0 + max(1, $1.text.count) })
            var done = Double(max(1, entries[anchor].text.count))
            for k in i..<next {
                offsets[k] = from + (to - from) * done / total
                done += Double(max(1, entries[k].text.count))
            }
            i = next
        }
        return offsets.map { $0 ?? 0 }
    }

    /// 各行を、その時間にいちばん長く話していた人に結びつける。聞き分けがオフ・失敗したときは nil。
    private func speakerNames(for offsets: [TimeInterval], in url: URL,
                              context: SpeakerLabeler.Context?, selfLevel: Float?,
                              expected: Set<String> = [], segments known: [SpeakerLabeler.Segment]? = nil,
                              ends: [TimeInterval?] = [], hints: S29RHints = S29RHints()) async -> [SpeakerLabeler.Segment?] {
        let none = [SpeakerLabeler.Segment?](repeating: nil, count: offsets.count)
        guard speakerLabelsOn else { return none }
        var found = known
        if found == nil {
            found = try? await speakers.label(url, context: context, strictness: speakerStrictness,
                                              selfLevel: selfLevel, expected: expected, hints: hints)
        }
        guard let segments = found, !segments.isEmpty else { return none }
        let chunkEnd = Self.duration(of: url)
        return offsets.indices.map { i in
            let from = offsets[i]
            let next = i + 1 < offsets.count ? offsets[i + 1] : chunkEnd
            // 行の終わりが分かっていれば、そこまで（次の行までの間の別の人の声を数えない。2026-11-06）
            let to = i < ends.count ? min(next, ends[i] ?? next) : next
            // 行の時間に、いちばん長く話していた人（同じ人の区間は足し合わせる）
            var total: [String: TimeInterval] = [:]
            for segment in segments { total[segment.personID, default: 0] += overlap(segment, from, to) }
            guard let best = total.max(by: { $0.value < $1.value }), best.value > 0 else { return nil }
            return segments.first { $0.personID == best.key }
        }
    }

    /// この区切りにいそうな人（名前のある人だけ。自分は除く）：直前10分の区切りで聞こえた人と、前後15分の予定の出席者
    private func expectedSpeakers(at start: Date, fromWatch: Bool) -> Set<String> {
        var names: [String] = []
        if let recent = recentPeople[fromWatch]?.before(start, within: 600) { names += recent }
        names += calendar.events(from: start.addingTimeInterval(-900), to: start.addingTimeInterval(900)).flatMap(\.attendees)
        // 会議モードの会議の参加者
        names += MeetingMode.session(at: start)?.attendees ?? []
        // 「今から A さんと」で押した人（s29 の 声23。名前付け担当が s29.withNow に書く。S29RWithNow）
        let withNow = S29RWithNow.ids(from: start, to: start.addingTimeInterval(300))
        guard !names.isEmpty || !withNow.isEmpty else { return [] }
        return Set(people.filter { p in
            p.isNamed && !p.isSelf && p.hidden != true
                && (withNow.contains(p.id) || names.contains { Self.sameName($0, p.displayName) })
        }.map(\.id))
    }

    private func overlap(_ s: SpeakerLabeler.Segment, _ from: TimeInterval, _ to: TimeInterval) -> TimeInterval {
        max(0, min(s.end, to) - max(s.start, from))
    }

    /// 音声ファイルそのものが壊れているときのエラー（'dta?' 'typ?' 'fmt?' 'pck?'）
    private static func isBrokenAudio(_ error: Error) -> Bool {
        let e = error as NSError
        let codes: Set<Int> = [1685348671, 1954115647, 1718449215, 1885563711]
        return e.domain == "com.apple.coreaudio.avfaudio" && codes.contains(e.code)
    }

    private static func duration(of url: URL) -> Double {
        guard let file = try? AVAudioFile(forReading: url) else { return 0 }
        return Double(file.length) / file.processingFormat.sampleRate
    }

    /// iPhone で録音中の最新ファイルはまだ書き込み中なので飛ばす（時計の区切りは書き終わってから届く）。
    private func isActiveChunk(_ url: URL) -> Bool {
        isRecording && !Storage.isFromWatch(url)
            && url.lastPathComponent == recorder.writingURL?.lastPathComponent
    }
}
