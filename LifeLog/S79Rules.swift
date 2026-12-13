import Foundation

// s79（2026-12-13）アプリ担当の決まり。番号は母艦の docs/system-proposal-2026-11-13.md の「追記 33」。
// 動きは S79Book.swift、設定の画面は S79Views.swift、時計と共通の決まりは Shared/Audio/S79WatchWake.swift。
// テストは LifeLogTests/S79Tests.swift。止め方・確かめ方・実機で試すことは docs/s79-app.md。
// 数はどれも仮（実機の数を見て直す。数は Tally の s79.* で見る）。
//
// - 33-1  開かれない知らせを機械が自分で便りへ下げる（14 日で 5 回以上出て、開かれたのが 1 回以下。戻せる）
// - 33-2  朝の知らせを 1 通に（朝の便りを「昨日と今日」に混ぜる）
// - 33-3  問いは知らせで出さず、アプリを開いたときの 1 問だけに
// - 33-5  「時計の電池が切れそう」の知らせをやめる
// - 33-6  「時計の録音が届いていません」を 3 つに分け、いつもの待ちで鳴らすのは「録るはずなのに録っていない」だけ
// - 33-12 時計のアプリが終わっていたら iPhone から起こす（初めはオフ）
// - 33-15 電池優先のままでも、危ない時間だけ iPhone を待機させる
// - 33-28 遅れて届いた日は、届ききってから 1 日のまとめを作り直す（1 日 1 回まで）
// - 33-35 アプリを開いたら 3 分だけ iPhone も録る（初めはオフ）
// - 33-39 iPad の人物N を iPhone の帳面に寄せる（声の近さが高い組だけ）
// - 33-40 遅れて届いた区切りを、音の時刻で元の会話につなぐ（夜に 1 回）
// - 33-42 長い会話は分けて見出し・まとめを頼む

// MARK: - 設定（どれも切れば前の動きに戻る）

enum S79Settings {
    static let autoQuietKey = "s79.autoQuiet"
    static let morningOneKey = "s79.morningOne"
    static let askInAppKey = "s79.askInApp"
    /// 「時計の電池が切れそう」の知らせを出す（初めはオフ＝出さない）
    static let watchBatteryNoticeKey = "s79.watchBatteryNotice"
    static let gapKindsKey = "s79.gapKinds"
    static let wakeWatchKey = S79WatchWake.onKey
    static let riskStandbyKey = "s79.riskStandby"
    static let lateSummaryKey = "s79.lateSummary"
    static let openProbeKey = "s79.openProbe"
    static let peerMergePhoneKey = "s79.peerMergePhone"
    static let stitchLateKey = "s79.stitchLate"
    static let longSplitKey = "s79.longSplit"

    /// 初めの値（ここに無い鍵はオフ）
    static func defaultOn(_ key: String) -> Bool {
        switch key {
        case autoQuietKey, morningOneKey, askInAppKey, gapKindsKey, lateSummaryKey,
             peerMergePhoneKey, stitchLateKey, longSplitKey:
            true
        default:
            // 時計を起こす（33-12）・開いたら 3 分録る（33-35）・電池の知らせ（33-5）は初めはオフ。
            // 危ない時間だけ待機（33-15）も iPhone の電池を使うので初めはオフ（案のとおり先に 2 日測る。2026-12-14 のレビュー）
            false
        }
    }

    static func isOn(_ key: String, defaults: UserDefaults = .standard) -> Bool {
        (defaults.object(forKey: key) as? Bool) ?? defaultOn(key)
    }
}

// MARK: - 33-1 開かれない知らせを便りへ下げる

enum S79AutoQuiet {
    /// 数える日数（仮）
    static let days = 14
    /// これだけ出て（仮）
    static let minShown = 5
    /// 開かれた・ボタンで答えたのがこれ以下なら（仮）、便りへ下げる
    static let maxOpened = 1

    /// 下げない種類（録音が止まった系・期限・急ぎ・便りそのもの・朝のまとめ）。ほかに、別枠の道（S24NoticeRules.isPriority）も下げない
    static let protectedKinds: Set<String> = [
        "fresh", "taskDue", "signExpiry", "urgent", "remote", "bundle", "digest-morning", "digest-evening",
        "morning-brief", "taskFound", "promise", "home-pc", "other",
        // 「出かけますか？録音を始めますか」・iPhone の録音が止まった（2026-12-14 のレビュー）
        "knowGeo", "s23resumephone",
    ]

