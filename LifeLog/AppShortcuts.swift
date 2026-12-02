import AppIntents
import UIKit

/// ショートカット App・アクションボタン・Siri から使える操作。
struct LifeLogShortcuts: AppShortcutsProvider {
    // s46（2026-12-01）: 本人が使うのは録音のオン・オフだけなので 4 つにした。前に並べていた「記録に聞く」「朝のまとめを聞く」
    // 「印を付ける」などはショートカットの一覧にも出さない（isDiscoverable = false。コントロールセンターのボタンは今までどおり）
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: StartRecordingIntent(),
                    phrases: ["\(.applicationName)の録音をオンにする", "\(.applicationName)で録音"],
                    shortTitle: "この端末の録音をオン",
                    systemImageName: "record.circle.fill")
        AppShortcut(intent: StopRecordingIntent(),
                    phrases: ["\(.applicationName)の録音をオフにする"],
                    shortTitle: "この端末の録音をオフ",
                    systemImageName: "stop.circle")
        AppShortcut(intent: WatchRecordOnIntent(),
                    phrases: ["\(.applicationName)で時計の録音をオンにする"],
                    shortTitle: "時計の録音をオン",
                    systemImageName: "applewatch.radiowaves.left.and.right")
        AppShortcut(intent: WatchRecordOffIntent(),
                    phrases: ["\(.applicationName)で時計の録音をオフにする"],
                    shortTitle: "時計の録音をオフ",
                    systemImageName: "applewatch.slash")
    }
}

/// 「今日の宿題」（2026-11-10）。期限を過ぎた・今日までの仕事の頼まれごとと、今日の仕事のまとめの宿題を答える
struct HomeworkIntent: AppIntent {
    static let title: LocalizedStringResource = "今日の宿題"
    // s46（2026-12-01）: ショートカットの一覧に出さない（本人が使うのは録音のオン・オフと自動化の分だけ）。ボタン・Siri 以外の呼び出しは今までどおり
    static let isDiscoverable = false
    static let description: IntentDescription? = IntentDescription("LifeLog の頼まれごと帳から、今日までの仕事のものを5つまで答えます。")
    static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        .result(dialog: IntentDialog(stringLiteral: Recall.homework?() ?? "LifeLog の準備ができていません。一度アプリを開いてください。"))
    }
}

/// 「仕事のまとめを取り込む」（2026-11-10）。ショートカットの共有シートから、スクショ・写真・文を渡す。
/// 文字の読み取りは iPhone の中。アプリを開いて、取り込む画面に入れておく（中身を確かめてから「入れる」を押す）
struct ImportDigestIntent: AppIntent {
    static let title: LocalizedStringResource = "仕事のまとめを取り込む"
    static let description: IntentDescription? = IntentDescription("スクショ・写真・文を LifeLog の「仕事のまとめを取り込む」画面に入れて開きます。")
    static let openAppWhenRun = true

    @Parameter(title: "スクショ・写真")
    var images: [IntentFile]?

    @Parameter(title: "文")
    var text: String?

    @MainActor
    func perform() async throws -> some IntentResult {
        var pieces: [String] = []
        var reads: [String] = []
        var photos: [Data] = []
        // s36 細1: "workphoto30" があれば 30 枚まで（無ければ 12）。超えた枚数は取り込む画面の中で知らせる（知らせは出さない）
        let cap: Int = S36APhotoRules.limit(S27WBook.pipeline?.homePC.features ?? [])
        var dropped = 0
        if let text, !text.isEmpty { pieces.append(text) }
        let words: [String] = S50OCRLayout.digestWords()          // s50
        for file in images ?? [] {
            guard let image = UIImage(data: file.data) else { continue }
            let read: String = await Pipeline.recognizeDigestText(image, words: words)
            if !read.isEmpty { reads.append(read) }
            // s35: 写真そのものも縮めて預ける（取り込む画面の「入れる」のあと、家の PC が受けるときだけ送る）
            if photos.count >= cap {
                dropped += 1
            } else if let small = await S35PhotoRules.jpeg(image) {
                photos.append(small)
            }
        }
        // s49: 画面の飾りの行を落とし、写真どうしの重なりを 1 回に（S49DigestFix.swift）
        let joined: String = S49OCR.join(reads)
        if !joined.isEmpty { pieces.append(joined) }
        DigestInbox.putPhotos(photos, dropped: dropped)
        DigestInbox.put(pieces.joined(separator: "\n"))
        return .result()
    }
}

