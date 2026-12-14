import Foundation

// 2026-12-14 外部レビュー 2 回目（その 3。2026-12-15 に入れた）: 設定と点検の並び・「今日」の枠。
// 項目は消さず、まとめる・並べ替える・重複を外すだけ。保存のキー（UserDefaults・AppStorage）と値は変えない。
// テストは LifeLogTests/R1215UITests.swift。
// - 設定: いちばん上を「点検／設定」の切り替えにする。点検は「いま本人がすること」を先に、ほかは下へ。
//   設定は「探す」1 つ・よく使う（前の「よく変える設定」と「よく使う設定」を 1 つに）・あとは目的ごと。
//   「どこ？」と「設定を探す」は 1 つの「探す」に（結果は「画面」と「スイッチ」に分けて出す）。
//   「ほかの設定」は「くわしい設定」に 1 つにまとめた。前の名前は探す語に残す
// - 今日: 「今日は上の 3 枚だけ」のときは、枠を「録音の状態」「次にやること」「本人の対応が要ること」の 3 つだけにする。
//   入らないものは「ほかのカード」（次にやることの最後の行）に畳む。下の録音の帯は今までどおり

// MARK: - 今日の 3 つの枠

enum R1215TodayFrame: String, CaseIterable, Identifiable, Sendable {
    case recording, next, action

    var id: String { rawValue }

    var title: String {
        switch self {
        case .recording: return "録音の状態"
        case .next: return "次にやること"
        case .action: return "本人の対応が要ること"
        }
    }

    var symbol: String {
        switch self {
        case .recording: return "waveform"
        case .next: return "arrow.forward.circle"
        case .action: return "hand.point.up.left"
        }
    }
}

/// 「今日」に出るもの（カードと、カードでない 1 行）
enum R1215TodayItem: Hashable, Sendable {
    /// S24Today のカード（record は畳んだ「今日の記録」）
    case card(S24Today.Card)
    /// 仕事: 宿題 N・会議 N の 1 行（S27WTodaySection）
    case work
    /// すきまに 1 件（S26UGapSection）
    case gap
    /// 本人の操作待ち（S26UWaitingTodaySection）
    case waiting
    /// 止まっているもの（S33ATodaySection）
    case stopped
    /// よく変える設定 3 つ（S26UTodayQuickSection）
    case quickSettings
    /// ふり返りの入口（S64TodayLookBackRow）
    case lookBack
    /// ラーメンの 1 押し（S33ARamenSection）
    case ramen
    /// 「ほかのカード」を開く行（開くと、畳んだものがこの行のすぐ下に出る）
    case more
}

struct R1215TodayPlan: Equatable, Sendable {
    struct Frame: Equatable, Sendable {
        let frame: R1215TodayFrame
        let items: [R1215TodayItem]
    }

    /// 枠（いつも 3 つ・この順）
    let frames: [Frame]
    /// 「ほかのカード」に畳むもの
    let more: [R1215TodayItem]

    func items(_ frame: R1215TodayFrame) -> [R1215TodayItem] {
        frames.first { $0.frame == frame }?.items ?? []
    }

    /// 枠と「ほか」の全部（同じものが 2 回出ていないかを見るため）
    var all: [R1215TodayItem] { frames.flatMap(\.items) + more }
}

enum R1215Today {
    /// 下の帯（録る・印・会議・ライブ字幕）。枠の外で、並びも場所も変えない
    enum BarControl: String, CaseIterable, Sendable {
        case record, mark, meeting, live
    }

    /// 下の帯は「上の 3 枚だけ」かどうかで変わらない
    static func bar(fold: Bool) -> [BarControl] { BarControl.allCases }

    /// カードが入る枠
    static func frame(of card: S24Today.Card) -> R1215TodayFrame {
        switch card {
        case .hero, .s22, .record: return .recording
        case .alerts, .pcFeature: return .action
        default: return .next
        }
    }