    /// 門（NoticeGate）を通らずに直に頼んでいる種類。下げても止まらないので候補にしない（2026-12-14 のレビュー。
    /// 前は「下げました」と画面に出るのに、知らせは出続けていた）
    static let ungated: Set<String> = ["brief", "review-nudge", "askQuestions", "know-weekly-talk", "placeAsk", "payments-monthly"]

    /// 下げてはいけない種類か
    static func isProtected(_ kind: String) -> Bool {
        if protectedKinds.contains(kind) { return true }
        if S24NoticeRules.isPriority(S24NoticeRules.lane(identifier: kind, category: "")) { return true }
        if S24NoticeRules.isPriority(S24NoticeRules.lane(identifier: "", category: kind)) { return true }
        return false
    }

    /// 14 日の数（Tally.sums）から、新しく下げる種類を選ぶ（名前の順）。
    /// kept は本人が「戻す」にした種類（二度と下げない）、already はもう下げてある種類
    static func candidates(sums: [String: Int], kept: Set<String>, already: Set<String>,
                           minShown: Int = minShown, maxOpened: Int = maxOpened) -> [String] {
        let prefix = "notice.shown."
        var out: [String] = []
        for (name, shown) in sums where name.hasPrefix(prefix) {
            let kind = String(name.dropFirst(prefix.count))
            guard !kind.isEmpty, shown >= minShown, !kept.contains(kind), !already.contains(kind), !isProtected(kind),
                  !ungated.contains(kind) else { continue }
            // ロック画面で読んでから 15 分以内にアプリを開いた分（S38A）も「開いた」に数える（2026-12-14 のレビュー）
            let opened = (sums["notice.opened." + kind] ?? 0) + (sums["notice.acted." + kind] ?? 0)
                + (sums[S38AOpened.appKindPrefix + kind] ?? 0)
            if opened <= maxOpened { out.append(kind) }
        }
        return out.sorted()
    }

    /// 下げてある種類の知らせか
    static func swallows(kind: String, demoted: Set<String>, on: Bool) -> Bool {
        on && demoted.contains(kind) && !isProtected(kind)
    }

    /// 画面に出す 1 行（数だけ。中身は出さない）
    static func line(kind: String, shown: Int, opened: Int) -> String {
        "\(days) 日で \(shown) 通・開いたのは \(opened) 通"
    }
}

// MARK: - 33-2 朝の知らせを 1 通に

enum S79MorningOne {
    /// 文に並べる題の数
    static let titleLimit = 3

    /// 朝の便りを、朝のまとめ（昨日と今日）に混ぜてよいか。
    /// 朝のまとめがこれから出て（briefAt が先）、朝の便りの時刻（digestSlot）より前か同じときだけ
    static func folds(on: Bool, morningOne: Bool, briefAt: Date?, digestSlot: Date, now: Date) -> Bool {
        guard on, morningOne, let briefAt else { return false }
        return briefAt > now && briefAt <= digestSlot
    }

    /// 題に足す分（「昨日と今日（ほかの便り 3 件）」）
    static func title(base: String, count: Int) -> String {
        count > 0 ? base + "（ほかの便り \(count) 件）" : base
    }

    /// 文の終わりに足す 1 行（新しい題から 3 つまで・同じ題は 1 回）
    static func line(titles: [String]) -> String? {
        var shown: [String] = []
        for t in titles.reversed() where !t.isEmpty && !shown.contains(t) {
            shown.append(t)
            if shown.count >= titleLimit { break }
        }
        guard !shown.isEmpty else { return nil }
        let unique = Set(titles.filter { !$0.isEmpty }).count
        return "ほかの便り: " + shown.joined(separator: "・") + (unique > shown.count ? " など" : "")
    }

    static func body(base: String, titles: [String]) -> String {
        guard let line = line(titles: titles) else { return base }
        return base.isEmpty ? line : base + "\n" + line
    }

