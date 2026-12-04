import Foundation

/// s58（2026-12-05）: iPhone と iPad で、同じ人を同じ「人物N」にそろえる。
///
/// わけ: 端末どうしの同期（DeviceSync の people）は、登録・手直しの声（pinned）だけを渡していた。
/// 名前の無い人物N はふつう自動で覚えた声しか無いので、相手の端末には「声の無い人」として届き、
/// iPad は iPhone の人物N を聞き分けられず、自分の番号（100000〜）で新しい人物N を作っていた。
///
/// - 渡す: 名前の無い人物N（自分・名前のある人は渡さない）の、自動で覚えた声の新しいもの perPerson 個を、
///   SyncPerson の省ける欄 `shared` で渡す（最近 recentDays 日に聞き、minSeconds 秒以上話した人だけ・maxPeople 人まで）。
/// - 受け取る: Person の省ける欄 `peerVoices` に置く（相手の声。覚え足し・押し出し・渡し返しには使わない）。
/// - 比べる: 名前の無い人との近さに、相手の声との近さ（マイクが違うので penalty を足して厳しめ）も使う。
///   名前のある人・自分の当て方は変えない。
/// - iPad の夜の整理: iPad の番号の人物N の声が、iPhone の番号の人物N の相手の声にはっきり近いときだけ、
///   ふだんのまとめ（mergePerson・merges.json に残るので人の画面から戻せる）で iPhone の番号へ寄せる。
///   名前のある人・自分へは寄せない。iPhone は寄せない（向きを 1 つにして、2 台で逆向きに寄せ合わないように）。
/// - 止める: 設定の「端末」の 2 つ（`s58.peerVoices`・`s58.peerMerge`）。どちらも初めはオン。
/// 数字はどれも仮（実の声の特徴はアプリの中にしか無く、家の PC では測れないため。数は Tally の s58.* で見る）。
enum S58PeerVoices {
    /// 名前の無い人の自動の声を渡し、相手の声も比べに使う
    static let onKey = "s58.peerVoices"
    /// iPad の夜の整理で、iPad の人物N を iPhone の人物N に寄せる
    static let mergeKey = "s58.peerMerge"

    static func isOn(_ key: String, defaults: UserDefaults = .standard) -> Bool {
        (defaults.object(forKey: key) as? Bool) ?? true
    }

    static var sharing: Bool { isOn(onKey) }
    static var merging: Bool { isOn(onKey) && isOn(mergeKey) }

    /// 1 人あたり渡す声の数（仮）
    static let perPerson = 3
    /// 渡す人の上限（最近聞いた順。仮）
    static let maxPeople = 120
    /// 渡すのは、この日数のうちに聞いた人だけ（名前の無い声は 2 週間聞かないと忘れるのと同じ。仮）
    static let recentDays: Double = 14
    /// 渡すのは、これだけ話した人だけ（通りすがりは渡さない。仮）
    static let minSeconds: Double = 10
    /// 受け取った相手の声を持っておく数
    static let keepPeer = 6
    /// 相手の声との近さに足す分（マイク・置き場所が違うので厳しめにする。仮）
    static let penalty: Float = 0.04
    /// 夜の寄せ: 2 番目に近い人（名前のある人・自分・この端末のほかの人物N・ほかの寄せ先）との差（仮）
    static let mergeMargin: Float = 0.05
    /// 夜の寄せ: 寄せ元・寄せ先に要る声の数
    static let mergeMinVoices = 2
    /// 夜の寄せ: 1 晩の上限
    static let maxMerges = 20

    // MARK: - 渡す

    /// 渡す人か（名前の無い人物N で、最近聞き、少しは話した人）
    static func shares(_ p: SpeakerLabeler.Person, now: Date) -> Bool {
        !p.isNamed && !p.isSelf && p.seconds >= minSeconds && now.timeIntervalSince(p.lastHeard) <= recentDays * 86400
    }

    /// 渡す声（自動で覚えた声の新しい順に perPerson 個まで・いまのモデルだけ）
    static func pick(_ voices: [SpeakerLabeler.Voice], model: String = SpeakerLabeler.model) -> [SpeakerLabeler.Voice] {
        Array(voices.filter { !$0.pinned && $0.model == model && !$0.embedding.isEmpty }
            .sorted { $0.added > $1.added }.prefix(perPerson))
    }

    /// 渡す人の番号（最近聞いた順に maxPeople 人まで）
    static func sharedIDs(_ people: [SpeakerLabeler.Person], now: Date) -> Set<String> {
        Set(people.filter { shares($0, now: now) && !pick($0.voices).isEmpty }
            .sorted { ($0.lastHeard, $0.id) > ($1.lastHeard, $1.id) }
            .prefix(maxPeople).map(\.id))
    }