    /// 本人が動かないと進まないので、「ほか」に畳まれていても枠に出すカード（あるときだけ中身が出る）
    static let pulledUp: Set<S24Today.Card> = [.pcFeature]

    /// 「ほかのカード」の後ろに足す、カードでないもの（前は「今日」に直に並んでいた。消さずに畳む）
    static let moreExtras: [R1215TodayItem] = [.quickSettings, .ramen, .lookBack]

    /// 「上の 3 枚だけ」のときの並び。top と more は S33ABook.layout（本人の並び・畳んだカードを入れた後）の答え
    static func plan(top: [S24Today.Card], more: [S24Today.Card]) -> R1215TodayPlan {
        var seen: Set<R1215TodayItem> = []
        var recording: [R1215TodayItem] = []
        var next: [R1215TodayItem] = []
        var action: [R1215TodayItem] = []
        let pulled: [S24Today.Card] = more.filter { pulledUp.contains($0) }
        for card in top + pulled where card != .record {
            switch frame(of: card) {
            case .recording: add(.card(card), to: &recording, seen: &seen)
            case .next: add(.card(card), to: &next, seen: &seen)
            case .action: add(.card(card), to: &action, seen: &seen)
            }
        }
        // 今日の記録（今日の会話・最近の発言・いまの様子）は録音の状態の最後
        add(.card(.record), to: &recording, seen: &seen)
        add(.work, to: &next, seen: &seen)
        add(.gap, to: &next, seen: &seen)
        add(.waiting, to: &action, seen: &seen)
        add(.stopped, to: &action, seen: &seen)
        var rest: [R1215TodayItem] = []
        for card in more where card != .record {
            add(.card(card), to: &rest, seen: &seen)
        }
        for extra in moreExtras {
            add(extra, to: &rest, seen: &seen)
        }
        if !rest.isEmpty { next.append(.more) }
        let frames: [R1215TodayPlan.Frame] = [
            R1215TodayPlan.Frame(frame: .recording, items: recording),
            R1215TodayPlan.Frame(frame: .next, items: next),
            R1215TodayPlan.Frame(frame: .action, items: action),
        ]
        return R1215TodayPlan(frames: frames, more: rest)
    }

    private static func add(_ item: R1215TodayItem, to list: inout [R1215TodayItem], seen: inout Set<R1215TodayItem>) {
        if seen.insert(item).inserted { list.append(item) }
    }

    /// 「本人の対応が要ること」に出すものが何も無いか（無いときは「いまはありません」の 1 行を出す）
    static func actionEmpty(alerts: Bool, pcOld: Bool, waiting: Int, stopped: Bool) -> Bool {
        !alerts && !pcOld && waiting <= 0 && !stopped
    }

    /// 1 つの名前（「ほかのカード」の行に並べる）
    static func name(_ item: R1215TodayItem) -> String {
        switch item {
        case .card(let card): return S33AOrder.title(card)
        case .work: return "仕事"
        case .gap: return "すきまに 1 件"
        case .waiting: return "本人の操作待ち"
        case .stopped: return "止まっているもの"
        case .quickSettings: return "よく変える設定"
        case .lookBack: return "ふり返り"
        case .ramen: return "ラーメン"
        case .more: return "ほかのカード"
        }
    }

    /// 「ほかのカード（…）」の中の文（初めの 5 つ・多ければ「など」）
    static func moreDetail(_ rest: [R1215TodayItem], limit: Int = 5) -> String {
        let names: [String] = rest.prefix(limit).map { name($0) }
        let tail: String = rest.count > limit ? " など" : ""
        return names.joined(separator: "・") + tail
    }
}

// MARK: - 設定と点検の並び