    /// 便りの 1 通に載せる題（もう朝のまとめに載せた分は除く）。
    /// foldFireAt は混ぜた朝のまとめが出る（出た）時刻、carriedUntil はそのとき載せた最後の行の時刻、
    /// previousSlot は前の便りの時刻。混ぜた朝のまとめが前の便りより前のものなら、何も除かない
    static func leftForDigest(rows: [(title: String, at: Double)], carriedUntil: Double, foldFireAt: Double,
                              previousSlot: Double) -> [String] {
        guard foldFireAt > previousSlot, carriedUntil > 0 else { return rows.map { $0.title } }
        return rows.filter { $0.at > carriedUntil }.map { $0.title }
    }
}

// MARK: - 33-3 問いは知らせで出さない

enum S79AskInApp {
    /// 問いの知らせを出さずに、アプリの中の 1 問に任せるか
    static func drops(lane: S24NoticeRules.Lane, on: Bool) -> Bool {
        on && lane == .question
    }
}

// MARK: - 33-6 「届いていません」を 3 つに分ける

enum S79WatchGap {
    enum Kind: String, CaseIterable {
        /// 録るはずなのに録っていない（かもしれない）。これだけ鳴らす
        case notRecording
        /// 時計が溜めている・家の PC が預かっている
        case holding
        /// 版の入れ替え中
        case swapping
    }

    /// 版が変わってからこれだけのあいだは「入れ替え中」とみなす（仮）
    static let swapWindow: TimeInterval = 30 * 60

    /// 版の入れ替え中か。phoneChangedAt は iPhone の版が変わったのを見た時刻、mismatchSince は時計と iPhone の版が違うと分かった時刻
    static func swapping(phoneChangedAt: Date?, mismatchSince: Date?, now: Date, window: TimeInterval = swapWindow) -> Bool {
        if let t = phoneChangedAt, now >= t, now.timeIntervalSince(t) < window { return true }
        if let t = mismatchSince, now >= t, now.timeIntervalSince(t) < window { return true }
        return false
    }

    /// 知らせを頼む時点の様子から、どれかを決める
    static func kind(holding: Bool?, pcHolds: Bool, swapping: Bool) -> Kind {
        if swapping { return .swapping }
        if holding == true || pcHolds { return .holding }
        return .notRecording
    }

    /// いつもの待ちで鳴らすか（1 つ目だけ）
    static func rings(_ kind: Kind) -> Bool { kind == .notRecording }

    /// 溜めている・預かっているらしいときに、知らせるまで待つ長さ（仮）。これだけ便りが無ければ、溜めているだけとは言えない
    static let holdingWait: TimeInterval = 120 * 60
    /// 入れ替え中らしいときに、知らせるまで待つ長さ（仮）
    static let swappingWait: TimeInterval = 60 * 60

    /// 便りが途切れてから知らせるまでの待ち。base はいつもの待ち（10 分。溜めているあいだは s78 の 30 分）。
    /// 2 つ目・3 つ目は、いつもの待ちでは鳴らさず、長い待ちのあとでだけ出す
    /// （まったく出さないと、時計のアプリが落ちて便りそのものが無くなったときに気づけないため）
    static func wait(_ kind: Kind, base: TimeInterval) -> TimeInterval {
        switch kind {
        case .notRecording: base
        case .holding: max(base, holdingWait)
        case .swapping: max(base, swappingWait)
        }
    }
}

// MARK: - 33-15 危ない時間だけ待機させる

enum S79RiskStandby {
    /// 時計の電池がこれより少ない（仮）
    static let lowBattery: Double = 0.30
    /// 時計の様子がこれより古ければ、充電・電池では危ないと言わない（仮）
    static let staleAfter: TimeInterval = 2 * 3600

    /// 危ない時間の理由（無ければ nil）。版は、時計の版が分かっていて iPhone と違うとき（手元のビルド 1 以下は見ない）
    static func reason(phoneBuild: Int, watchBuild: String?, charging: Bool?, battery: Double?, seenAt: Date?, now: Date) -> String? {
        if let w = watchBuild.flatMap({ Int($0) }), w > 1, phoneBuild > 1, w != phoneBuild { return "version" }
        guard let seenAt, now.timeIntervalSince(seenAt) < staleAfter else { return nil }
        if charging == true { return "charging" }
        if let battery, battery >= 0, battery < lowBattery { return "battery" }
        return nil
    }