/// ショートカットから渡された「仕事のまとめ」の文を、アプリが取り込む画面を開くまで預かる（2026-11-10）
@MainActor
enum DigestInbox {
    /// アプリの準備ができていれば、すぐ取り込む画面を開く（Pipeline が入れる）
    static var opened: ((String) -> Void)?
    private static var waiting: String?
    /// s35: 一緒に渡された写真（縮めた JPEG・メモリの中だけ）。取り込む画面が開いたら取り出す
    private static var photos: [Data] = []
    /// s36 細1: 上限を超えて預からなかった枚数（取り込む画面の中で「N 枚までです」と出す）
    private static var dropped = 0

    static func putPhotos(_ list: [Data], dropped: Int = 0) {
        photos = Array(list.prefix(S35PhotoRules.maxLimit))
        self.dropped = dropped + max(0, list.count - S35PhotoRules.maxLimit)
    }

    /// 預かっている写真（取り出したら消す）
    static func takePhotos() -> [Data] {
        defer { photos = [] }
        return photos
    }

    /// 預からなかった枚数（取り出したら 0）
    static func takeDropped() -> Int {
        defer { dropped = 0 }
        return dropped
    }

    static func put(_ text: String) {
        if let opened {
            opened(text)
        } else {
            waiting = text
        }
    }

    /// 預かっている文（取り出したら消す）
    static func take() -> String? {
        defer { waiting = nil }
        return waiting
    }
}

/// 「さっき何て言った？」（2026-11-06）。直近10分の記録の最後の3行を読み上げる
struct RecentWordsIntent: AppIntent {
    static let title: LocalizedStringResource = "さっき何て言った？"
    // s46（2026-12-01）: ショートカットの一覧に出さない（本人が使うのは録音のオン・オフと自動化の分だけ）。ボタン・Siri 以外の呼び出しは今までどおり
    static let isDiscoverable = false
    static let description: IntentDescription? = IntentDescription("LifeLog の直近10分の記録から、最後の3行を答えます。")
    /// 記録の中身なので、ロックを外してから
    static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        .result(dialog: IntentDialog(stringLiteral: Recall.recent?() ?? "LifeLog の準備ができていません。一度アプリを開いてください。"))
    }
}

/// 「この人と前回何を話した？」（2026-11-06）
struct LastTalkIntent: AppIntent {
    static let title: LocalizedStringResource = "この人と前回何を話した？"
    // s46（2026-12-01）: ショートカットの一覧に出さない（本人が使うのは録音のオン・オフと自動化の分だけ）。ボタン・Siri 以外の呼び出しは今までどおり
    static let isDiscoverable = false
    static let description: IntentDescription? = IntentDescription("名前を言うと、その人と話したいちばん新しい会話の見出しと要点を答えます。")
    static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

    @Parameter(title: "名前")
    var name: String

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        .result(dialog: IntentDialog(stringLiteral: Recall.lastTalk?(name) ?? "LifeLog の準備ができていません。一度アプリを開いてください。"))
    }
}

/// 「支払いを記録」（2026-11-09）。ショートカットの「取引」オートメーション（ウォレットでかざしたとき）から呼ぶ。
/// 時刻はこれが動いた時刻。店・金額・カードは、オートメーションの「ショートカットの入力」の「販売者」「金額」「カードまたはパス」を渡す
/// （カードによっては空で届く。空でも、払った時刻は残る）。端末の中（card-taps.jsonl）だけに置く。
struct RecordPaymentIntent: AppIntent {
    static let title: LocalizedStringResource = "支払いを記録"
    static let description: IntentDescription? = IntentDescription("ウォレットで払った時刻と、店・金額・カードを LifeLog に残します。行ったお店の答え合わせに使います。")
    static let openAppWhenRun = false

    @Parameter(title: "店")
    var shop: String?

    @Parameter(title: "金額")
    var amount: String?

    @Parameter(title: "カード")
    var card: String?

    @MainActor
    func perform() async throws -> some IntentResult {
        try CardTap.append(CardTap.make(shop: shop, amount: amount, card: card, at: .now))
        CardTap.added?()
        return .result()
    }
}