enum R1215Settings {
    /// 設定のシートの段（上から）
    enum Block: String, CaseIterable, Sendable {
        /// 「点検／設定」の切り替え（いつもいちばん上）
        case picker
        // 点検
        /// いま本人がすること（操作待ち・署名の期限・時計の版・家の PC の版。無ければ「ありません」の 1 行）
        case actNow
        /// 自動で直した数（S34ACheckSection）
        case autoFixed
        /// 調子（引き算の版は主なものと「ほかの点検」。切ると前の並び）
        case checkMain
        /// 機械がしたこと・済んだ操作待ち
        case machine
        // 設定
        /// 探す（画面とスイッチ。前の「どこ？」と「設定を探す」）
        case search
        /// よく使う（前の「よく変える設定」と「よく使う設定」）
        case frequent
        /// 転送を一時的に遅らせる（電池優先）
        case batteryFirst
        /// 場面のセット
        case scene
        /// 仕事の画面
        case work
        /// 写真から仕事のまとめを拾う
        case photo
        /// ふだん（Face ID・Claude）
        case everyday
        /// 前の並び（引き算の版を切ったとき。場面・見た目・説明・録り方の組・ふだん・休日・写真）
        case fullRest
        /// くわしい設定（前の「ほかの設定」も中に）と、引き算の版のスイッチ
        case more
    }

    /// 段の並び。check は「点検」を見ているか、simple は引き算の版か
    static func blocks(check: Bool, simple: Bool) -> [Block] {
        if check {
            return [.picker, .actNow, .autoFixed, .checkMain, .machine]
        }
        let head: [Block] = [.picker, .search, .frequent, .batteryFirst]
        let rest: [Block] = simple ? [.scene, .work, .photo, .everyday] : [.fullRest]
        return head + rest + [.more]
    }

    /// 「よく使う」のスイッチの候補から外すもの（同じ設定のページに固定で出しているもの。同じものを 2 回出さない）
    static func quickExcluding(simple: Bool) -> Set<String> {
        var out: Set<String> = [S40BatteryFirst.key, S25USimple.key, S26UQuick.scene]
        // 前の並びでは録り方の組（S21PresetSection）も同じページにある
        if !simple { out.insert(S26UQuick.preset) }
        return out
    }

    /// 同じ設定のページに行として出している画面（「よく使う」の画面から外す）
    static let pageScreenIDs: Set<String> = ["detailedSettings"]

    /// 「よく使う」に出す画面（家の PC が数えた順のまま、ページにある画面と重なりを外す）
    static func frequentScreens(_ rows: [S33AWhereEntry], onPage: Set<String> = pageScreenIDs) -> [S33AWhereEntry] {
        var seen: Set<String> = onPage
        var out: [S33AWhereEntry] = []
        for row in rows where seen.insert(row.id).inserted {
            out.append(row)
        }
        return out
    }
}

// MARK: - 点検の「いま本人がすること」

enum R1215Check {
    enum Row: String, CaseIterable, Sendable {
        /// 署名の期限が近い（切れるとアプリが起動しなくなる）
        case signExpiry
        /// 本人の操作待ち
        case waiting
        /// 時計の版が古いまま
        case watchLag
        /// 家の PC の LifeLog PC が古い
        case pcOld
    }

    /// 本人が動かないと進まないものだけ（この順）
    static func rows(signNear: Bool, waiting: Int, watchLag: Bool, pcOld: Bool) -> [Row] {
        var out: [Row] = []
        if signNear { out.append(.signExpiry) }
        if waiting > 0 { out.append(.waiting) }
        if watchLag { out.append(.watchLag) }
        if pcOld { out.append(.pcOld) }
        return out
    }
}

// MARK: - 探す（画面とスイッチ）

/// 探すに出すスイッチ 1 つ（S22SettingEntry の名前だけ。画面の外でも試せるように）
struct R1215SwitchInfo: Equatable, Sendable {
    let id: String
    let label: String
    let group: String
}