    /// 待機モードを動かすか。on が切れている・危なくないときは、前と同じ（電池優先のあいだは動かさない）
    static func wantsStandby(saved: Bool, batteryFirst: Bool, watchRecording: Bool, watchWanted: Bool, risky: Bool, on: Bool) -> Bool {
        guard saved else { return false }
        if !batteryFirst { return watchRecording }
        return on && risky && (watchRecording || watchWanted)
    }

    /// 危ない時間の待機の分と電池の減りを数える 1 歩。since は数え始め（0 は数えていない）、level は iPhone の電池（0〜1。分からなければ負）
    static func step(since: Double, startLevel: Double, active: Bool, level: Double, now: Double)
        -> (minutes: Int, dropPct: Int, since: Double, level: Double) {
        guard since > 0 else {
            return (0, 0, active ? now : 0, active ? level : -1)
        }
        let minutes = max(0, Int((now - since) / 60))
        if !active {
            let drop = startLevel >= 0 && level >= 0 ? max(0, Int(((startLevel - level) * 100).rounded())) : 0
            return (minutes, drop, 0, -1)
        }
        guard minutes > 0 else { return (0, 0, since, startLevel) }
        let drop = startLevel >= 0 && level >= 0 ? max(0, Int(((startLevel - level) * 100).rounded())) : 0
        return (minutes, drop, since + Double(minutes) * 60, level)
    }
}

// MARK: - 33-30 電池優先のスイッチの横の 1 行

enum S79BatteryFirstNote {
    static let text = "そのかわり、時計が止まっても iPhone が裏から代わりに録り始めません（「危ない時間だけ待機」をオンにすると、時計の版が違う・充電中・電池が少ないあいだだけは録り始めます）。"
}

// MARK: - 33-28 遅れて届いた日のまとめ

enum S79LateDay {
    /// 届くのが止まってからこれだけ待つ（仮）
    static let settle: TimeInterval = 3 * 3600
    /// 時計にまだ残っていても、これ以上は待たない（仮）
    static let maxWait: TimeInterval = 36 * 3600
    /// 遅れて届いた行がこれより少なければ、前のとおり（書き足し）にする（仮）
    static let minLines = 20

    enum Action: Equatable {
        /// 前のとおり（あとから書き足した分）
        case asBefore
        /// まだ届いている途中なので待つ
        case wait
        /// まとめを作り直す
        case redo
    }

    /// first・last は、その日のまとめを書いたあとに行が届いた最初と最後の時刻、lines はその行の数。
    /// leftOnWatch は時計に残っている区切りの数、redoneOn は最後に作り直しを頼んだ日（1 日 1 回まで）
    static func decide(first: Date?, last: Date?, lines: Int, leftOnWatch: Int?, redoneOn: String?, today: String, now: Date) -> Action {
        guard let first, let last, lines >= minLines else { return .asBefore }
        if redoneOn == today { return .wait }
        if now.timeIntervalSince(first) >= maxWait { return .redo }
        if now.timeIntervalSince(last) < settle { return .wait }
        if let left = leftOnWatch, left > 0 { return .wait }
        return .redo
    }
}

// MARK: - 33-35 開いたら 3 分だけ iPhone も録る

enum S79OpenProbe {
    /// 録る長さ（秒・仮）
    static let seconds: Double = 180
    /// 次に試すまでの間（仮）
    static let minGap: TimeInterval = 30 * 60
    /// 1 日の上限（仮）
    static let dailyCap = 6
    /// 時計の様子がこれより古ければ試さない（比べる相手がいないので。仮）
    static let watchFresh: TimeInterval = 15 * 60

    static func shouldStart(on: Bool, isPad: Bool, phoneRecording: Bool, held: Bool, watchRecording: Bool, watchSeenAt: Date?,
                            last: Date?, countToday: Int, now: Date) -> Bool {
        guard on, !isPad, !phoneRecording, !held, watchRecording else { return false }
        guard let watchSeenAt, now.timeIntervalSince(watchSeenAt) < watchFresh else { return false }
        if let last, now.timeIntervalSince(last) < minGap { return false }
        return countToday < dailyCap
    }
}