    // MARK: - 受け取る

    /// 受け取った相手の声を置き換える形にする（新しい順に keepPeer 個まで）。名前のある人・自分には持たない（nil）
    static func received(_ voices: [SpeakerLabeler.Voice]?, for p: SpeakerLabeler.Person) -> [SpeakerLabeler.Voice]? {
        guard !p.isNamed, !p.isSelf, let voices else { return nil }
        let kept = voices.filter { !$0.embedding.isEmpty }.sorted { $0.added > $1.added }.prefix(keepPeer)
        return kept.isEmpty ? nil : Array(kept)
    }

    static func same(_ a: [SpeakerLabeler.Voice]?, _ b: [SpeakerLabeler.Voice]?) -> Bool {
        (a ?? []).map(\.embedding) == (b ?? []).map(\.embedding)
    }

    // MARK: - 比べる

    /// 相手の声との近さ（penalty 込み）。使わないとき・比べられる声が無いときは nil
    static func peerDistance(_ embedding: [Float], to p: SpeakerLabeler.Person, on: Bool,
                             model: String = SpeakerLabeler.model) -> Float? {
        guard on, !p.isNamed, !p.isSelf, let peer = p.peerVoices, !peer.isEmpty else { return nil }
        let bank = peer.filter { $0.model == model && $0.embedding.count == embedding.count }.map(\.embedding)
        guard !bank.isEmpty else { return nil }
        return SpeakerLabeler.top3(embedding, bank) + penalty
    }

    // MARK: - iPad の夜の寄せ

    /// 寄せる組（寄せ元＝この端末の番号の人物N → 寄せ先＝相手の端末の番号の人物N）。
    /// - 寄せ元: この端末の番号で、夜の整理で触ってよい声（SpeakerLabeler.mayTidy）・「もう聞かない」でない・keep に無い・声が mergeMinVoices 以上
    /// - 寄せ先: 相手の端末の番号の、名前の無い人物N（自分でない・記録に出さない人でない・「もう聞かない」でない・keep に無い）で、相手の声が mergeMinVoices 以上
    /// - 寄せ元の声ごとの、寄せ先の相手の声との近さ（近い 3 つの平均）の平均が limit 以内で、
    ///   ほかのどの人（名前のある人・自分は登録と自動の声、この端末の人物N は自動の声、ほかの寄せ先は相手の声）より mergeMargin 以上近いときだけ
    /// - 同じ区切りで別の声とされた 2 つ（apart）・場（職場・職場以外）が違う 2 つは寄せない
    static func mergePlan(_ people: [SpeakerLabeler.Person], isOwn: (String) -> Bool, keep: Set<String>,
                          apart: Set<[String]>, limit: Float, model: String = SpeakerLabeler.model,
                          maxMerges: Int = maxMerges) -> [(source: String, target: String)] {
        func local(_ p: SpeakerLabeler.Person) -> [[Float]] {
            p.voices.filter { $0.model == model && !$0.embedding.isEmpty }.map(\.embedding)
        }
        func peer(_ p: SpeakerLabeler.Person) -> [[Float]] {
            (p.peerVoices ?? []).filter { $0.model == model && !$0.embedding.isEmpty }.map(\.embedding)
        }
        let sources = people.filter { p in
            isOwn(p.id) && SpeakerLabeler.mayTidy(p) && p.quiet != true && !keep.contains(p.id)
                && local(p).count >= mergeMinVoices
        }
        let targets = people.filter { q in
            !isOwn(q.id) && !q.isNamed && !q.isSelf && q.hidden != true && q.quiet != true && !keep.contains(q.id)
                && peer(q).count >= mergeMinVoices
        }
        guard !sources.isEmpty, !targets.isEmpty else { return [] }
        let targetIDs = Set(targets.map(\.id))
        var result: [(source: String, target: String)] = []
        for p in sources.sorted(by: { ($0.seconds, $0.id) > ($1.seconds, $1.id) }) {
            guard result.count < maxMerges else { break }
            let mine = local(p)
            func mean(_ bank: [[Float]]) -> Float {
                guard !bank.isEmpty else { return 1 }
                return mine.map { SpeakerLabeler.top3($0, bank) }.reduce(0, +) / Float(mine.count)
            }
            var best: (id: String, d: Float)?
            var rival: Float = 1
            for q in people where q.id != p.id {
                let isTarget = targetIDs.contains(q.id)
                let d = isTarget ? mean(peer(q)) : mean(local(q))
                if isTarget, !apart.contains([p.id, q.id].sorted()),
                   p.context == nil || q.context == nil || p.context == q.context {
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
            guard let best, best.d <= limit, rival - best.d >= mergeMargin else { continue }
            result.append((p.id, best.id))
        }
        return result
    }
}