enum R1215Search {
    /// まとめた入口の行（前の名前は言い換えに残す。どれも前からある画面を開く）
    static let extraEntries: [S33AWhereEntry] = [
        S33AWhereEntry(id: "r1215.switches", name: "スイッチの一覧（変えた所だけ・初めに戻す）",
                       aliases: ["設定を探す", "変えた所だけ", "初めに戻す", "全部初めに戻す", "スイッチ"],
                       place: "設定と点検", target: .view("s22SettingsSearch")),
        S33AWhereEntry(id: "r1215.frequent", name: "よく使う設定",
                       aliases: ["よく変える設定", "よく触る設定", "録り方の組", "場面のセット"],
                       place: "設定と点検", target: .view("r1215Frequent")),
        S33AWhereEntry(id: "r1215.moreCheck", name: "ほかの点検",
                       aliases: ["時計の遅れ", "実機の確かめ", "控えと掃除", "登録の控え", "記録の掃除", "反映の見張り"],
                       place: "設定と点検", target: .view("s25uMoreCheck")),
        S33AWhereEntry(id: "r1215.toc", name: "画面の目次",
                       aliases: ["どこ？", "どこ", "目次", "画面と機能を探す"],
                       place: "設定と点検", target: .view("r1215Toc")),
    ]

    /// 前の「ほかの設定」の中身を「くわしい設定」に入れたので、その名前と中身の名前を「くわしい設定」の言い換えに足す
    static let mergedAliases: [String: [String]] = [
        "detailedSettings": ["ほかの設定", "見た目", "寝ているあいだ", "説明", "録り方の組", "朝と夜の知らせ", "知らせと claude",
                             "休日", "職場の会話も claude で"],
    ]

    /// 探す画面の行（どこ？の目次に、まとめた入口を足したもの。同じ id は 1 回だけ）
    static let entries: [S33AWhereEntry] = merge(S33AWhere.shown, extra: extraEntries, aliases: mergedAliases)

    static func merge(_ list: [S33AWhereEntry], extra: [S33AWhereEntry], aliases: [String: [String]]) -> [S33AWhereEntry] {
        var seen: Set<String> = []
        var out: [S33AWhereEntry] = []
        for e in list + extra where seen.insert(e.id).inserted {
            var words: [String] = e.aliases
            for w in aliases[e.id] ?? [] where !words.contains(w) { words.append(w) }
            out.append(S33AWhereEntry(id: e.id, name: e.name, aliases: words, place: e.place, target: e.target))
        }
        return out
    }

    /// 目次（空で開いたとき）。目次そのものへの行は出さない
    static func toc() -> [S33AWhereGroup] {
        S33AWhere.toc(entries.filter { $0.id != "r1215.toc" })
    }

    /// 画面を探す（並びは S33AWhere.search と同じ）
    static func screens(_ query: String) -> [S33AWhereEntry] {
        S33AWhere.search(query, in: entries)
    }

    /// スイッチの言い換え（名前に無い言い方）
    static let switchAliases: [String: [String]] = [
        S40BatteryFirst.key: ["電池優先", "電池", "遅らせる"],
        S24Today.foldKey: ["上の 3 枚だけ", "今日の枠"],
        S25USimple.key: ["引き算", "少なく見せる"],
    ]

    /// スイッチを探す。語を空白で分け、どの語も名前・組・言い換えのどれかに入っているもの（一覧の順・同じ id は 1 回）
    static func switches(_ query: String, in list: [R1215SwitchInfo]) -> [String] {
        let words: [String] = query.split(whereSeparator: { $0 == " " || $0 == "　" })
            .map { S33AWhere.normalize(String($0)) }
            .filter { !$0.isEmpty }
        guard !words.isEmpty else { return [] }
        var seen: Set<String> = []
        var out: [String] = []
        for s in list {
            var hay: [String] = [S33AWhere.normalize(s.label), S33AWhere.normalize(s.group)]
            hay += (switchAliases[s.id] ?? []).map { S33AWhere.normalize($0) }
            let ok: Bool = words.allSatisfy { w in hay.contains { $0.contains(w) } }
            if ok && seen.insert(s.id).inserted { out.append(s.id) }
        }
        return out
    }
}