// MARK: - 33-39 iPad の人物N を iPhone の帳面に寄せる

enum S79PeerMerge {
    /// ふだんの線よりこれだけ厳しくする（マイクが違うので。仮）
    static let stricter: Float = 0.04
    /// 2 番目に近い人との差（s58 の 0.05 より広く。仮）
    static let margin: Float = 0.08
    /// 1 晩の上限（仮）
    static let maxMerges = 10
    /// 寄せ元・寄せ先に要る声の数
    static let minVoices = 2

    /// iPhone の夜の整理で寄せる組（寄せ元＝相手（iPad）の番号の人物N → 寄せ先＝この端末（iPhone）の番号の人物N）。向きは s58 と同じ。
    /// - 寄せ元: 相手の番号で、夜の整理で触ってよい声（SpeakerLabeler.mayTidy）・「もう聞かない」でない・keep に無い・相手の声が minVoices 以上
    /// - 寄せ先: この端末の番号の、名前の無い人物N（自分でない・記録に出さない人でない・「もう聞かない」でない・keep に無い）で、声が minVoices 以上
    /// - 寄せ元の相手の声ごとの、寄せ先の声との近さ（近い 3 つの平均）の平均が limit − stricter 以内で、
    ///   ほかのどの人（名前のある人・自分・この端末のほかの人物N。この端末にある声と比べる）より margin 以上近いときだけ
    /// - 同じ区切りで別の声とされた 2 つ（apart）・場（職場・職場以外）が違う 2 つは寄せない。1 つの寄せ先に寄せるのは 1 晩に 1 人
    static func plan(_ people: [SpeakerLabeler.Person], isOwn: (String) -> Bool, keep: Set<String>, apart: Set<[String]>,
                     limit: Float, model: String = SpeakerLabeler.model, maxMerges: Int = maxMerges)
        -> [(source: String, target: String)] {
        func local(_ p: SpeakerLabeler.Person) -> [[Float]] {
            p.voices.filter { $0.model == model && !$0.embedding.isEmpty }.map(\.embedding)
        }
        func peer(_ p: SpeakerLabeler.Person) -> [[Float]] {
            (p.peerVoices ?? []).filter { $0.model == model && !$0.embedding.isEmpty }.map(\.embedding)
        }
        let sources = people.filter { p in
            !isOwn(p.id) && SpeakerLabeler.mayTidy(p) && p.quiet != true && !keep.contains(p.id) && peer(p).count >= minVoices
        }
        let targets = people.filter { q in
            isOwn(q.id) && !q.isNamed && !q.isSelf && q.hidden != true && q.quiet != true && !keep.contains(q.id)
                && local(q).count >= minVoices
        }
        guard !sources.isEmpty, !targets.isEmpty else { return [] }
        let targetIDs = Set(targets.map(\.id))
        let line = limit - stricter
        var used = Set<String>()
        var result: [(source: String, target: String)] = []
        for p in sources.sorted(by: { ($0.seconds, $0.id) > ($1.seconds, $1.id) }) {
            guard result.count < maxMerges else { break }
            let theirs = peer(p)
            func mean(_ bank: [[Float]]) -> Float {
                guard !bank.isEmpty else { return 1 }
                return theirs.map { SpeakerLabeler.top3($0, bank) }.reduce(0, +) / Float(theirs.count)
            }
            var best: (id: String, d: Float)?
            var rival: Float = 1
            for q in people where q.id != p.id {
                // 相手の番号のほかの名前の無い人物N は比べない（同じ人が相手の端末で 2 つの番号に割れていることがある。
                // 寄せ先は 1 晩に 1 人までなので、もう 1 つは次の晩に寄る）
                if !isOwn(q.id), !q.isNamed, !q.isSelf { continue }
                let d = mean(local(q))
                let allowed = targetIDs.contains(q.id) && !used.contains(q.id) && !apart.contains([p.id, q.id].sorted())
                    && (p.context == nil || q.context == nil || p.context == q.context)
                if allowed {
                    if d < (best?.d ?? .infinity) {
                        if let b = best { rival = min(rival, b.d) }
                        best = (q.id, d)
                    } else {
                        rival = min(rival, d)
                    }
                } else {
                    rival = min(rival, d)
                }
            }
            guard let best, best.d <= line, rival - best.d >= margin else { continue }
            used.insert(best.id)
            result.append((p.id, best.id))
        }
        return result
    }
}

// MARK: - 33-40 遅れて届いた区切りを元の会話につなぐ

enum S79Stitch {
    /// 1 晩の上限（仮）
    static let maxJoins = 40
    /// つないだあとの長さの上限（長い会話の区切りと同じ 60 分・仮）
    static let maxSpan: TimeInterval = 60 * 60
    /// 印を残す日数
    static let keepDays = 7

    /// 会話 1 つ（決めるのに要る分だけ）
    struct Piece: Equatable {
        var start: Date
        var end: Date
        var media: Bool = false
        var work: Bool = false
        /// ほかの端末（iPad）の声の番号のある会話（つながない）
        var other: Bool = false
    }

    /// 前の会話（prev）と後ろの会話（cur）をつなぐか。
    /// marked は「遅れて届いて別の会話になった」「遅れが届いたので途中で閉じた」の印のある会話の始まり、
    /// apart は本人が分けた所（後ろの会話の始まり）
    static func joins(prev: Piece, cur: Piece, gap: TimeInterval, marked: Set<Double>, apart: Set<Double>,
                      maxSpan: TimeInterval = maxSpan) -> Bool {
        let a = prev.start.timeIntervalSince1970, b = cur.start.timeIntervalSince1970
        guard marked.contains(a) || marked.contains(b) else { return false }
        guard !apart.contains(b), !prev.media, !cur.media, !prev.other, !cur.other, prev.work == cur.work else { return false }
        guard cur.start >= prev.start else { return false }
        guard cur.start.timeIntervalSince(prev.end) <= gap else { return false }
        return max(prev.end, cur.end).timeIntervalSince(prev.start) <= maxSpan
    }

    /// 時刻の順に並んだ閉じた会話から、つなぐ組（後ろの会話の始まり）を前から順に選ぶ。
    /// つないだ会話は 1 つとして続けて見る（3 つ以上に割れた会話も 1 つに戻る）
    static func plan(_ pieces: [Piece], gap: TimeInterval, marked: Set<Double>, apart: Set<Double>, limit: Int = maxJoins) -> [Date] {
        var out: [Date] = []
        var seen = marked
        guard var prev = pieces.first else { return [] }
        for cur in pieces.dropFirst() {
            if out.count < limit, joins(prev: prev, cur: cur, gap: gap, marked: seen, apart: apart) {
                out.append(cur.start)
                // つないだ会話は、印のある会話として続きも見る
                seen.insert(prev.start.timeIntervalSince1970)
                prev.end = max(prev.end, cur.end)
            } else {
                prev = cur
            }
        }
        return out
    }

    /// 古い日の印を捨てる（日の名前 "yyyy-MM-dd" の順で、新しい keepDays 日だけ残す）
    static func pruned(_ marks: [String: [Double]], keep: Int = keepDays) -> [String: [Double]] {
        let days = marks.keys.sorted().suffix(keep)
        var out: [String: [Double]] = [:]
        for d in days { out[d] = marks[d] }
        return out
    }
}

// MARK: - 33-42 長い会話は分けて頼む

enum S79LongTalk {
    /// 頼む文の前書き（指示・前に教えてもらったことなど）の分の余白（文字・仮）
    static let overhead = 900
    /// 区切りの長さの下限（文字・仮）
    static let minPiece = 800
    /// 区切りのこれだけ取れていれば、見出しを作る（仮）
    static let enoughShare = 0.5

    /// 区切りの長さ。家の PC が受ける長さ（pcMax。まだ断られていなければ nil）に収まるように短くする
    static func pieceLimit(base: Int, pcMax: Int?, on: Bool) -> Int {
        guard on, let pcMax, pcMax > 0 else { return base }
        // 下限（minPiece）より PC の上限が小さいときは、PC の上限を優先する（前は下限に戻って毎回断られた。2026-12-14 のレビュー）
        let fit = pcMax - overhead
        return fit < minPiece ? max(1, min(base, fit)) : max(min(minPiece, base), min(base, fit))
    }

    /// 1 行が長すぎる区切りを、文字の数で切り直す（行の途中でも切る）
    static func hardSplit(_ pieces: [String], limit: Int) -> [String] {
        guard limit > 0 else { return pieces }
        var out: [String] = []
        for piece in pieces {
            if piece.count <= limit {
                out.append(piece)
                continue
            }
            var rest = Substring(piece)
            while !rest.isEmpty {
                out.append(String(rest.prefix(limit)))
                rest = rest.dropFirst(limit)
            }
        }
        return out
    }

    /// 区切りの一部が失敗しても、見出しを作ってよいか
    static func enough(total: Int, failed: Int) -> Bool {
        guard total > 0, failed < total else { return false }
        return Double(total - failed) / Double(total) >= enoughShare
    }

    /// 要点メモが長すぎるとき、前から後ろまで同じ間隔で減らす（順は変えない）
    static func thin(_ notes: [String], limit: Int) -> [String] {
        func size(_ list: [String]) -> Int { list.reduce(0) { $0 + $1.count + 2 } }
        guard limit > 0, size(notes) > limit, notes.count > 1 else { return notes }
        var keep = notes.count
        var out = notes
        while keep > 1, size(out) > limit {
            keep -= 1
            var picked: [String] = []
            for i in 0..<keep {
                let index = keep == 1 ? 0 : i * (notes.count - 1) / (keep - 1)
                picked.append(notes[index])
            }
            out = picked
        }
        return out
    }
}

// MARK: - 自己点検に出す数（7 日の合計。数があるものだけ）

enum S79Report {
    static func rows(_ s: [String: Int]) -> [(label: String, value: String, ok: Bool?)] {
        func n(_ k: String) -> Int { s[k] ?? 0 }
        func total(_ prefix: String) -> Int {
            var sum = 0
            for (k, v) in s where k.hasPrefix(prefix) { sum += v }
            return sum
        }
        var rows: [(label: String, value: String, ok: Bool?)] = []
        let asks = total("s79.ask.inApp."), held = total("s79.autoQuiet.held."), battery = n("s79.watchBattery.skipped")
        if asks + held + battery > 0 {
            rows.append(("出さなかった知らせ", "問い \(asks) 件・便りへ下げた \(held) 件・時計の電池 \(battery) 件", nil))
        }
        if n("s79.wake.asked") > 0 {
            rows.append(("時計を iPhone から起こす（試し）",
                         "起こした \(n("s79.wake.asked")) 回・頼めた \(n("s79.wake.ok")) 回・頼めなかった \(n("s79.wake.failed")) 回・録音に戻った \(n("s79.wake.recovered")) 回",
                         nil))
        }
        if n("s79.riskStandby.min") > 0 {
            rows.append(("電池優先のまま待機させた（危ない時間）",
                         "\(n("s79.riskStandby.min")) 分・そのあいだの iPhone の電池の減り \(n("s79.riskStandby.dropPct"))%", nil))
        }
        if n("s79.probe.started") + n("s79.probe.refused") > 0 {
            rows.append(("開いたら 3 分だけ iPhone も録る（試し）",
                         "始めた \(n("s79.probe.started")) 回・終えた \(n("s79.probe.done")) 回・始められなかった \(n("s79.probe.refused")) 回", nil))
        }
        if n("s79.stitch.joined") + n("s79.lateDay.redo") + n("s79.peerMergedPhone") > 0 {
            rows.append(("遅れて届いた会話・人物N",
                         "つないだ会話 \(n("s79.stitch.joined")) 件・まとめの作り直し \(n("s79.lateDay.redo")) 回・寄せた iPad の人物N \(n("s79.peerMergedPhone")) 人",
                         nil))
        }
        if n("s79.long.split") > 0 {
            rows.append(("長い会話を分けて頼んだ", "\(n("s79.long.split")) 本・失敗した区切り \(n("s79.long.pieceFailed"))", nil))
        }
        return rows
    }
}
